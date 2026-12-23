#!/usr/bin/env python3
"""Runtime verification run inside Mercury install-test VMs."""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time

REQUIRED_KARGS = (
    "quiet",
    "splash",
    "loglevel=3",
    "rd.udev.log_level=3",
    "systemd.firstboot=no",
    "rd.luks.options=discard",
)
CORE_APPS = ("nautilus", "gnome-disks", "baobab", "gnome-text-editor")
TRITON_TOOLS = ("pactl", "rfkill", "curl", "gsettings", "gapplication", "passwd", "ddcutil", "xdg-open", "pkill")
SCRIPT_TOOLS = ("python3", "zstd", "systemd-ac-power")


def _run(argv: list[str], *, env: dict[str, str] | None = None, check: bool = True) -> subprocess.CompletedProcess[str]:
    proc = subprocess.run(argv, capture_output=True, text=True, env=env)
    if check and proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip()
        raise AssertionError(f"{' '.join(argv)} exited {proc.returncode}" + (f": {detail}" if detail else ""))
    return proc


def _require_commands(*names: str) -> None:
    missing = [n for n in names if shutil.which(n) is None]
    assert not missing, f"missing commands: {', '.join(missing)}"


def _find_luks_dev() -> str:
    out = _run(["lsblk", "-nrpo", "PATH,FSTYPE"]).stdout
    for line in out.splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[1] == "crypto_LUKS":
            return parts[0]
    raise AssertionError("no crypto_LUKS device found")


def _check_secure_boot_active() -> None:
    efivars = sorted(Path("/sys/firmware/efi/efivars").glob("SecureBoot-*"))
    assert efivars, "no SecureBoot-* efivar found"
    data = efivars[0].read_bytes()
    assert data and data[-1] == 1, f"SecureBoot efivar is not 1: {data.hex()}"


def _check_tpm2_enroll(luks_dev: str) -> None:
    env = {**os.environ, "PASSWORD": "mercury-test-passphrase"}
    _run(
        [
            "systemd-cryptenroll",
            "--tpm2-device=auto",
            "--tpm2-public-key=/usr/lib/systemd/tpm2-pcr-public-key.pem",
            "--tpm2-public-key-pcrs=11",
            "--tpm2-pcrs=7",
            "--tpm2-pcrlock=",
            luks_dev,
        ],
        env=env,
    )
    Path("/etc/mercury-enroll-tpm2-test").unlink(missing_ok=True)
    Path("/etc/mercury-expect-tpm2-unlock").write_text("", encoding="utf-8")


def _check_luks_tpm2_token(luks_dev: str) -> None:
    raw = _run(["cryptsetup", "luksDump", "--dump-json-metadata", luks_dev]).stdout
    data = json.loads(raw)
    tokens = [t for t in data.get("tokens", {}).values() if t.get("type") == "systemd-tpm2"]
    assert len(tokens) == 1, f"expected 1 systemd-tpm2 token, got {tokens!r}"
    tok = tokens[0]
    assert tok.get("tpm2_pubkey"), f"missing tpm2_pubkey: {tok!r}"
    assert 7 in tok.get("tpm2-pcrs", []), f"PCR 7 missing: {tok!r}"
    assert 11 in tok.get("tpm2_pubkey_pcrs", []), f"PCR 11 missing: {tok!r}"


def _check_userspace_unseal_blocked(luks_dev: str) -> None:
    proc = _run(["cryptsetup", "open", "--test-passphrase", "--token-only", luks_dev], check=False)
    assert proc.returncode != 0, "expected userspace token-only TPM2 unseal to be rejected after leave-initrd"


def _check_homed_lifecycle() -> None:
    env = {**os.environ, "NEWPASSWORD": "mercury-smoke-pass"}
    _run(["homectl", "create", "--storage=directory", "--shell=/usr/bin/bash", "mercurytest"], env=env)
    try:
        _run(["id", "mercurytest"])
        assert Path("/var/lib/systemd/home/mercurytest.identity").is_file()
    finally:
        _run(["homectl", "remove", "mercurytest"])


