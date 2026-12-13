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
        text = (ROOT / "files/system/shared/usr/lib/systemd/system/nix.mount").read_text()
        self.assertIn("DefaultDependencies=no", text)
        self.assertIn("After=systemd-tmpfiles-setup.service", text)
        self.assertIn("Before=systemd-user-sessions.service umount.target", text)
        self.assertIn("Conflicts=umount.target", text)

    def test_flatpak_preinstall_adds_flathub_before_preinstall(self):
        text = (ROOT / "files/system/shared/usr/libexec/mercury/flatpak-preinstall").read_text()
        add_idx = text.index("flatpak remote-add --system --if-not-exists flathub")
        preinstall_idx = text.index("flatpak preinstall --system -y --noninteractive")
        self.assertLess(add_idx, preinstall_idx)
        apps = configparser.ConfigParser()
        apps.read(ROOT / "files/system/shared/usr/share/flatpak/preinstall.d/mercury.preinstall")
        self.assertEqual(apps["Flatpak Preinstall io.github.kolunmi.Bazaar"]["Branch"], "stable")

    def test_oo7_daemon_enabled_in_user_default_target(self):
        link = ROOT / "files/system/shared/usr/lib/systemd/user/default.target.wants/oo7-daemon.service"
        self.assertEqual(link.readlink(), Path("../oo7-daemon.service"))

    def test_zram_setup_avoids_external_awk(self):
        text = (ROOT / "files/system/shared/usr/libexec/mercury/zram-setup").read_text()
        self.assertNotIn("awk", text)
        self.assertIn("MemTotal:", text)

    def test_seatd_disabled_by_preset(self):
        text = (ROOT / "files/system/shared/usr/lib/systemd/system-preset/80-mercury-seatd.preset").read_text()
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
        ghostty = (ROOT / "files/system/desktop/usr/share/mercury/ghostty/base.conf").read_text()
        self.assertIn("theme = triton", ghostty.splitlines())
        seed = ROOT / "files/system/desktop/usr/share/user-tmpfiles.d/mercury-ghostty.conf"
        self.assertIn("C %h/.config/ghostty/config 0644 - - - /etc/skel/.config/ghostty/config", seed.read_text())
        flatpak = (ROOT / "files/system/desktop/usr/share/mercury/flatpak-overrides/global").read_text()
        self.assertIn("xdg-config/kdeglobals:ro", flatpak)

    def test_etc_shells_includes_usr_bin_bash_and_fish(self):
        stack = (ROOT / "elements/oci/layers/mercury-stack.bst").read_text()
        self.assertIn("/usr/bin/bash", stack)
        self.assertIn("/usr/bin/fish", stack)
        self.assertIn("/etc/shells", stack)
        self.assertIn("freedesktop-sdk.bst:components/shadow.bst", stack)
        self.assertNotIn("freedesktop-sdk.bst:vm/config/useradd-default.bst", stack)

    def test_fish_is_packaged_and_default_user_shell(self):
        deps = (ROOT / "elements/deps.bst").read_text()
        self.assertIn("gnome-build-meta.bst:freedesktop-sdk-extra.bst:components/fish.bst", deps)
        useradd = (ROOT / "files/system/shared/etc/default/useradd").read_text()
        self.assertIn("SHELL=/usr/bin/fish", useradd)

    def test_space_wallpapers_and_triton_default_wiring(self):
        bg_dir = ROOT / "files/system/desktop/usr/share/backgrounds/mercury"
        share = bg_dir.parent.parent
        labels = json.loads((bg_dir / "credits.json").read_text())
        credits = (share / "licenses/mercury-wallpapers/LICENSE.txt").read_text()
        images = {p.name for p in bg_dir.iterdir() if p.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp")}
        self.assertTrue({"cosmic-cliffs.jpg", "earthrise.jpg"} <= images)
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

        expected_path = "/usr/share/backgrounds/mercury/cosmic-cliffs.jpg"
        self.assertEqual(
            (ROOT / "files/system/desktop/usr/share/mercury/triton/default-wallpaper").read_text().strip(),
            expected_path,
        )
        overlay = (ROOT / "elements/system/overlay-desktop.bst").read_text()
        self.assertIn("/usr/share/mercury/triton/default-wallpaper", overlay)
        self.assertIn("/etc/skel/.local/state/triton/wallpaper", overlay)
        self.assertIn("L /var/lib/triton-greeter/wallpaper - - - - %s", overlay)

        user_tmpfiles = (
            ROOT / "files/system/desktop/usr/share/user-tmpfiles.d/mercury-wallpaper.conf"
        ).read_text()
        self.assertIn("C %S/triton/wallpaper", user_tmpfiles)
        self.assertIn("/usr/share/mercury/triton/default-wallpaper", user_tmpfiles)

    def test_podman_skips_system_users(self):
        units = ROOT / "files/system/shared/usr/lib/systemd/user"
        for unit in ("podman.service", "podman.socket"):
            dropin = units / f"{unit}.d/10-mercury.conf"
            self.assertIn("ConditionUser=!@system", dropin.read_text().splitlines())

    def test_shell_configs_syntax_and_tool_hooks(self):
        bash_files = [
            ROOT / "files/system/shared/etc/profile",
            ROOT / "files/system/shared/etc/bashrc",
            ROOT / "files/system/shared/usr/share/mercury/shell/path.sh",
            ROOT / "files/system/shared/usr/share/mercury/shell/interactive.sh",
            ROOT / "files/system/shared/usr/share/mercury/shell/bashrc",
            ROOT / "files/system/shared/etc/skel/.profile",
            ROOT / "files/system/shared/etc/skel/.bashrc",
            ROOT / "files/system/shared/usr/libexec/mercury/kuiper-preinstall",
        ]
        for path in bash_files:
            with self.subTest(path=path):
                subprocess.run(["bash", "-n", str(path)], check=True)

        for posix_path in (
            ROOT / "files/system/shared/etc/profile",
            ROOT / "files/system/shared/etc/skel/.profile",
            ROOT / "files/system/shared/usr/share/mercury/shell/path.sh",
            ROOT / "files/system/shared/usr/share/mercury/shell/interactive.sh",
        ):
            subprocess.run(["sh", "-n", str(posix_path)], check=True)

        fish_files = [
            ROOT / "files/system/shared/usr/share/fish/vendor_conf.d/zz-mercury.fish",
            ROOT / "files/system/shared/etc/skel/.config/fish/config.fish",
        ]
        if shutil.which("fish"):
            for path in fish_files:
                with self.subTest(path=path):
                    subprocess.run(["fish", "-n", str(path)], check=True)

        fish_conf = fish_files[0].read_text()
        shared_interactive = (
            ROOT / "files/system/shared/usr/share/mercury/shell/interactive.sh"
        ).read_text()
        bash_conf = (ROOT / "files/system/shared/usr/share/mercury/shell/bashrc").read_text()
        zsh_conf = (ROOT / "files/system/shared/usr/share/mercury/shell/zshrc").read_text()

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
        profile = (ROOT / "files/system/shared/etc/profile").read_text()
        self.assertIn("/usr/share/mercury/shell/path.sh", profile)
        self.assertIn(". /etc/bashrc", profile)
        self.assertIn("/usr/share/mercury/shell/bashrc", (ROOT / "files/system/shared/etc/bashrc").read_text())
        self.assertIn("/etc/bashrc", (ROOT / "files/system/shared/etc/skel/.bashrc").read_text())
        self.assertIn("/usr/share/mercury/shell/zshrc", (ROOT / "files/system/shared/etc/zshrc").read_text())
        self.assertIn("/usr/share/mercury/shell/zshrc", (ROOT / "files/system/shared/etc/skel/.zshrc").read_text())
        self.assertIn("/etc/profile.d/kuiper.sh", (ROOT / "files/system/shared/etc/zprofile").read_text())

        shell_tmpfiles = (
            ROOT / "files/system/shared/usr/share/user-tmpfiles.d/mercury-shell.conf"
        ).read_text()
        for entry in (
            "C %h/.profile 0644 - - - /etc/skel/.profile",
            "C %h/.bashrc 0644 - - - /etc/skel/.bashrc",
            "C %h/.zshrc 0644 - - - /etc/skel/.zshrc",
            "C %h/.config/fish/config.fish 0644 - - - /etc/skel/.config/fish/config.fish",
        ):
            self.assertIn(entry, shell_tmpfiles)

        # kuiper.fish must keep $KUIPER_CURRENT/bin on PATH even before first preinstall creates it
        kuiper_bst = (ROOT / "elements/system/kuiper.bst").read_text()
        self.assertIn('set -gx --append PATH "$KUIPER_CURRENT/bin"', kuiper_bst)
        self.assertIn('set -g --append fish_complete_path "$KUIPER_CURRENT/share/fish/vendor_completions.d"', kuiper_bst)
        self.assertNotIn("fish_add_path", kuiper_bst)

    def test_kuiper_preinstall_manifest_units_and_overlay(self):
        manifest = tomllib.loads(
            (ROOT / "files/system/shared/usr/share/kuiper/preinstall.d/mercury.toml").read_text()
        )
        self.assertEqual(manifest.get("packages"), ["starship", "atuin", "zoxide", "eza"])

        user = ROOT / "files/system/shared/usr/lib/systemd/user"
        self.assertTrue((user / "timers.target.wants/mercury-kuiper-preinstall.timer").is_file())

        service = (
            ROOT / "files/system/shared/usr/lib/systemd/user/mercury-kuiper-preinstall.service"
        ).read_text()
        timer = (
            ROOT / "files/system/shared/usr/lib/systemd/user/mercury-kuiper-preinstall.timer"
        ).read_text()
        for unit in (service, timer):
            self.assertIn("ConditionUser=!@system", unit)
            self.assertIn("ConditionKernelCommandLine=!mercury.live=1", unit)

    def test_kuiper_preinstall_helper_behavior(self):
        helper = ROOT / "files/system/shared/usr/libexec/mercury/kuiper-preinstall"
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            fake_bin = root / "bin"
            store = root / "store"
            data = root / "kuiper-data"
            fake_bin.mkdir()
            store.mkdir()
            data.mkdir()

            kuiper_log = root / "kuiper.log"
            notify_log = root / "notify.log"

            fake_kuiper = fake_bin / "kuiper"
            fake_kuiper.write_text(
                """#!/bin/sh
if [ "$1" = "preinstall" ] && [ "$2" = "--help" ]; then
    [ "${KUIPER_HAS_PREINSTALL:-1}" = 1 ] && exit 0 || exit 2
fi
printf '%s\\n' "$*" >> "$KUIPER_LOG"
if [ "${KUIPER_CREATE_GEN:-0}" != 0 ]; then
    ln -sfn "generations/${KUIPER_CREATE_GEN}" "${KUIPER_DATA_DIR}/current"
fi
""",
                encoding="utf-8",
            )
            fake_kuiper.chmod(0o755)

            fake_notify = fake_bin / "notify-send"
            fake_notify.write_text(
                """#!/bin/sh
printf '%s\\n' "$*" >> "$NOTIFY_LOG"
[ "${NOTIFY_FAILS:-0}" = 1 ] && exit 1
exit 0
""",
                encoding="utf-8",
            )
            fake_notify.chmod(0o755)

            base_env = {
                "PATH": f"{fake_bin}:/usr/bin:/bin",
                "HOME": str(root / "home"),
                "KUIPER_STORE": str(store),
                "KUIPER_DATA_DIR": str(data),
                "KUIPER_LOG": str(kuiper_log),
                "NOTIFY_LOG": str(notify_log),
            }

            # 1. Older kuiper without `kuiper preinstall` skips cleanly.
            env = {**base_env, "KUIPER_HAS_PREINSTALL": "0", "KUIPER_CREATE_GEN": "1"}
            subprocess.run(["bash", str(helper)], env=env, check=True)
            self.assertFalse(kuiper_log.exists())
            self.assertFalse(notify_log.exists())

            # 2. First real preinstall updates `current` and sends notification.
            env = {**base_env, "KUIPER_HAS_PREINSTALL": "1", "KUIPER_CREATE_GEN": "1"}
            subprocess.run(["bash", str(helper)], env=env, check=True)
            self.assertEqual(kuiper_log.read_text().splitlines(), ["preinstall"])
            self.assertEqual(len(notify_log.read_text().splitlines()), 1)
            self.assertIn("Shell tools ready", notify_log.read_text())

            # 3. No-op run leaves `current` unchanged and sends no extra notification.
            subprocess.run(["bash", str(helper)], env=env, check=True)
            self.assertEqual(len(kuiper_log.read_text().splitlines()), 2)
            self.assertEqual(len(notify_log.read_text().splitlines()), 1)

            # 4. Failing notify-send never fails the unit.
            env = {
                **base_env,
                "KUIPER_HAS_PREINSTALL": "1",
                "KUIPER_CREATE_GEN": "2",
                "NOTIFY_FAILS": "1",
            }
            subprocess.run(["bash", str(helper)], env=env, check=True)
            self.assertEqual(len(notify_log.read_text().splitlines()), 2)

    def test_default_adwaita_cursor_theme(self):
        index = (ROOT / "files/system/desktop/usr/share/icons/default/index.theme").read_text()
        self.assertIn("Inherits=Adwaita", index)
        gtk3 = (ROOT / "files/system/desktop/etc/gtk-3.0/settings.ini").read_text()
        self.assertIn("gtk-cursor-theme-name=Adwaita", gtk3)
        gschema = (
            ROOT / "files/system/desktop/usr/share/glib-2.0/schemas/zz0-mercury-theme.gschema.override"
        ).read_text()
        self.assertIn("cursor-theme='Adwaita'", gschema)

    def test_plymouth_silent_boot_wiring(self):
        kargs_cfg = tomllib.loads(
            (ROOT / "files/system/shared/usr/lib/bootc/kargs.d/10-mercury.toml").read_text()
        )
        kargs = kargs_cfg.get("kargs")
        self.assertEqual(
            kargs, ["quiet", "splash", "loglevel=3", "rd.udev.log_level=3", "nmi_watchdog=0"]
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
            ROOT / "files/system/shared/usr/lib/systemd/system/mercury-oobe-state.service"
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
            ROOT / "files/system/desktop/usr/share/applications/mimeapps.list"
        ).read_text()
        self.assertIn("inode/directory=org.gnome.Nautilus.desktop", mimeapps)
        self.assertIn("text/plain=org.gnome.TextEditor.desktop", mimeapps)
        self.assertIn("audio/mpeg=org.gnome.Decibels.desktop", mimeapps)
        self.assertIn("audio/flac=org.gnome.Decibels.desktop", mimeapps)
        self.assertIn("audio/ogg=org.gnome.Decibels.desktop", mimeapps)

        preinstall = (
            ROOT / "files/system/shared/usr/share/flatpak/preinstall.d/mercury.preinstall"
        ).read_text()
        self.assertIn("[Flatpak Preinstall org.gnome.Decibels]", preinstall)

    def test_flatpak_preinstall_units_and_dispatcher(self):
        service = (
            ROOT / "files/system/shared/usr/lib/systemd/system/mercury-flatpak-preinstall.service"
        ).read_text()
        self.assertIn("ConditionKernelCommandLine=!mercury.live=1", service)
        self.assertNotIn("ConditionACPower=true", service)

        timer = (
            ROOT / "files/system/shared/usr/lib/systemd/system/mercury-flatpak-preinstall.timer"
        ).read_text()
        self.assertIn("OnBootSec=30s", timer)
        self.assertIn("OnUnitInactiveSec=5min", timer)

        dispatcher = (
            ROOT
            / "files/system/shared/usr/lib/NetworkManager/dispatcher.d/90-mercury-flatpak-preinstall"
        )
        self.assertTrue(os.access(dispatcher, os.X_OK))
        subprocess.run(["bash", "-n", str(dispatcher)], check=True)

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            fake_bin = root / "bin"
            state_dir = root / "state"
            preinstall_dir = root / "preinstall.d"
            fake_bin.mkdir()
            state_dir.mkdir()
            preinstall_dir.mkdir()

            preinstall_file = preinstall_dir / "mercury.preinstall"
            preinstall_file.write_text("[Flatpak Preinstall org.gnome.Calculator]\nBranch=stable\n")

            cmdline = root / "cmdline"
            cmdline.write_text("quiet splash\n", encoding="utf-8")

            systemctl_log = root / "systemctl.log"
            fake_systemctl = fake_bin / "systemctl"
            fake_systemctl.write_text(
                """#!/bin/sh
if [ "$1" = "is-active" ]; then
    [ "${GRAPHICAL_ACTIVE:-1}" = 1 ] && exit 0 || exit 3
fi
printf '%s\\n' "$*" >> "$SYSTEMCTL_LOG"
exit 0
""",
                encoding="utf-8",
            )
            fake_systemctl.chmod(0o755)

            base_env = {
                "PATH": f"{fake_bin}:/usr/bin:/bin",
                "MERCURY_CMDLINE": str(cmdline),
                "MERCURY_STATE_DIR": str(state_dir),
                "MERCURY_PREINSTALL_DIR": str(preinstall_dir),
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

            # 3. Skips while graphical.target is inactive (during initial boot).
            subprocess.run(
                ["bash", str(dispatcher), "wlan0", "up"],
                env={**base_env, "GRAPHICAL_ACTIVE": "0"},
                check=True,
            )
            self.assertFalse(systemctl_log.exists())

            # 4. Triggers on wlan0 up and FULL connectivity-change when unstamped.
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

            # 5. Skips once flatpak-preinstall.stamp matches the preinstall hash.
            import hashlib
            digest = hashlib.sha256(preinstall_file.read_bytes()).hexdigest()
            (state_dir / "flatpak-preinstall.stamp").write_text(f"{digest}\n", encoding="utf-8")
            subprocess.run(["bash", str(dispatcher), "wlan0", "up"], env=base_env, check=True)
            self.assertEqual(len(systemctl_log.read_text().splitlines()), 2)

    def test_power_and_sleep_hibernation_defaults(self):
        kargs = tomllib.loads(
            (ROOT / "files/system/shared/usr/lib/bootc/kargs.d/10-mercury.toml").read_text()
        )
        self.assertIn("nmi_watchdog=0", kargs["kargs"])

        sysctl = (ROOT / "files/system/shared/usr/lib/sysctl.d/90-mercury-power.conf").read_text()
        self.assertIn("kernel.nmi_watchdog = 0", sysctl)
        self.assertIn("vm.dirty_writeback_centisecs = 1500", sysctl)

        modprobe = (
            ROOT / "files/system/shared/usr/lib/modprobe.d/90-mercury-power.conf"
        ).read_text()
        self.assertIn("options snd_hda_intel power_save=1 power_save_controller=Y", modprobe)
        self.assertIn("options iwlwifi power_save=1 uapsd_disable=0", modprobe)

        nm = (
            ROOT / "files/system/shared/usr/lib/NetworkManager/conf.d/20-mercury-powersave.conf"
        ).read_text()
        self.assertIn("wifi.powersave=3", nm)
        self.assertIn("ethernet.wake-on-lan=1", nm)

        udev = (
            ROOT / "files/system/shared/usr/lib/udev/rules.d/80-mercury-power.rules"
        ).read_text()
        self.assertIn('ATTR{bInterfaceClass}!="03"', udev)
        self.assertIn('RUN+="/usr/libexec/mercury/power-tune"', udev)

        link = (
            ROOT
            / "files/system/shared/usr/lib/systemd/system/multi-user.target.wants/mercury-power-tune.service"
        )
        self.assertEqual(link.readlink(), Path("../mercury-power-tune.service"))

        sleep = (
            ROOT / "files/system/shared/usr/lib/systemd/sleep.conf.d/50-mercury-sleep.conf"
        ).read_text()
        self.assertIn("AllowSuspendThenHibernate=yes", sleep)
        self.assertIn("HibernateDelaySec=2h", sleep)
        self.assertIn("HibernateOnACPower=no", sleep)
        self.assertIn("SuspendEstimationSec=60min", sleep)

        logind = (
            ROOT / "files/system/shared/usr/lib/systemd/logind.conf.d/50-mercury-power.conf"
        ).read_text()
        self.assertIn("SleepOperation=suspend-then-hibernate suspend", logind)
        self.assertIn("HandleLidSwitch=sleep", logind)
        self.assertIn("HandleLidSwitchExternalPower=suspend", logind)

        bootc_upd = (
            ROOT
            / "files/system/shared/usr/lib/systemd/system/bootc-fetch-apply-updates.service.d/10-mercury.conf"
        ).read_text()
        self.assertIn("ConditionACPower=true", bootc_upd)

        journald = (
            ROOT / "files/system/shared/usr/lib/systemd/journald.conf.d/50-mercury.conf"
        ).read_text()
        self.assertIn("SyncIntervalSec=15m", journald)

    def test_power_tune_switches_between_battery_and_ac(self):
        script = ROOT / "files/system/shared/usr/libexec/mercury/power-tune"
        self.assertTrue(os.access(script, os.X_OK))
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            sys_root = root / "sys"
            proc_root = root / "proc"
            acad = sys_root / "class/power_supply/ACAD"
            acad.mkdir(parents=True)
            (acad / "type").write_text("Mains\n", encoding="utf-8")
            (acad / "online").write_text("0\n", encoding="utf-8")

            nmi = proc_root / "sys/kernel/nmi_watchdog"
            laptop = proc_root / "sys/vm/laptop_mode"
            wb = proc_root / "sys/vm/dirty_writeback_centisecs"
            exp = proc_root / "sys/vm/dirty_expire_centisecs"
            hda = sys_root / "module/snd_hda_intel/parameters/power_save"
            aspm = sys_root / "module/pcie_aspm/parameters/policy"
            for p in (nmi, laptop, wb, exp, hda, aspm):
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text("", encoding="utf-8")

            env = {
                "PATH": "/usr/bin:/bin",
                "MERCURY_SYS_ROOT": str(sys_root),
                "MERCURY_PROC_ROOT": str(proc_root),
            }
            # Battery mode
            subprocess.run([str(script)], env=env, check=True)
            self.assertEqual(nmi.read_text().strip(), "0")
            self.assertEqual(laptop.read_text().strip(), "5")
            self.assertEqual(wb.read_text().strip(), "6000")
            self.assertEqual(exp.read_text().strip(), "6000")
            self.assertEqual(hda.read_text().strip(), "1")
            self.assertEqual(aspm.read_text().strip(), "powersupersave")

            # AC mode
            (acad / "online").write_text("1\n", encoding="utf-8")
            subprocess.run([str(script)], env=env, check=True)
            self.assertEqual(laptop.read_text().strip(), "0")
            self.assertEqual(wb.read_text().strip(), "1500")
            self.assertEqual(exp.read_text().strip(), "3000")
            self.assertEqual(hda.read_text().strip(), "10")
            self.assertEqual(aspm.read_text().strip(), "default")


if __name__ == "__main__":
    unittest.main()
