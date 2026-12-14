"""Unit tests for Mercury's systemd-homed, OOBE plumbing, PAM, and polkit rules."""

from __future__ import annotations

import importlib.machinery
import importlib.util
import json
import subprocess
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
LIBEXEC = REPO_ROOT / "files/system/shared/usr/libexec/mercury"
POLKIT_ACTIONS = REPO_ROOT / "files/system/shared/usr/share/polkit-1/actions"
POLKIT_RULES = REPO_ROOT / "files/system/shared/usr/share/polkit-1/rules.d"


def _load_script(name: str):
    loader = importlib.machinery.SourceFileLoader(name.replace("-", "_"), str(LIBEXEC / name))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    assert spec is not None
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


oobe_state = _load_script("oobe-state")
oobe_finish = _load_script("mercury-oobe-finish")


class TestOobeState(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.cmdline = self.root / "cmdline"
        self.state_dir = self.root / "state"
        self.run_dir = self.root / "run"
        self.homed_dir = self.root / "homed"
        self.passwd = self.root / "passwd"
        self.cmdline.write_text("quiet splash\n", encoding="utf-8")
        self.passwd.write_text(
            "root:x:0:0:root:/root:/bin/bash\n"
            "greeter:x:998:998:Greeter:/var/lib/greeter:/bin/bash\n"
            "nobody:x:65534:65534:Nobody:/:/usr/sbin/nologin\n",
            encoding="utf-8",
        )

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _mode(self, **kw) -> str:
        return oobe_state.determine_mode(
            cmdline_path=self.cmdline, state_dir=self.state_dir, run_dir=self.run_dir,
            homed_dir=self.homed_dir, passwd_path=self.passwd, **kw,
        )

    def test_fresh_install_activates_oobe(self) -> None:
        self.assertEqual(self._mode(), "oobe")
        self.assertTrue((self.run_dir / "oobe-active").is_file())
        self.assertFalse((self.run_dir / "live-mode").exists())
        self.assertFalse((self.state_dir / "oobe-complete").exists())

    def test_live_cmdline_sets_live_mode_and_autologin(self) -> None:
        self.run_dir.mkdir(parents=True)
        (self.run_dir / "oobe-active").write_text("", encoding="utf-8")
        self.cmdline.write_text("mercury.live=1 quiet\n", encoding="utf-8")
        greetd_conf = self.root / "etc/greetd/config.toml"
        greetd_conf.parent.mkdir(parents=True)
        greetd_conf.write_text('[terminal]\nvt = 1\n\n[default_session]\nuser = "greeter"\n', encoding="utf-8")
        live_home = self.root / "home/live"

        self.assertEqual(self._mode(greetd_config=greetd_conf, live_home=live_home, create_live_user=False), "live")
        live_marker = self.run_dir / "live-mode"
        self.assertEqual(live_marker.stat().st_mode & 0o777, 0o755)
        self.assertFalse((self.run_dir / "oobe-active").exists())

        conf_text = greetd_conf.read_text(encoding="utf-8")
        self.assertIn("[initial_session]", conf_text)
        self.assertIn('user = "live"', conf_text)
        oobe_state.setup_live_session(passwd_path=self.passwd, greetd_config=greetd_conf, live_home=live_home, create_user=False)
        self.assertEqual(greetd_conf.read_text(encoding="utf-8").count("[initial_session]"), 1)
        self.assertEqual(json.loads((live_home / ".config/triton/config.json").read_text()), {"lock": {"auto_lock": False}})

    def test_oobe_disabled_or_existing_user_skips_oobe(self) -> None:
        self.cmdline.write_text("quiet mercury.oobe=0\n", encoding="utf-8")
        self.assertEqual(self._mode(), "greeter")

        self.cmdline.write_text("quiet\n", encoding="utf-8")
        with self.passwd.open("a", encoding="utf-8") as fh:
            fh.write("svc:x:1000:1000:Svc:/nonexistent:/usr/sbin/nologin\n")
        self.assertEqual(self._mode(), "oobe")

        self.homed_dir.mkdir(parents=True)
        (self.homed_dir / "sid.identity").write_text("{}", encoding="utf-8")
        self.assertEqual(self._mode(), "greeter")
        self.assertTrue((self.state_dir / "oobe-complete").is_file())


class TestOobeFinish(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.state_dir, self.run_dir, self.homed_dir = self.root / "state", self.root / "run", self.root / "homed"
        self.passwd = self.root / "passwd"
        self.run_dir.mkdir(parents=True)
        self.homed_dir.mkdir(parents=True)
        self.passwd.write_text("root:x:0:0:root:/root:/bin/bash\n", encoding="utf-8")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _finish(self, **kw):
        return oobe_finish.finish_oobe(
            state_dir=self.state_dir, run_dir=self.run_dir, homed_dir=self.homed_dir,
            passwd_path=self.passwd, require_root=False, **kw,
        )

    def test_fails_closed_without_active_marker_or_user(self) -> None:
        (self.homed_dir / "sid.identity").write_text("{}", encoding="utf-8")
        with self.assertRaises(oobe_finish.OobeFinishError):
            self._finish()
        (self.homed_dir / "sid.identity").unlink()
        (self.run_dir / "oobe-active").write_text("", encoding="utf-8")
        with self.assertRaises(oobe_finish.OobeFinishError):
            self._finish()
        self.assertFalse((self.state_dir / "oobe-complete").exists())

    def test_completes_oobe_and_clears_markers(self) -> None:
        (self.run_dir / "oobe-active").write_text("", encoding="utf-8")
        (self.homed_dir / "sid.identity").write_text("{}", encoding="utf-8")
        handoff = self.root / "install-handoff.json"
        handoff.write_text('{"installed_from_live": true}\n', encoding="utf-8")
        res = self._finish(handoff_file=handoff)
        self.assertEqual(res["status"], "complete")
        self.assertTrue((self.state_dir / "oobe-complete").is_file())
        self.assertFalse((self.run_dir / "oobe-active").exists())
        self.assertFalse(handoff.exists())

    def test_optional_tpm2_and_secure_boot_enrollment(self) -> None:
        (self.run_dir / "oobe-active").write_text("", encoding="utf-8")
        (self.homed_dir / "sid.identity").write_text("{}", encoding="utf-8")
        fake_tpm, fake_sb = self.root / "tpmrm0", self.root / "mercury-secure-boot"
        fake_pcr_pub = self.root / "tpm2-pcr-public-key.pem"
        fake_tpm.write_text("", encoding="utf-8")
        fake_sb.write_text("#!/bin/sh\n", encoding="utf-8")
        fake_pcr_pub.write_text("-----BEGIN PUBLIC KEY-----\n", encoding="utf-8")
        calls: list[list[str]] = []

        def fake_run(cmd, **kwargs):
            calls.append(cmd)
            if cmd[:2] == ["mokutil", "--sb-state"]:
                return subprocess.CompletedProcess(cmd, 0, stdout="SecureBoot enabled\n", stderr="")
            if cmd[:3] == ["mokutil", "--ignore-keyring", "--test-key"]:
                return subprocess.CompletedProcess(cmd, 0, stdout="already enrolled\n", stderr="")
            if cmd[0] == "lsblk":
                return subprocess.CompletedProcess(cmd, 0, stdout="/dev/vda1 vfat\n/dev/vda2 crypto_LUKS\n", stderr="")
            if cmd[0] == "systemd-cryptenroll":
                self.assertEqual(kwargs["env"]["PASSWORD"], "secret-pass")
            elif cmd[0] == str(fake_sb):
                self.assertNotIn("env", kwargs)
            return subprocess.CompletedProcess(cmd, 0, stdout="ok\n", stderr="")

        res = self._finish(enroll_tpm=True, passphrase=b"secret-pass", enroll_sb=True,
                           runner=fake_run, tpm_path=fake_tpm, sb_helper=fake_sb,
                           tpm_pcr_public_key=fake_pcr_pub)
        self.assertEqual(res["tpm2_enrolled_devices"], ["/dev/vda2"])
        self.assertTrue(res["secure_boot_enrolled"])
        self.assertIn(
            [
                "systemd-cryptenroll",
                "--tpm2-device=auto",
                f"--tpm2-public-key={fake_pcr_pub}",
                "--tpm2-public-key-pcrs=11",
                "--tpm2-pcrs=7",
                "--tpm2-pcrlock=",
                "/dev/vda2",
            ],
            calls,
        )
        self.assertIn([str(fake_sb), "enroll", "--yes"], calls)

    def test_tpm2_enrollment_fails_closed_without_secure_boot_or_pcr_pubkey(self) -> None:
        fake_tpm = self.root / "tpmrm0"
        fake_tpm.write_text("", encoding="utf-8")

        def sb_disabled(cmd, **kwargs):
            return subprocess.CompletedProcess(cmd, 0, stdout="SecureBoot disabled\n", stderr="")

        with self.assertRaisesRegex(oobe_finish.OobeFinishError, "Secure Boot"):
            oobe_finish.enroll_tpm2(passphrase=b"pw", runner=sb_disabled, tpm_path=fake_tpm)

        def sb_enabled(cmd, **kwargs):
            if cmd[:2] == ["mokutil", "--sb-state"]:
                return subprocess.CompletedProcess(cmd, 0, stdout="SecureBoot enabled\n", stderr="")
            if cmd[:3] == ["mokutil", "--ignore-keyring", "--test-key"]:
                return subprocess.CompletedProcess(cmd, 0, stdout="already enrolled\n", stderr="")
            return subprocess.CompletedProcess(cmd, 0, stdout="/dev/vda2 crypto_LUKS\n", stderr="")

        with self.assertRaises(oobe_finish.OobeFinishError):
            oobe_finish.enroll_tpm2(
                passphrase=b"pw",
                runner=sb_enabled,
                tpm_path=fake_tpm,
                pcr_public_key=self.root / "missing.pem",
            )


class TestGreetdAndFlatpakNotify(unittest.TestCase):
    def test_greetd_session_launches_triton_oobe_when_active(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            run_dir, fake_bin, share = root / "run", root / "bin", root / "share"
            for d in (run_dir, fake_bin, share):
                d.mkdir()
            (run_dir / "oobe-active").write_text("", encoding="utf-8")
            (share / "triton-oobe-niri.kdl").write_text("// test\n", encoding="utf-8")
            niri = fake_bin / "niri"
            niri.write_text('#!/bin/sh\nprintf "%s\n" "$*" > "$NIRI_LOG"\n', encoding="utf-8")
            niri.chmod(0o755)
            env = {"PATH": f"{fake_bin}:/usr/bin:/bin", "MERCURY_RUN_DIR": str(run_dir),
                   "MERCURY_GREETD_SHARE": str(share), "NIRI_LOG": str(root / "niri.log")}
            proc = subprocess.run(["bash", str(LIBEXEC / "greetd-session")], env=env, capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertIn("triton-oobe-niri.kdl", (root / "niri.log").read_text())

    def test_flatpak_notify_once_per_stamp(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            state_dir, xdg_state, fake_bin = root / "state", root / "xdg-state", root / "bin"
            for d in (state_dir, xdg_state, fake_bin):
                d.mkdir()
            notify_log = root / "notify.log"
            ns = fake_bin / "notify-send"
            ns.write_text('#!/bin/sh\n[ "${NOTIFY_SEND_FAILS:-0}" = 1 ] && exit 1\nprintf "%s\n" "$*" >> "$NOTIFY_LOG"\n')
            ns.chmod(0o755)
            env = {"PATH": f"{fake_bin}:/usr/bin:/bin", "MERCURY_STATE_DIR": str(state_dir),
                   "XDG_STATE_HOME": str(xdg_state), "NOTIFY_LOG": str(notify_log), "HOME": str(root / "home")}
            stamp, seen = state_dir / "flatpak-preinstall.stamp", xdg_state / "mercury/flatpak-preinstall-notified"
            run = lambda: subprocess.run(["bash", str(LIBEXEC / "flatpak-notify")], env=env, capture_output=True, text=True)

            self.assertEqual(run().returncode, 0)
            self.assertFalse(notify_log.exists())
            stamp.write_text("hash-one\n")
            env["NOTIFY_SEND_FAILS"] = "1"
            self.assertNotEqual(run().returncode, 0)
            self.assertFalse(seen.exists())
            env["NOTIFY_SEND_FAILS"] = "0"
            self.assertEqual(run().returncode, 0)
            self.assertEqual(seen.read_text(), "hash-one\n")
            self.assertEqual(run().returncode, 0)
            self.assertEqual(len(notify_log.read_text().splitlines()), 1)
            stamp.write_text("hash-two\n")
            self.assertEqual(run().returncode, 0)
            self.assertEqual(len(notify_log.read_text().splitlines()), 2)


class TestStaticConfigInvariants(unittest.TestCase):
    def test_shell_scripts_and_secure_boot_enroll_flags(self) -> None:
        sb = REPO_ROOT / "files/secure-boot/mercury-secure-boot"
        for script in (LIBEXEC / "greetd-session", LIBEXEC / "flatpak-notify", sb):
            subprocess.run(["bash", "-n", str(script)], check=True)
        proc = subprocess.run(["bash", str(sb), "enroll", "--definitely-unknown"], capture_output=True, text=True)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("unknown enroll option: --definitely-unknown", proc.stderr)

    def test_triton_oobe_and_live_installer_wiring(self) -> None:
        text = (REPO_ROOT / "files/system/shared/usr/share/mercury/greetd/triton-oobe-niri.kdl").read_text()
        for needle in ("spawn-sh-at-startup", "/usr/bin/triton oobe", "systemd-cat -t mercury-oobe"):
            self.assertIn(needle, text)
        desktop_root = REPO_ROOT / "files/system/desktop"
        unit = (desktop_root / "usr/lib/systemd/user/mercury-live-installer.service").read_text()
        self.assertIn("ConditionKernelCommandLine=mercury.live=1", unit)
        self.assertIn("ExecStart=/usr/bin/triton installer", unit)
        self.assertTrue((desktop_root / "usr/lib/systemd/user/niri.service.wants/mercury-live-installer.service").is_file())
        desktop = (desktop_root / "usr/share/applications/org.triton.Installer.desktop").read_text()
        self.assertIn("TryExec=/run/mercury/live-mode", desktop)

    def test_homed_pam_and_polkit_invariants(self) -> None:
        self.assertIn("DefaultStorage=subvolume",
                      (REPO_ROOT / "files/system/shared/usr/lib/systemd/homed.conf.d/10-mercury.conf").read_text())
        greetd_bst = (REPO_ROOT / "elements/desktop/greetd.bst").read_text()
        self.assertIn('command = "/usr/libexec/mercury/greetd-session"', greetd_bst)
        self.assertLess(greetd_bst.index("-session   optional   pam_systemd_home.so"),
                        greetd_bst.index("session    optional   pam_systemd.so"))
        self.assertLess(greetd_bst.index("session    optional   pam_systemd.so"),
                        greetd_bst.index("session    optional   pam_oo7.so"))

        for name, expected_id in (("io.mercury.install.policy", "io.mercury.install"),
                                  ("io.mercury.oobe.policy", "io.mercury.oobe.finish")):
            action = ET.parse(POLKIT_ACTIONS / name).find(".//action")
            assert action is not None
            self.assertEqual(action.attrib["id"], expected_id)
            for tag in ("allow_any", "allow_inactive", "allow_active"):
                self.assertEqual(action.find(f"./defaults/{tag}").text, "auth_admin")

        oobe_rules = (POLKIT_RULES / "40-mercury-oobe.rules").read_text()
        self.assertIn('subject.user !== "greeter"', oobe_rules)
        self.assertIn("/run/mercury/oobe-active", oobe_rules)
        live_rules = (POLKIT_RULES / "40-mercury-live.rules").read_text()
        self.assertIn('subject.user !== "live"', live_rules)
        self.assertIn("io.mercury.install", live_rules)


if __name__ == "__main__":
    unittest.main()
