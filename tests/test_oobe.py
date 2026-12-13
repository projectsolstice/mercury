"""Unit tests for Mercury's systemd-homed, OOBE plumbing, PAM, and polkit rules."""

from __future__ import annotations

import importlib.machinery
import importlib.util
import json
import os
import socket
import struct
import subprocess
import tempfile
import threading
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
LIBEXEC = REPO_ROOT / "files/system/shared/usr/libexec/mercury"
POLKIT_ACTIONS = REPO_ROOT / "files/system/shared/usr/share/polkit-1/actions"
POLKIT_RULES = REPO_ROOT / "files/system/shared/usr/share/polkit-1/rules.d"


def _load_script(name: str):
    path = LIBEXEC / name
    loader = importlib.machinery.SourceFileLoader(name.replace("-", "_"), str(path))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    assert spec is not None
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


oobe_state = _load_script("oobe-state")
oobe_finish = _load_script("mercury-oobe-finish")
oobe_tui = _load_script("mercury-oobe-tui")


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

    def test_fresh_install_activates_oobe(self) -> None:
        mode = oobe_state.determine_mode(
            cmdline_path=self.cmdline,
            state_dir=self.state_dir,
            run_dir=self.run_dir,
            homed_dir=self.homed_dir,
            passwd_path=self.passwd,
        )
        self.assertEqual(mode, "oobe")
        self.assertTrue((self.run_dir / "oobe-active").is_file())
        self.assertFalse((self.run_dir / "live-mode").exists())
        self.assertFalse((self.state_dir / "oobe-complete").exists())

    def test_live_cmdline_sets_live_mode_and_clears_oobe(self) -> None:
        self.run_dir.mkdir(parents=True)
        (self.run_dir / "oobe-active").write_text("", encoding="utf-8")
        self.cmdline.write_text("mercury.live=1 quiet\n", encoding="utf-8")
        greetd_conf = self.root / "etc" / "greetd" / "config.toml"
        greetd_conf.parent.mkdir(parents=True)
        greetd_conf.write_text(
            '[terminal]\nvt = 1\n\n[default_session]\nuser = "greeter"\n'
            'command = "/usr/libexec/mercury/greetd-session"\n',
            encoding="utf-8",
        )
        live_home = self.root / "home" / "live"
        mode = oobe_state.determine_mode(
            cmdline_path=self.cmdline,
            state_dir=self.state_dir,
            run_dir=self.run_dir,
            homed_dir=self.homed_dir,
            passwd_path=self.passwd,
            greetd_config=greetd_conf,
            live_home=live_home,
            create_live_user=False,
        )
        self.assertEqual(mode, "live")
        live_marker = self.run_dir / "live-mode"
        self.assertTrue(live_marker.is_file())
        self.assertEqual(live_marker.stat().st_mode & 0o777, 0o755)
        self.assertFalse((self.run_dir / "oobe-active").exists())

        # Autologin configured idempotently via [initial_session]
        conf_text = greetd_conf.read_text(encoding="utf-8")
        self.assertIn("[initial_session]", conf_text)
        self.assertIn('user = "live"', conf_text)
        self.assertIn('command = "/usr/bin/niri-session"', conf_text)
        oobe_state.setup_live_session(
            passwd_path=self.passwd,
            greetd_config=greetd_conf,
            live_home=live_home,
            create_user=False,
        )
        self.assertEqual(greetd_conf.read_text(encoding="utf-8").count("[initial_session]"), 1)

        # Idle auto-lock disabled in live session
        triton_conf = json.loads(
            (live_home / ".config" / "triton" / "config.json").read_text(encoding="utf-8")
        )
        self.assertEqual(triton_conf, {"lock": {"auto_lock": False}})

    def test_oobe_disabled_by_karg(self) -> None:
        self.cmdline.write_text("quiet mercury.oobe=0\n", encoding="utf-8")
        mode = oobe_state.determine_mode(
            cmdline_path=self.cmdline,
            state_dir=self.state_dir,
            run_dir=self.run_dir,
            homed_dir=self.homed_dir,
            passwd_path=self.passwd,
        )
        self.assertEqual(mode, "greeter")
        self.assertFalse((self.run_dir / "oobe-active").exists())

    def test_existing_homed_user_auto_completes_oobe(self) -> None:
        self.homed_dir.mkdir(parents=True)
        (self.homed_dir / "sid.identity").write_text("{}", encoding="utf-8")
        mode = oobe_state.determine_mode(
            cmdline_path=self.cmdline,
            state_dir=self.state_dir,
            run_dir=self.run_dir,
            homed_dir=self.homed_dir,
            passwd_path=self.passwd,
        )
        self.assertEqual(mode, "greeter")
        self.assertTrue((self.state_dir / "oobe-complete").is_file())
        self.assertFalse((self.run_dir / "oobe-active").exists())

    def test_existing_passwd_human_user_auto_completes_oobe(self) -> None:
        with self.passwd.open("a", encoding="utf-8") as fh:
            fh.write("sid:x:1000:1000:Sid:/home/sid:/bin/bash\n")
        mode = oobe_state.determine_mode(
            cmdline_path=self.cmdline,
            state_dir=self.state_dir,
            run_dir=self.run_dir,
            homed_dir=self.homed_dir,
            passwd_path=self.passwd,
        )
        self.assertEqual(mode, "greeter")
        self.assertTrue((self.state_dir / "oobe-complete").is_file())

    def test_nologin_uid_1000_does_not_skip_oobe(self) -> None:
        with self.passwd.open("a", encoding="utf-8") as fh:
            fh.write("svc:x:1000:1000:Svc:/nonexistent:/usr/sbin/nologin\n")
        mode = oobe_state.determine_mode(
            cmdline_path=self.cmdline,
            state_dir=self.state_dir,
            run_dir=self.run_dir,
            homed_dir=self.homed_dir,
            passwd_path=self.passwd,
        )
        self.assertEqual(mode, "oobe")


