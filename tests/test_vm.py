"""Exercise guest checks without a VM or host service access."""

from pathlib import Path
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]


class GuestTests(unittest.TestCase):
    def verify(self, runner, reject="", mode=""):
        # Validate each command as Bash, without executing it.
        return subprocess.run(["bash", "-euc", """
            source scripts/vm/verify.sh
            mock_guest() { bash -n -c "$1" && [[ $1 != "$reject" ]]; }
            local_command() { mock_guest "$@"; }
            reject=$2
            verify_guest "$1" "$3"
        """, "verify", runner, reject, mode], cwd=ROOT, capture_output=True, text=True)

    def test_modes_share_checks_except_installed_kernel_arguments(self):
        boot = self.verify("mock_guest")
        install = self.verify("local_command")
        for result in (boot, install):
            self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
            self.assertIn("PASS homed-lifecycle", result.stdout)
        install_only = ("  PASS boot-kargs\n", "  PASS composefs-cmdline\n",
                        "  PASS oobe-active\n", "  PASS fs-verity-clean\n")
        for marker in install_only:
            self.assertNotIn(marker.strip(), boot.stdout)
            self.assertIn(marker.strip(), install.stdout)
        filtered = install.stdout
        for marker in install_only:
            filtered = filtered.replace(marker, "")
        self.assertEqual(boot.stdout.splitlines()[:-1], filtered.splitlines()[:-1])

    def test_serial_pr_vm_runs_all_ephemeral_checks(self):
        result = self.verify("local_command", mode="--ephemeral")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, self.verify("mock_guest").stdout)
        failed = self.verify("local_command", "systemctl is-active greetd.service", "--ephemeral")
        self.assertNotEqual(failed.returncode, 0)

    def test_failure_survives_later_success(self):
        result = self.verify("mock_guest", "systemctl is-active greetd.service")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("FAIL greetd", result.stdout)
        self.assertIn("PASS homed-lifecycle", result.stdout)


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
