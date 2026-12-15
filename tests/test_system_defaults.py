"""Regression tests for Mercury system defaults, services, and packaging."""
from __future__ import annotations

import configparser
import json
import os
import shutil
import subprocess
import tempfile
import tomllib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class SystemDefaultsTests(unittest.TestCase):
    def test_nix_mount_avoids_local_fs_ordering_cycle(self):
        text = (ROOT / "files/system/usr/lib/systemd/system/nix.mount").read_text()
        self.assertIn("DefaultDependencies=no", text)
        self.assertIn("After=systemd-tmpfiles-setup.service", text)
        self.assertIn("Before=systemd-user-sessions.service umount.target", text)
        self.assertIn("Conflicts=umount.target", text)

    def test_flatpak_native_preinstall_defaults(self):
        share = ROOT / "files/system/usr/share/flatpak"
        remote = configparser.ConfigParser(interpolation=None)
        remote.read(share / "remotes.d/flathub.flatpakrepo")
        self.assertEqual(remote["Flatpak Repo"]["Url"], "https://dl.flathub.org/repo/")
        self.assertTrue(remote["Flatpak Repo"]["GPGKey"])
        apps = configparser.ConfigParser()
        apps.read(share / "preinstall.d/mercury.preinstall")
        self.assertEqual(apps["Flatpak Preinstall io.github.kolunmi.Bazaar"]["Branch"], "stable")

    def test_oo7_daemon_enabled_in_user_default_target(self):
        link = ROOT / "files/system/usr/lib/systemd/user/default.target.wants/oo7-daemon.service"
        self.assertEqual(link.readlink(), Path("../oo7-daemon.service"))

    def test_zram_policy(self):
        config = (ROOT / "files/system/usr/lib/systemd/zram-generator.conf").read_text()
        self.assertIn("[zram0]", config)
        self.assertIn("zram-size = min(ram, 8192)", config)
        self.assertIn("compression-algorithm = zstd", config)
        self.assertIn("swap-priority = 100", config)

    def test_native_composefs_updates(self):
        units = ROOT / "files/system/usr/lib/systemd/system"
        name = "bootc-fetch-apply-updates"
        self.assertTrue((units / f"timers.target.wants/{name}.timer").is_symlink())
        for kind in ("service", "timer"):
            lines = (units / f"{name}.{kind}.d/05-composefs.conf").read_text().splitlines()
            self.assertIn("ConditionPathExists=", lines)
            self.assertIn("ConditionKernelCommandLine=!mercury.live=1", lines)
            for key in ("composefs", "composefs.digest"):
                self.assertIn(f"ConditionKernelCommandLine=|{key}", lines)

    def test_seatd_disabled_by_preset(self):
        text = (ROOT / "files/system/usr/lib/systemd/system-preset/80-mercury-seatd.preset").read_text()
        self.assertEqual(text.strip(), "disable seatd.service")

    def test_ydotool_udev_rule_runs_before_73_seat_late(self):
        text = (ROOT / "elements/apps/ydotool.bst").read_text()
        self.assertIn("70-ydotool.rules", text)
        self.assertNotIn("80-ydotool.rules", text)

    def test_adwaita_fonts_and_nerd_fonts_fallback(self):
        desktop_deps = (ROOT / "elements/desktop/deps.bst").read_text()
        self.assertIn("gnome-build-meta.bst:sdk/adwaita-fonts.bst", desktop_deps)
        nerd_fonts = (ROOT / "elements/fonts/nerd-fonts-symbols.bst").read_text()
        self.assertIn("65-nerd-font-symbols.conf", nerd_fonts)
        self.assertIn("<accept>", nerd_fonts)
        self.assertIn("</accept>", nerd_fonts)
        self.assertNotRegex(nerd_fonts, r"\bsed\b")

    def test_greetd_pam_oo7_auto_start_and_triton_greeter_dir(self):
        greetd = (ROOT / "elements/desktop/greetd.bst").read_text()
        self.assertIn("session    optional   pam_oo7.so auto_start", greetd)
        self.assertIn("d /var/lib/triton-greeter 2775 root wheel -", greetd)

    def test_ghostty_and_flatpak_dynamic_theme_defaults(self):
        ghostty = (ROOT / "files/system/usr/share/mercury/ghostty/base.conf").read_text()
        self.assertIn("theme = triton", ghostty.splitlines())
        fallback = (ROOT / "files/system/usr/share/ghostty/themes/triton").read_text()
        self.assertIn("background = #", fallback)
        self.assertEqual(fallback.count("palette = "), 16)
        seed = ROOT / "files/system/usr/share/user-tmpfiles.d/mercury-ghostty.conf"
        self.assertIn("C %h/.config/ghostty/config 0644 - - - /etc/skel/.config/ghostty/config", seed.read_text())
        flatpak = (ROOT / "files/system/usr/share/mercury/flatpak-overrides/global").read_text()
        self.assertIn("xdg-config/kdeglobals:ro", flatpak)

    def test_etc_shells_includes_usr_bin_bash_and_fish(self):
        stack = (ROOT / "elements/oci/layers/mercury-stack.bst").read_text()
        self.assertIn("/usr/bin/bash", stack)
        self.assertIn("/usr/bin/fish", stack)
        self.assertIn("/etc/shells", stack)
        self.assertIn("freedesktop-sdk.bst:components/shadow.bst", stack)
        self.assertNotIn("freedesktop-sdk.bst:vm/config/useradd-default.bst", stack)

    def test_coreutils_is_in_the_image_manifest(self):
        deps = (ROOT / "elements/deps.bst").read_text()
        self.assertIn("  - freedesktop-sdk.bst:bootstrap/coreutils.bst", deps.splitlines())

    def test_fish_is_packaged_and_default_user_shell(self):
        deps = (ROOT / "elements/deps.bst").read_text()
        self.assertIn("gnome-build-meta.bst:freedesktop-sdk-extra.bst:components/fish.bst", deps)
        useradd = (ROOT / "files/system/etc/default/useradd").read_text()
        self.assertIn("SHELL=/usr/bin/fish", useradd)

    def test_wallpapers_and_triton_default_wiring(self):
        bg_dir = ROOT / "files/system/usr/share/backgrounds/mercury"
        share = bg_dir.parent.parent
        labels = json.loads((bg_dir / "credits.json").read_text())
        credits = (share / "licenses/mercury-wallpapers/LICENSE.txt").read_text()
        images = {p.name for p in bg_dir.iterdir() if p.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp")}
        self.assertTrue({"artemis-launch.jpg", "cosmic-cliffs.jpg", "earthrise.jpg"} <= images)
        for name, label in labels.items():
            self.assertIn(name, images)
            self.assertTrue(label["title"].strip())
            self.assertIn(label["artist"], credits)
        for name in images:
            with self.subTest(name=name):
                self.assertIn(name, credits)
                path = bg_dir / name
                self.assertGreater(path.stat().st_size, 10_000)
                if path.suffix.lower() in (".jpg", ".jpeg"):
                    with path.open("rb") as image:
                        self.assertEqual(image.read(2), b"\xff\xd8")
                elif path.suffix.lower() == ".png":
                    with path.open("rb") as image:
                        self.assertEqual(image.read(8), b"\x89PNG\r\n\x1a\n")

        expected_path = "/usr/share/backgrounds/mercury/artemis-launch.jpg"
        self.assertEqual(
            (ROOT / "files/system/usr/share/mercury/triton/default-wallpaper").read_text().strip(),
            expected_path,
        )
        overlay = (ROOT / "elements/system/overlay.bst").read_text()
        self.assertIn("/usr/share/mercury/triton/default-wallpaper", overlay)
        self.assertIn("/etc/skel/.local/state/triton/wallpaper", overlay)
        self.assertIn("L /var/lib/triton-greeter/wallpaper - - - - %s", overlay)

        user_tmpfiles = (
            ROOT / "files/system/usr/share/user-tmpfiles.d/mercury-wallpaper.conf"
        ).read_text()
        self.assertIn("C %S/triton/wallpaper", user_tmpfiles)
        self.assertIn("/usr/share/mercury/triton/default-wallpaper", user_tmpfiles)

    def test_podman_skips_system_users(self):
        units = ROOT / "files/system/usr/lib/systemd/user"
        for unit in ("podman.service", "podman.socket"):
            dropin = units / f"{unit}.d/10-mercury.conf"
            self.assertIn("ConditionUser=!@system", dropin.read_text().splitlines())

    def test_shell_configs_syntax_and_tool_hooks(self):
        bash_files = [
            ROOT / "files/system/etc/profile",
            ROOT / "files/system/etc/bashrc",
            ROOT / "files/system/usr/share/mercury/shell/path.sh",
            ROOT / "files/system/usr/share/mercury/shell/interactive.sh",
            ROOT / "files/system/usr/share/mercury/shell/bashrc",
            ROOT / "files/system/etc/skel/.profile",
            ROOT / "files/system/etc/skel/.bashrc",
        ]
        for path in bash_files:
            with self.subTest(path=path):
                subprocess.run(["bash", "-n", str(path)], check=True)

        for posix_path in (
            ROOT / "files/system/etc/profile",
            ROOT / "files/system/etc/skel/.profile",
            ROOT / "files/system/usr/share/mercury/shell/path.sh",
            ROOT / "files/system/usr/share/mercury/shell/interactive.sh",
        ):
            subprocess.run(["sh", "-n", str(posix_path)], check=True)

        fish_files = [
            ROOT / "files/system/usr/share/fish/vendor_conf.d/zz-mercury.fish",
            ROOT / "files/system/etc/skel/.config/fish/config.fish",
        ]
        if shutil.which("fish"):
            for path in fish_files:
                with self.subTest(path=path):
                    subprocess.run(["fish", "-n", str(path)], check=True)

        fish_conf = fish_files[0].read_text()
        shared_interactive = (
            ROOT / "files/system/usr/share/mercury/shell/interactive.sh"
        ).read_text()
        bash_conf = (ROOT / "files/system/usr/share/mercury/shell/bashrc").read_text()
        zsh_conf = (ROOT / "files/system/usr/share/mercury/shell/zshrc").read_text()

        for tool in ("starship", "zoxide", "atuin", "eza", "mise"):
            self.assertIn(tool, fish_conf)
            self.assertIn(tool, shared_interactive)

        self.assertLess(
            shared_interactive.index("starship init"),
            shared_interactive.index("atuin init"),
        )
        self.assertLess(
            shared_interactive.index("zoxide init"),
            shared_interactive.index("atuin init"),
        )
        self.assertIn("/usr/share/mercury/shell/interactive.sh bash", bash_conf)
        self.assertIn("/usr/share/mercury/shell/interactive.sh zsh", zsh_conf)

        # Ensure skel, /etc, and user-tmpfiles.d wire shared configs cleanly
        profile = (ROOT / "files/system/etc/profile").read_text()
        self.assertIn("/usr/share/mercury/shell/path.sh", profile)
        self.assertIn(". /etc/bashrc", profile)
        self.assertIn("/usr/share/mercury/shell/bashrc", (ROOT / "files/system/etc/bashrc").read_text())
        self.assertIn("/etc/bashrc", (ROOT / "files/system/etc/skel/.bashrc").read_text())
        self.assertIn("/usr/share/mercury/shell/zshrc", (ROOT / "files/system/etc/zshrc").read_text())
        self.assertIn("/usr/share/mercury/shell/zshrc", (ROOT / "files/system/etc/skel/.zshrc").read_text())
        self.assertIn("/etc/profile.d/kuiper.sh", (ROOT / "files/system/etc/zprofile").read_text())


        # kuiper.fish must keep $KUIPER_CURRENT/bin on PATH even before first preinstall creates it
        kuiper_bst = (ROOT / "elements/system/kuiper.bst").read_text()
        self.assertIn('set -gx --append PATH "$KUIPER_CURRENT/bin"', kuiper_bst)
        self.assertIn('set -g --append fish_complete_path "$KUIPER_CURRENT/share/fish/vendor_completions.d"', kuiper_bst)
        self.assertNotIn("fish_add_path", kuiper_bst)

    def test_kuiper_preinstall_manifest_units_and_overlay(self):
        manifest = tomllib.loads(
            (ROOT / "files/system/usr/share/kuiper/preinstall.d/mercury.toml").read_text()
        )
        self.assertEqual(manifest.get("packages"), ["starship", "atuin", "zoxide", "eza"])

        user = ROOT / "files/system/usr/lib/systemd/user"
        self.assertTrue((user / "timers.target.wants/mercury-kuiper-preinstall.timer").is_file())

        service = (
            ROOT / "files/system/usr/lib/systemd/user/mercury-kuiper-preinstall.service"
        ).read_text()
        timer = (
            ROOT / "files/system/usr/lib/systemd/user/mercury-kuiper-preinstall.timer"
        ).read_text()
        for unit in (service, timer):
            self.assertIn("ConditionUser=!@system", unit)
            self.assertIn("ConditionKernelCommandLine=!mercury.live=1", unit)

        self.assertIn("ExecCondition=/usr/bin/test -w /nix/store", service)
        self.assertIn("ExecStart=/usr/bin/kuiper preinstall", service)

    def test_default_adwaita_cursor_theme(self):
        index = (ROOT / "files/system/usr/share/icons/default/index.theme").read_text()
        self.assertIn("Inherits=Adwaita", index)
        gtk3 = (ROOT / "files/system/etc/gtk-3.0/settings.ini").read_text()
        self.assertIn("gtk-cursor-theme-name=Adwaita", gtk3)
        gschema = (
            ROOT / "files/system/usr/share/glib-2.0/schemas/zz0-mercury-theme.gschema.override"
        ).read_text()
        self.assertIn("cursor-theme='Adwaita'", gschema)

    def test_plymouth_silent_boot_wiring(self):
        kargs_cfg = tomllib.loads(
            (ROOT / "files/system/usr/lib/bootc/kargs.d/10-mercury.toml").read_text()
        )
        kargs = kargs_cfg.get("kargs")
        self.assertEqual(
            kargs,
            [
                "rw",
                "quiet",
                "splash",
                "loglevel=3",
                "rd.udev.log_level=3",
                "nmi_watchdog=0",
                "systemd.firstboot=no",
                "rd.luks.options=discard",
            ],
        )
        self.assertLess(kargs.index("quiet"), kargs.index("loglevel=3"))

        defaults = (ROOT / "files/plymouth/plymouthd.defaults").read_text()
        self.assertIn("Theme=spinner", defaults)
        self.assertIn("ShowDelay=0", defaults)
        self.assertIn("UseSimpledrmNoLuks=1", defaults)

        deps = (ROOT / "elements/deps.bst").read_text()
        self.assertIn("- boot/plymouth-mercury-theme.bst", deps)

        theme_bst = (ROOT / "elements/boot/plymouth-mercury-theme.bst").read_text()
        self.assertIn("tmpfiles.d/mercury-plymouth.conf", theme_bst)
        self.assertIn("/var/lib/plymouth", theme_bst)
        self.assertIn("/var/spool/plymouth", theme_bst)

        patch_text = (
            ROOT / "patches/gnome-build-meta/0005-initramfs-plymouth-spinner-theme.patch"
        ).read_text()
        self.assertIn("Upstream-Status:", patch_text)
        self.assertIn("Exit:", patch_text)
        self.assertIn("+    install_file /usr/share/plymouth/themes/spinner/spinner.plymouth", patch_text)

        oobe_service = (
            ROOT / "files/system/usr/lib/systemd/system/mercury-oobe-state.service"
        ).read_text()
        self.assertIn("Before=plymouth-quit.service greetd.service", oobe_service)

    def test_core_native_apps_and_mimeapps_wiring(self):
        desktop_deps = (ROOT / "elements/desktop/deps.bst").read_text()
        self.assertIn("- overrides/meta-gnome-core-apps.bst", desktop_deps)

        core_apps = (ROOT / "elements/overrides/meta-gnome-core-apps.bst").read_text()
        for elem in (
            "gnome-build-meta.bst:core/nautilus.bst",
            "gnome-build-meta.bst:core/gnome-disk-utility.bst",
            "gnome-build-meta.bst:core/baobab.bst",
            "gnome-build-meta.bst:core/gnome-text-editor.bst",
            "gnome-build-meta.bst:core/gvfs-daemon.bst",
            "gnome-build-meta.bst:core/gst-thumbnailers.bst",
        ):
            self.assertIn(elem, core_apps)

        mimeapps = (
            ROOT / "files/system/usr/share/applications/mimeapps.list"
        ).read_text()
        self.assertIn("inode/directory=org.gnome.Nautilus.desktop", mimeapps)
        self.assertIn("text/plain=org.gnome.TextEditor.desktop", mimeapps)
        self.assertIn("audio/mpeg=org.gnome.Decibels.desktop", mimeapps)
        self.assertIn("audio/flac=org.gnome.Decibels.desktop", mimeapps)
        self.assertIn("audio/ogg=org.gnome.Decibels.desktop", mimeapps)

        preinstall = (
            ROOT / "files/system/usr/share/flatpak/preinstall.d/mercury.preinstall"
        ).read_text()
        self.assertIn("[Flatpak Preinstall org.gnome.Decibels]", preinstall)

    def test_flatpak_preinstall_units_and_dispatcher(self):
        service = (
            ROOT / "files/system/usr/lib/systemd/system/mercury-flatpak-preinstall.service"
        ).read_text()
        self.assertIn("ConditionKernelCommandLine=!mercury.live=1", service)
        self.assertNotIn("ConditionACPower=true", service)

        self.assertIn("ExecStart=/usr/bin/flatpak preinstall --system -y --noninteractive", service)
        self.assertIn("DefaultDependencies=no", service)
        self.assertIn("Restart=on-failure", service)
        self.assertIn("RestartSec=5min", service)
        self.assertNotIn("StartLimit", service)
        units = ROOT / "files/system/usr/lib/systemd/system"
        name = "mercury-flatpak-preinstall.service"
        self.assertTrue((units / "multi-user.target.wants" / name).samefile(units / name))

        dispatcher = (
            ROOT
            / "files/system/usr/lib/NetworkManager/dispatcher.d/90-mercury-flatpak-preinstall"
        )
        self.assertTrue(os.access(dispatcher, os.X_OK))
        subprocess.run(["bash", "-n", str(dispatcher)], check=True)

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            fake_bin = root / "bin"
            fake_bin.mkdir()
            cmdline = root / "cmdline"
            cmdline.write_text("quiet splash\n", encoding="utf-8")

            systemctl_log = root / "systemctl.log"
            fake_systemctl = fake_bin / "systemctl"
            fake_systemctl.write_text(
                """#!/bin/sh
printf '%s\\n' "$*" >> "$SYSTEMCTL_LOG"
exit 0
""",
                encoding="utf-8",
            )
            fake_systemctl.chmod(0o755)

            base_env = {
                "PATH": f"{fake_bin}:/usr/bin:/bin",
                "MERCURY_CMDLINE": str(cmdline),
                "SYSTEMCTL_LOG": str(systemctl_log),
            }

            # 1. Skips loopback and virtual bridge interfaces.
            for iface in ("lo", "virbr0"):
                subprocess.run(["bash", str(dispatcher), iface, "up"], env=base_env, check=True)
            self.assertFalse(systemctl_log.exists())

            # 2. Skips on live ISO.
            cmdline.write_text("mercury.live=1 quiet splash\n", encoding="utf-8")
            subprocess.run(["bash", str(dispatcher), "wlan0", "up"], env=base_env, check=True)
            self.assertFalse(systemctl_log.exists())
            cmdline.write_text("quiet splash\n", encoding="utf-8")

            # Retry when connectivity arrives, even during initial boot.
            subprocess.run(["bash", str(dispatcher), "wlan0", "up"], env=base_env, check=True)
            subprocess.run(
                ["bash", str(dispatcher), "", "connectivity-change"],
                env={**base_env, "CONNECTIVITY_STATE": "FULL"},
                check=True,
            )
            self.assertEqual(
                systemctl_log.read_text().splitlines(),
                [
                    "start --no-block mercury-flatpak-preinstall.service",
                    "start --no-block mercury-flatpak-preinstall.service",
                ],
            )

    def test_power_and_sleep_hibernation_defaults(self):
        kargs = tomllib.loads(
            (ROOT / "files/system/usr/lib/bootc/kargs.d/10-mercury.toml").read_text()
        )
        self.assertIn("nmi_watchdog=0", kargs["kargs"])

        sysctl = (ROOT / "files/system/usr/lib/sysctl.d/90-mercury-power.conf").read_text()
        self.assertIn("kernel.nmi_watchdog = 0", sysctl)
        self.assertIn("vm.dirty_writeback_centisecs = 1500", sysctl)

        modprobe = (
            ROOT / "files/system/usr/lib/modprobe.d/90-mercury-power.conf"
        ).read_text()
        self.assertIn("options snd_hda_intel power_save=1 power_save_controller=Y", modprobe)
        self.assertIn("options iwlwifi power_save=1 uapsd_disable=0", modprobe)

        nm = (
            ROOT / "files/system/usr/lib/NetworkManager/conf.d/20-mercury-powersave.conf"
        ).read_text()
        self.assertIn("wifi.powersave=3", nm)
        self.assertIn("ethernet.wake-on-lan=1", nm)

        udev = (
            ROOT / "files/system/usr/lib/udev/rules.d/80-mercury-power.rules"
        ).read_text()
        self.assertNotIn('SUBSYSTEM=="usb"', udev)
        self.assertIn('SUBSYSTEM=="pci"', udev)
        self.assertIn('RUN+="/usr/libexec/mercury/power-tune"', udev)

        link = (
            ROOT
            / "files/system/usr/lib/systemd/system/multi-user.target.wants/mercury-power-tune.service"
        )
        self.assertEqual(link.readlink(), Path("../mercury-power-tune.service"))

        sleep = (
            ROOT / "files/system/usr/lib/systemd/sleep.conf.d/50-mercury-sleep.conf"
        ).read_text()
        self.assertIn("AllowSuspendThenHibernate=yes", sleep)
        self.assertIn("HibernateDelaySec=2h", sleep)
        self.assertIn("HibernateOnACPower=no", sleep)
        self.assertIn("SuspendEstimationSec=60min", sleep)

        logind = (
            ROOT / "files/system/usr/lib/systemd/logind.conf.d/50-mercury-power.conf"
        ).read_text()
        self.assertIn("SleepOperation=suspend-then-hibernate suspend", logind)
        self.assertIn("HandleLidSwitch=sleep", logind)
        self.assertIn("HandleLidSwitchExternalPower=suspend", logind)

        bootc_upd = (
            ROOT
            / "files/system/usr/lib/systemd/system/bootc-fetch-apply-updates.service.d/10-mercury.conf"
        ).read_text()
        self.assertIn("ConditionACPower=true", bootc_upd)
        self.assertIn("ExecStart=\nExecStart=/usr/bin/bootc upgrade --quiet\n", bootc_upd)

        journald = (
            ROOT / "files/system/usr/lib/systemd/journald.conf.d/50-mercury.conf"
        ).read_text()
        self.assertIn("SyncIntervalSec=15m", journald)

    def test_power_tune_switches_between_battery_and_ac(self):
        script = ROOT / "files/system/usr/libexec/mercury/power-tune"
        self.assertTrue(os.access(script, os.X_OK))
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            sys_root = root / "sys"
            proc_root = root / "proc"
            ac = root / "systemd-ac-power"
            ac.write_text('#!/bin/sh\nexit "$AC_STATUS"\n')
            ac.chmod(0o755)

            laptop = proc_root / "sys/vm/laptop_mode"
            wb = proc_root / "sys/vm/dirty_writeback_centisecs"
            exp = proc_root / "sys/vm/dirty_expire_centisecs"
            aspm = sys_root / "module/pcie_aspm/parameters/policy"
            for p in (laptop, wb, exp, aspm):
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text("", encoding="utf-8")

            env = {
                "PATH": f"{root}:/usr/bin:/bin",
                "AC_STATUS": "1",
                "MERCURY_SYS_ROOT": str(sys_root),
                "MERCURY_PROC_ROOT": str(proc_root),
            }
            # Battery mode
            subprocess.run([str(script)], env=env, check=True)
            self.assertEqual(laptop.read_text().strip(), "5")
            self.assertEqual(wb.read_text().strip(), "6000")
            self.assertEqual(exp.read_text().strip(), "6000")
            self.assertEqual(aspm.read_text().strip(), "powersupersave")

            # AC mode
            env["AC_STATUS"] = "0"
            subprocess.run([str(script)], env=env, check=True)
            self.assertEqual(laptop.read_text().strip(), "0")
            self.assertEqual(wb.read_text().strip(), "1500")
            self.assertEqual(exp.read_text().strip(), "3000")
            self.assertEqual(aspm.read_text().strip(), "default")

    def test_mercury_verify_recipe_validates_digest_and_invokes_cosign(self):
        justfile = ROOT / "files/system/usr/share/mercury/justfile"
        digest = "sha256:" + "a" * 64
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            info = root / "image-info.json"
            info.write_text(json.dumps({
                "image-vendor": "projectsolstice",
                "image-name": "mercury",
            }))
            args_log = root / "podman.args"
            bootc = root / "bootc"
            bootc.write_text(
                "#!/bin/sh\n"
                'printf \'{"status":{"booted":{"image":{"imageDigest":"%s","image":{"image":"docker://ghcr.io/projectsolstice/mercury:latest"}}}}}\' "$MOCK_DIGEST"\n'
            )
            bootc.chmod(0o755)
            podman = root / "podman"
            podman.write_text(
                "#!/bin/sh\n"
                f'printf "%s\\n" "$@" > "{args_log}"\n'
            )
            podman.chmod(0o755)

            just_bin = shutil.which("just")
            if just_bin is None:
                self.skipTest("just not installed")

            env = {
                "PATH": f"{root}:{os.environ.get('PATH', '/usr/bin:/bin')}",
                "MERCURY_IMAGE_INFO": str(info),
                "MOCK_DIGEST": digest,
            }
            res = subprocess.run(
                [just_bin, "--justfile", str(justfile), "verify"],
                env=env,
                capture_output=True,
                text=True,
                check=True,
            )
            self.assertIn("Signature OK", res.stdout)
            argv = args_log.read_text().splitlines()
            self.assertIn(f"ghcr.io/projectsolstice/mercury:latest@{digest}", argv)
            self.assertIn(
                r"(?i)^https://github\.com/projectsolstice/mercury/\.github/workflows/build\.yml@refs/heads/main$",
                argv,
            )

            env["MOCK_DIGEST"] = "sha256:not-a-valid-digest"
            bad = subprocess.run(
                [just_bin, "--justfile", str(justfile), "verify"],
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertNotEqual(bad.returncode, 0)
            self.assertIn("Invalid booted image digest", bad.stderr)


if __name__ == "__main__":
    unittest.main()