class TestOobeFinish(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.state_dir = self.root / "state"
        self.run_dir = self.root / "run"
        self.homed_dir = self.root / "homed"
        self.passwd = self.root / "passwd"
        self.run_dir.mkdir(parents=True)
        self.homed_dir.mkdir(parents=True)
        self.passwd.write_text("root:x:0:0:root:/root:/bin/bash\n", encoding="utf-8")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_fails_closed_when_oobe_not_active(self) -> None:
        (self.homed_dir / "sid.identity").write_text("{}", encoding="utf-8")
        with self.assertRaises(oobe_finish.OobeFinishError):
            oobe_finish.finish_oobe(
                state_dir=self.state_dir,
                run_dir=self.run_dir,
                homed_dir=self.homed_dir,
                passwd_path=self.passwd,
                require_root=False,
            )

    def test_fails_closed_when_no_user_created(self) -> None:
        (self.run_dir / "oobe-active").write_text("", encoding="utf-8")
        with self.assertRaises(oobe_finish.OobeFinishError):
            oobe_finish.finish_oobe(
                state_dir=self.state_dir,
                run_dir=self.run_dir,
                homed_dir=self.homed_dir,
                passwd_path=self.passwd,
                require_root=False,
            )
        self.assertFalse((self.state_dir / "oobe-complete").exists())

    def test_completes_oobe_and_clears_active_marker(self) -> None:
        (self.run_dir / "oobe-active").write_text("", encoding="utf-8")
        (self.homed_dir / "sid.identity").write_text("{}", encoding="utf-8")
        handoff = self.root / "install-handoff.json"
        handoff.write_text('{"installed_from_live": true}\n', encoding="utf-8")
        res = oobe_finish.finish_oobe(
            state_dir=self.state_dir,
            run_dir=self.run_dir,
            homed_dir=self.homed_dir,
            passwd_path=self.passwd,
            handoff_file=handoff,
            require_root=False,
        )
        self.assertEqual(res["status"], "complete")
        self.assertTrue((self.state_dir / "oobe-complete").is_file())
        self.assertFalse((self.run_dir / "oobe-active").exists())
        self.assertFalse(handoff.exists())

    def test_optional_tpm2_and_secure_boot_enrollment(self) -> None:
        (self.run_dir / "oobe-active").write_text("", encoding="utf-8")
        (self.homed_dir / "sid.identity").write_text("{}", encoding="utf-8")
        fake_tpm = self.root / "tpmrm0"
        fake_tpm.write_text("", encoding="utf-8")
        fake_sb = self.root / "mercury-secure-boot"
        fake_sb.write_text("#!/bin/sh\n", encoding="utf-8")

        calls: list[list[str]] = []

        def fake_run(cmd, **kwargs):
            calls.append(cmd)
            if cmd[0] == "lsblk":
                return subprocess.CompletedProcess(
                    cmd, 0, stdout="/dev/vda1 vfat\n/dev/vda2 crypto_LUKS\n", stderr=""
                )
            if cmd[0] == "systemd-cryptenroll":
                self.assertEqual(kwargs["env"]["PASSWORD"], "secret-pass")
                self.assertTrue(kwargs.get("capture_output"))
            if cmd[0] == str(fake_sb):
                self.assertTrue(kwargs.get("capture_output"))
            return subprocess.CompletedProcess(cmd, 0, stdout="verbose output\n", stderr="")

        res = oobe_finish.finish_oobe(
            state_dir=self.state_dir,
            run_dir=self.run_dir,
            homed_dir=self.homed_dir,
            passwd_path=self.passwd,
            enroll_tpm=True,
            passphrase=b"secret-pass",
            enroll_sb=True,
            require_root=False,
            runner=fake_run,
            tpm_path=fake_tpm,
            sb_helper=fake_sb,
        )
        self.assertEqual(res["tpm2_enrolled_devices"], ["/dev/vda2"])
        self.assertTrue(res["secure_boot_enrolled"])
        self.assertIn(
            ["systemd-cryptenroll", "--tpm2-device=auto", "--tpm2-pcrs=7", "/dev/vda2"],
            calls,
        )
        self.assertIn([str(fake_sb), "enroll", "--yes"], calls)


class TestGreetdIpcAndRouting(unittest.TestCase):
    def test_greetd_login_ipc_handshake(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            sock_path = os.path.join(td, "greetd.sock")
            seen: list[dict[str, object]] = []
            ready = threading.Event()

            def server() -> None:
                with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as srv:
                    srv.bind(sock_path)
                    srv.listen(1)
                    ready.set()
                    conn, _ = srv.accept()
                    with conn:
                        for reply in (
                            {"type": "auth_message", "auth_message_type": "secret", "auth_message": "Password:"},
                            {"type": "success"},
                            {"type": "success"},
                        ):
                            hdr = oobe_tui._recv_exact(conn, 4)
                            (length,) = struct.unpack("=I", hdr)
                            req = json.loads(oobe_tui._recv_exact(conn, length).decode())
                            seen.append(req)
                            body = json.dumps(reply).encode()
                            conn.sendall(struct.pack("=I", len(body)) + body)

            t = threading.Thread(target=server, daemon=True)
            t.start()
            self.assertTrue(ready.wait(timeout=2), "greetd test server failed to listen")

            oobe_tui.greetd_login("sid", "hunter2", sock_path=sock_path)
            t.join(timeout=2)
            self.assertEqual(seen[0], {"type": "create_session", "username": "sid"})
            self.assertEqual(
                seen[1],
                {"type": "post_auth_message_response", "response": "hunter2"},
            )
            self.assertEqual(
                seen[2],
                {"type": "start_session", "cmd": ["/usr/bin/niri-session"], "env": []},
            )

    def test_oobe_tui_reads_default_user_shell_from_useradd(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            missing = root / "missing"
            self.assertEqual(oobe_tui.default_user_shell(missing), "/usr/bin/fish")

            custom = root / "useradd"
            custom.write_text("# comment\nSHELL=/usr/bin/zsh\n", encoding="utf-8")
            self.assertEqual(oobe_tui.default_user_shell(custom), "/usr/bin/zsh")

            invalid = root / "useradd-invalid"
            invalid.write_text("SHELL=fish\n", encoding="utf-8")
            self.assertEqual(oobe_tui.default_user_shell(invalid), "/usr/bin/fish")

            repo_useradd = REPO_ROOT / "files/system/shared/etc/default/useradd"
            self.assertEqual(oobe_tui.default_user_shell(repo_useradd), "/usr/bin/fish")

    def test_greetd_session_routes_by_markers(self) -> None:
        dispatcher = LIBEXEC / "greetd-session"
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            run_dir = root / "run"
            run_dir.mkdir()
            fake_bin = root / "bin"
            fake_bin.mkdir()
            for name in ("mercury-install-tui", "mercury-oobe-tui"):
                p = fake_bin / name
                p.write_text(f"#!/bin/sh\necho RAN:{name}\n", encoding="utf-8")
                p.chmod(0o755)

            env = os.environ.copy()
            env["MERCURY_RUN_DIR"] = str(run_dir)
            env["MERCURY_LIBEXEC_DIR"] = str(fake_bin)
            env["MERCURY_GREETD_SHARE"] = str(root / "empty-share")
            env["PATH"] = "/usr/bin:/bin"

            (run_dir / "oobe-active").write_text("", encoding="utf-8")
            proc = subprocess.run(
                ["bash", str(dispatcher)],
                env=env,
                capture_output=True,
                text=True,
                check=True,
            )
            self.assertEqual(proc.stdout.strip(), "RAN:mercury-oobe-tui")


class TestGreetdSessionTriton(unittest.TestCase):
    def _fixture(self, root: Path, marker: str) -> dict[str, str]:
        run_dir = root / "run"
        fake_bin = root / "bin"
        share = root / "share"
        runtime_dir = root / "xdg-runtime"
        for directory in (run_dir, fake_bin, share, runtime_dir):
            directory.mkdir(parents=True)
        (run_dir / marker).write_text("", encoding="utf-8")

        for name in (
            "triton-oobe-niri.kdl",
            "oobe-niri.kdl",
        ):
            (share / name).write_text("// test config\n", encoding="utf-8")

        for name in ("mercury-oobe-tui",):
            tui = fake_bin / name
            tui.write_text(f"#!/bin/sh\necho RAN:{name}\n", encoding="utf-8")
            tui.chmod(0o755)

        triton = fake_bin / "triton"
        triton.write_text(
            r"""#!/bin/sh
printf '%s\n' "$*" >> "$TRITON_LOG"
[ "$2" = "--help" ]
""",
            encoding="utf-8",
        )
        triton.chmod(0o755)

        niri = fake_bin / "niri"
        niri.write_text(
            r"""#!/bin/sh
printf '%s\n' "$*" >> "$NIRI_LOG"
case "$2" in
    *triton-*-niri.kdl)
        if [ "${NIRI_TRITON_FAILS:-0}" = 1 ]; then
            touch "$TRITON_SETUP_FAILED"
        fi
        exit 0
        ;;
    *) exit 1 ;;
esac
""",
            encoding="utf-8",
        )
        niri.chmod(0o755)

        return {
            "PATH": f"{fake_bin}:/usr/bin:/bin",
            "MERCURY_RUN_DIR": str(run_dir),
            "MERCURY_LIBEXEC_DIR": str(fake_bin),
            "MERCURY_GREETD_SHARE": str(share),
            "XDG_RUNTIME_DIR": str(runtime_dir),
            "TRITON_LOG": str(root / "triton.log"),
            "NIRI_LOG": str(root / "niri.log"),
        }

    def _run_session(self, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["bash", str(LIBEXEC / "greetd-session")],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )

    def test_triton_graphical_sessions_are_used_when_available(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            env = self._fixture(root, "oobe-active")
            proc = self._run_session(env)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(proc.stdout, "")
            self.assertEqual(
                (root / "triton.log").read_text(encoding="utf-8").strip(),
                "oobe --help",
            )
            self.assertIn("triton-oobe-niri.kdl", (root / "niri.log").read_text(encoding="utf-8"))
            self.assertFalse((root / "xdg-runtime" / "triton-oobe-failed").exists())

    def test_triton_failure_falls_back_to_tui(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            env = self._fixture(root, "oobe-active")
            env["NIRI_TRITON_FAILS"] = "1"
            proc = self._run_session(env)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(proc.stdout.strip(), "RAN:mercury-oobe-tui")
            self.assertTrue((root / "xdg-runtime" / "triton-oobe-failed").exists())

    def test_tui_preference_skips_triton(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            env = self._fixture(root, "oobe-active")
            env["MERCURY_OOBE_UI"] = "tui"
            proc = self._run_session(env)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(proc.stdout.strip(), "RAN:mercury-oobe-tui")
            self.assertFalse((root / "triton.log").exists())


class TestFlatpakNotify(unittest.TestCase):
    def test_notifies_once_and_only_records_successful_delivery(self) -> None:
        script = LIBEXEC / "flatpak-notify"
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            state_dir = root / "state"
            xdg_state = root / "xdg-state"
            fake_bin = root / "bin"
            for directory in (state_dir, xdg_state, fake_bin):
                directory.mkdir(parents=True)

            notify_log = root / "notify.log"
            notify_send = fake_bin / "notify-send"
            notify_send.write_text(
                r"""#!/bin/sh
[ "${NOTIFY_SEND_FAILS:-0}" = 1 ] && exit 1
printf '%s\n' "$*" >> "$NOTIFY_LOG"
""",
                encoding="utf-8",
            )
            notify_send.chmod(0o755)

            env = {
                "PATH": f"{fake_bin}:/usr/bin:/bin",
                "MERCURY_STATE_DIR": str(state_dir),
                "XDG_STATE_HOME": str(xdg_state),
                "NOTIFY_LOG": str(notify_log),
                "HOME": str(root / "home"),
            }
            stamp = state_dir / "flatpak-preinstall.stamp"
            seen = xdg_state / "mercury/flatpak-preinstall-notified"

            proc = subprocess.run(
                ["bash", str(script)], env=env, capture_output=True, text=True, check=False
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertFalse(notify_log.exists())

            stamp.write_text("", encoding="utf-8")
            proc = subprocess.run(
                ["bash", str(script)], env=env, capture_output=True, text=True, check=False
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertFalse(notify_log.exists())

            stamp.write_text("hash-one\n", encoding="utf-8")
            env["NOTIFY_SEND_FAILS"] = "1"
            proc = subprocess.run(
                ["bash", str(script)], env=env, capture_output=True, text=True, check=False
            )
            self.assertNotEqual(proc.returncode, 0)
            self.assertFalse(seen.exists())
            self.assertFalse(notify_log.exists())

            env["NOTIFY_SEND_FAILS"] = "0"
            proc = subprocess.run(
                ["bash", str(script)], env=env, capture_output=True, text=True, check=False
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(seen.read_text(encoding="utf-8"), "hash-one\n")
            lines = notify_log.read_text(encoding="utf-8").splitlines()
            self.assertEqual(len(lines), 1)
            self.assertIn("--app-name=Mercury", lines[0])
            self.assertIn("--icon=system-software-install", lines[0])
            self.assertIn("Default apps ready", lines[0])
            self.assertIn("Your preinstalled applications are ready to use.", lines[0])

            proc = subprocess.run(
                ["bash", str(script)], env=env, capture_output=True, text=True, check=False
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(len(notify_log.read_text(encoding="utf-8").splitlines()), 1)

            stamp.write_text("hash-two\n", encoding="utf-8")
            proc = subprocess.run(
                ["bash", str(script)], env=env, capture_output=True, text=True, check=False
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(seen.read_text(encoding="utf-8"), "hash-two\n")
            self.assertEqual(len(notify_log.read_text(encoding="utf-8").splitlines()), 2)


class TestStaticConfigInvariants(unittest.TestCase):
    def test_session_shell_scripts_have_valid_bash_syntax(self) -> None:
        for script in (
            LIBEXEC / "greetd-session",
            LIBEXEC / "flatpak-notify",
            REPO_ROOT / "files/secure-boot/mercury-secure-boot",
        ):
            with self.subTest(script=script):
                subprocess.run(["bash", "-n", str(script)], check=True)

    def test_secure_boot_enroll_supports_yes_and_rejects_unknown_options(self) -> None:
        script = REPO_ROOT / "files/secure-boot/mercury-secure-boot"
        text = script.read_text(encoding="utf-8")
        self.assertIn("--yes | -y) yes=1", text)
        self.assertIn(
            '[ "$yes" -eq 1 ] || [ -t 0 ] || die "interactive terminal required"',
            text,
        )
        self.assertIn('if [ "$yes" -ne 1 ]; then', text)

        proc = subprocess.run(
            ["bash", str(script), "enroll", "--definitely-unknown"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("unknown enroll option: --definitely-unknown", proc.stderr)

    def test_triton_oobe_niri_config_spawns_oobe(self) -> None:
        greetd_dir = REPO_ROOT / "files/system/shared/usr/share/mercury/greetd"
        self.assertFalse((greetd_dir / "triton-live-niri.kdl").exists())
        self.assertFalse((greetd_dir / "live-niri.kdl").exists())

        text = (greetd_dir / "triton-oobe-niri.kdl").read_text(encoding="utf-8")
        self.assertIn("spawn-sh-at-startup", text)
        self.assertIn("/usr/bin/triton oobe", text)
        self.assertIn(r'touch \"$TRITON_SETUP_FAILED\"', text)
        self.assertIn("systemd-cat -t mercury-oobe", text)
        self.assertIn("skip-at-startup", text)
        self.assertIn("hot-corners", text)
        self.assertIn('background-color "#000000"', text)
        self.assertIn("binds", text)

    def test_live_installer_autostart_and_desktop_entry(self) -> None:
        desktop_root = REPO_ROOT / "files/system/desktop"
        unit = (
            desktop_root / "usr/lib/systemd/user/mercury-live-installer.service"
        ).read_text(encoding="utf-8")
        self.assertIn("ConditionKernelCommandLine=mercury.live=1", unit)
        self.assertIn("ExecStart=/usr/bin/triton installer", unit)
        self.assertIn("WantedBy=niri.service", unit)

        self.assertTrue((desktop_root / "usr/lib/systemd/user/niri.service.wants/mercury-live-installer.service").is_file())

        desktop = (
            desktop_root / "usr/share/applications/org.triton.Installer.desktop"
        ).read_text(encoding="utf-8")
        self.assertIn("Exec=/usr/bin/triton installer", desktop)
        self.assertIn("TryExec=/run/mercury/live-mode", desktop)

    def test_flatpak_notify_user_units_match_update_notify_enablement(self) -> None:
        user_dir = REPO_ROOT / "files/system/shared/usr/lib/systemd/user"
        path_unit = (user_dir / "mercury-flatpak-notify.path").read_text(encoding="utf-8")
        service = (user_dir / "mercury-flatpak-notify.service").read_text(encoding="utf-8")
        self.assertIn("PathChanged=/var/lib/mercury/flatpak-preinstall.stamp", path_unit)
        self.assertNotIn("PathExists=", path_unit)
        self.assertIn("WantedBy=default.target", path_unit)
        self.assertIn("Type=oneshot", service)
        self.assertIn("ExecStart=/usr/libexec/mercury/flatpak-notify", service)
        self.assertTrue((user_dir / "default.target.wants/mercury-flatpak-notify.path").is_file())

    def test_homed_conf_uses_subvolume(self) -> None:
        conf = (
            REPO_ROOT
            / "files/system/shared/usr/lib/systemd/homed.conf.d/10-mercury.conf"
        ).read_text(encoding="utf-8")
        self.assertIn("DefaultStorage=subvolume", conf)

    def test_greetd_pam_wires_homed_and_oo7_in_order(self) -> None:
        greetd_bst = (REPO_ROOT / "elements/desktop/greetd.bst").read_text(
            encoding="utf-8"
        )
        self.assertIn("command = \"/usr/libexec/mercury/greetd-session\"", greetd_bst)
        # Auth jump-rule ensures pam_oo7.so always runs after homed/unix auth
        self.assertIn("success=2", greetd_bst)
        self.assertIn("pam_systemd_home.so", greetd_bst)
        idx_homed_sess = greetd_bst.index("-session   optional   pam_systemd_home.so")
        idx_systemd_sess = greetd_bst.index("session    optional   pam_systemd.so")
        idx_oo7_sess = greetd_bst.index("session    optional   pam_oo7.so")
        self.assertLess(idx_homed_sess, idx_systemd_sess)
        self.assertLess(idx_systemd_sess, idx_oo7_sess)

    def test_polkit_policies_are_valid_xml_and_auth_admin(self) -> None:
        for name, expected_id in (
            ("io.mercury.install.policy", "io.mercury.install"),
            ("io.mercury.oobe.policy", "io.mercury.oobe.finish"),
        ):
            tree = ET.parse(POLKIT_ACTIONS / name)
            action = tree.find(".//action")
            self.assertIsNotNone(action)
            assert action is not None
            self.assertEqual(action.attrib["id"], expected_id)
            for tag in ("allow_any", "allow_inactive", "allow_active"):
                el = action.find(f"./defaults/{tag}")
                self.assertIsNotNone(el)
                assert el is not None
                self.assertEqual(el.text, "auth_admin")

    def test_polkit_rules_are_scoped_and_fail_closed(self) -> None:
        oobe_rules = (POLKIT_RULES / "40-mercury-oobe.rules").read_text(encoding="utf-8")
        self.assertIn('subject.user !== "greeter"', oobe_rules)
        self.assertIn("/run/mercury/oobe-active", oobe_rules)
        for required_action in (
            "io.mercury.oobe.finish",
            "org.freedesktop.home1.create-home",
            "org.freedesktop.locale1.set-locale",
            "org.freedesktop.timedate1.set-timezone",
            "org.freedesktop.NetworkManager.settings.modify.system",
            "net.reactivated.fprint.device.enroll",
        ):
            self.assertIn(required_action, oobe_rules)

        live_rules = (POLKIT_RULES / "40-mercury-live.rules").read_text(encoding="utf-8")
        self.assertIn('subject.user !== "live"', live_rules)
        self.assertIn("/run/mercury/live-mode", live_rules)
        self.assertIn("io.mercury.install", live_rules)

    def test_greetd_niri_configs_avoid_portal_hang(self) -> None:
        greetd_dir = REPO_ROOT / "files/system/shared/usr/share/mercury/greetd"
        text = (greetd_dir / "oobe-niri.kdl").read_text(encoding="utf-8")
        self.assertIn("DBUS_SESSION_BUS_ADDRESS=disabled:", text)
        self.assertIn("ADW_DISABLE_PORTAL=1", text)
        self.assertIn("GTK_USE_PORTAL=0", text)
        self.assertIn("--gtk-single-instance=false", text)

    def test_ensure_homes_workaround_removed(self) -> None:
        self.assertFalse(
            (REPO_ROOT / "files/system/shared/usr/libexec/mercury/ensure-homes").exists()
        )
        self.assertFalse(
            (
                REPO_ROOT
                / "files/system/shared/usr/lib/systemd/system/mercury-ensure-homes.service"
            ).exists()
        )


if __name__ == "__main__":
    unittest.main()