def build_checks() -> list[tuple[str, object]]:
    def _cmdline() -> str:
        return Path("/proc/cmdline").read_text(encoding="utf-8")

    checks: list[tuple[str, object]] = [
        ("graphical.target", lambda: _run(["systemctl", "is-active", "graphical.target"])),
        ("greetd", lambda: _run(["systemctl", "is-active", "greetd.service"])),
        ("plymouth", lambda: _require_commands("plymouth", "plymouthd")),
        (
            "plymouth-theme",
            lambda: _assert_files(
                "/usr/share/plymouth/themes/spinner/spinner.plymouth",
                "/usr/share/plymouth/themes/spinner/watermark.png",
            ),
        ),
        ("core-apps", lambda: _require_commands(*CORE_APPS)),
        ("boot-kargs", lambda: _assert_kargs(_cmdline(), REQUIRED_KARGS)),
        ("composefs-cmdline", lambda: _assert_regex(r"(^| )composefs(\.digest)?=", _cmdline())),
        ("oobe-active", lambda: _assert_files("/run/mercury/oobe-active")),
        ("fs-verity-clean", lambda: _assert_no_regex(r"fs-verity.*FILE CORRUPTED", _run(["dmesg"]).stdout)),
    ]
    if Path("/usr/lib/bootc/kargs.d/20-lockdown.toml").is_file():
        checks.extend([
            ("lockdown-cmdline", lambda: _assert_kargs(_cmdline(), ("lockdown=integrity",))),
            ("lockdown-active", lambda: _assert_contains("[integrity]", Path("/sys/kernel/security/lockdown").read_text(encoding="utf-8"))),
        ])
    if Path("/etc/mercury-expect-secure-boot").is_file():
        checks.append(("secure-boot-active", _check_secure_boot_active))
    if Path("/etc/mercury-expect-luks").is_file():
        checks.append(("luks-root-active", lambda: _assert_block("/dev/mapper/root")))
    enroll = Path("/etc/mercury-enroll-tpm2-test").is_file()
    expect_tpm = Path("/etc/mercury-expect-tpm2-unlock").is_file()
    if enroll or expect_tpm:
        checks.append(("tpm2-pcr-signature", lambda: _assert_nonempty("/run/systemd/tpm2-pcr-signature.json")))
        if enroll:
            checks.extend([
                ("tpm2-device", lambda: _assert_char("/dev/tpmrm0")),
                ("tpm2-pcr-pubkey", lambda: _assert_nonempty("/usr/lib/systemd/tpm2-pcr-public-key.pem")),
                ("tpm2-pcr11-enroll", lambda: _check_tpm2_enroll(_find_luks_dev())),
            ])
        else:
            checks.extend([
                ("luks-tpm2-token", lambda: _check_luks_tpm2_token(_find_luks_dev())),
                ("tpm2-userspace-unseal-blocked", lambda: _check_userspace_unseal_blocked(_find_luks_dev())),
            ])

    checks.extend([
        ("bootc", lambda: _run(["bootc", "status"])),
        ("zram", lambda: _assert_regex(r"/dev/zram0\s", Path("/proc/swaps").read_text())),
        ("bootc-service-conditions", lambda: _run(["systemd-analyze", "condition", "--unit=bootc-fetch-apply-updates.service"])),
        ("bootc-updates", lambda: _run(["systemctl", "is-active", "bootc-fetch-apply-updates.timer"])),
        ("flatpak-preinstall-timer", lambda: _run(["systemctl", "is-active", "mercury-flatpak-preinstall.timer"])),
        ("power-profiles", lambda: _require_commands("powerprofilesctl")),
        ("mercury-cli", lambda: _run(["mercury", "--help"])),
        ("systemd-oomd", lambda: _run(["systemctl", "is-active", "systemd-oomd.service"])),
        ("systemd-homed", lambda: _run(["systemctl", "is-active", "systemd-homed.service"])),
        ("triton-greeter", lambda: _run(["pgrep", "-u", "greeter", "-x", "triton"])),
        ("triton-session", lambda: _run(["systemctl", "--global", "is-enabled", "triton.service"])),
        ("niri-defaults", lambda: _run(["niri", "validate", "--config", "/etc/skel/.config/niri/config.kdl"])),
        ("niri-greeter-config", lambda: _run(["niri", "validate", "--config", "/etc/greetd/triton-niri.kdl"])),
        ("niri-oobe-config", lambda: _run(["niri", "validate", "--config", "/usr/share/mercury/greetd/triton-oobe-niri.kdl"])),
        (
            "oobe-helpers",
            lambda: _assert_exec(
                "/usr/libexec/mercury/oobe-state",
                "/usr/libexec/mercury/mercury-oobe-finish",
                "/usr/bin/mercury-install",
            ),
        ),
        ("pam-homed-greetd", lambda: _assert_contains("pam_systemd_home.so", Path("/etc/pam.d/greetd").read_text(encoding="utf-8"))),
        ("pam-oo7-greetd", lambda: _assert_contains("pam_oo7.so", Path("/etc/pam.d/greetd").read_text(encoding="utf-8"))),
        ("pam-homed-lock", lambda: _assert_contains("pam_systemd_home.so", Path("/etc/pam.d/triton-lock").read_text(encoding="utf-8"))),
        ("homed-config", lambda: _assert_contains("DefaultStorage=subvolume", Path("/usr/lib/systemd/homed.conf.d/10-mercury.conf").read_text(encoding="utf-8"))),
        ("triton-tools", lambda: _require_commands(*TRITON_TOOLS)),
        (
            "triton-theming",
            lambda: _assert_files(
                "/usr/share/themes/adw-gtk3/gtk-3.0/gtk.css",
                "/usr/share/themes/adw-gtk3-dark/gtk-3.0/gtk.css",
            ),
        ),
        ("script-tools", lambda: _require_commands(*SCRIPT_TOOLS)),
        ("mercury-install-json", _check_mercury_install_json),
        ("homed-lifecycle", _check_homed_lifecycle),
    ])
    return checks


