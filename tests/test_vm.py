"""Exercise guest checks and firmware helpers without a VM."""

import io
import json
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch

from scripts.vm import verify

ROOT = Path(__file__).resolve().parents[1]


class GuestVerifyTests(unittest.TestCase):
    def test_modes_share_checks_except_installed_kernel_arguments(self):
        ephemeral_names = [name for name, _ in verify.build_checks(ephemeral=True)]
        installed_names = [name for name, _ in verify.build_checks(ephemeral=False)]
        install_only = ("boot-kargs", "composefs-cmdline", "oobe-active", "fs-verity-clean")
        for name in install_only:
            self.assertNotIn(name, ephemeral_names)
            self.assertIn(name, installed_names)
        self.assertEqual(ephemeral_names, [n for n in installed_names if n not in install_only])

    def test_failure_survives_later_success_and_reports_reason(self):
        fake_checks = [
            ("greetd", lambda: (_ for _ in ()).throw(AssertionError("greetd inactive"))),
            ("homed-lifecycle", lambda: None),
        ]
        buf = io.StringIO()
        with patch.object(verify, "build_checks", return_value=fake_checks), patch("sys.stdout", buf):
            passed, failed = verify.verify_guest(ephemeral=True)
        self.assertEqual((passed, failed), (1, 1))
        self.assertIn("FAIL greetd: greetd inactive", buf.getvalue())
        self.assertIn("PASS homed-lifecycle", buf.getvalue())

    def test_luks_tpm2_token_validation(self):
        good = json.dumps({
            "tokens": {
                "0": {
                    "type": "systemd-tpm2",
                    "tpm2-pcrs": [7],
                    "tpm2_pubkey": "LS0t",
                    "tpm2_pubkey_pcrs": [11],
                }
            }
        })
        proc = subprocess.CompletedProcess(["cryptsetup"], 0, stdout=good, stderr="")
        with patch.object(verify, "_run", return_value=proc):
            verify._check_luks_tpm2_token("/dev/vda2")

        bad = json.dumps({"tokens": {"0": {"type": "systemd-tpm2", "tpm2-pcrs": [7]}}})
        proc_bad = subprocess.CompletedProcess(["cryptsetup"], 0, stdout=bad, stderr="")
        with patch.object(verify, "_run", return_value=proc_bad):
            with self.assertRaises(AssertionError):
                verify._check_luks_tpm2_token("/dev/vda2")


class FirmwareToolingTests(unittest.TestCase):
    def check_tooling(self, command):
        return subprocess.run(["bash", "-euc", """
            export OVMF_CODE=/dev/null OVMF_VARS=/dev/null
            openssl() { :; }
            virt-fw-vars() {
                [[ $1 == -i && $2 == /dev/null && $3 == -o &&
                   $5 == --enroll-microsoft && $6 == --sb && $7 == --add-mok ]]
                """ + command + """
            }
            source scripts/secure_boot_test.sh --check-tooling
        """], cwd=ROOT, capture_output=True, text=True)

    def test_probe_requires_a_written_variable_store(self):
        result = self.check_tooling('echo fixture > "$4"')
        self.assertEqual(result.returncode, 0, result.stderr)
        for command in ("return 0", "return 1"):
            with self.subTest(command=command):
                self.assertNotEqual(self.check_tooling(command).returncode, 0)