def _check_mercury_install_json() -> None:
    data = json.loads(_run(["mercury-install", "list-disks", "--json"]).stdout)
    assert isinstance(data.get("disks"), list), f"unexpected disks payload: {data!r}"


def _assert_files(*paths: str) -> None:
    missing = [p for p in paths if not Path(p).is_file()]
    assert not missing, f"missing files: {', '.join(missing)}"


def _assert_nonempty(path: str) -> None:
    p = Path(path)
    assert p.is_file() and p.stat().st_size > 0, f"missing or empty: {path}"


def _assert_exec(*paths: str) -> None:
    bad = [p for p in paths if not os.access(p, os.X_OK)]
    assert not bad, f"not executable: {', '.join(bad)}"


def _assert_exists(path: str) -> None:
    assert Path(path).exists(), f"missing: {path}"


def _assert_block(path: str) -> None:
    assert Path(path).is_block_device(), f"not a block device: {path}"


def _assert_char(path: str) -> None:
    assert Path(path).is_char_device(), f"not a char device: {path}"


def _assert_kargs(cmdline: str, kargs: tuple[str, ...]) -> None:
    tokens = set(cmdline.split())
    missing = [k for k in kargs if k not in tokens]
    assert not missing, f"missing kargs {missing} in {cmdline!r}"


def _assert_contains(needle: str, haystack: str) -> None:
    assert needle in haystack, f"{needle!r} not found"


def _assert_regex(pattern: str, text: str) -> None:
    assert re.search(pattern, text), f"pattern {pattern!r} not found"


def _assert_no_regex(pattern: str, text: str) -> None:
    assert not re.search(pattern, text), f"unexpected match for {pattern!r}"


def verify_guest() -> tuple[int, int]:
    passed = failed = 0
    for name, fn in build_checks():
        try:
            fn()
        except Exception as exc:
            print(f"  FAIL {name}: {exc}", flush=True)
            failed += 1
            if name == "triton-greeter":
                proc = _run(["journalctl", "-b", "-t", "triton-greeter", "-t", "mercury-oobe", "--no-pager"], check=False)
                if proc.stdout:
                    print(proc.stdout, flush=True)
        else:
            print(f"  PASS {name}", flush=True)
            passed += 1
    print(f"{passed} passed, {failed} failed", flush=True)
    return passed, failed


def main() -> int:
    print("=== MERCURY_INSTALL_VERIFY_START ===", flush=True)
    for _ in range(15):
        if _run(["pgrep", "-u", "greeter", "-x", "triton"], check=False).returncode == 0:
            break
        time.sleep(1)
    _, failed = verify_guest()
    if failed == 0:
        print("MERCURY_INSTALL_VERIFY_PASS", flush=True)
        return 0
    print("MERCURY_INSTALL_VERIFY_FAIL", flush=True)
    return 1


if __name__ == "__main__":
    sys.exit(main())
