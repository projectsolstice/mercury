#!/usr/bin/env python3
"""Unified Mercury repo maintenance CLI (`mercury-dev`).

Provides a single fast entry point for static repo hygiene checks (`doctor`)
and dispatching Mercury's repo-side maintenance tasks (updates, ISO builds,
image export, VM install tests, and source generators).
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


def check_systemd_units(root: Path = ROOT) -> list[str]:
    """Catch common systemd unit bugs statically before image build."""
    errors: list[str] = []
    systemd_root = root / "files/system/usr/lib/systemd"
    if not systemd_root.is_dir():
        return errors

    for unit in sorted(systemd_root.rglob("*.service")):
        if unit.is_symlink():
            continue
        text = unit.read_text(encoding="utf-8")
        lines = [line.strip() for line in text.splitlines() if line.strip() and not line.strip().startswith("#")]
        is_oneshot = any(line == "Type=oneshot" for line in lines)
        bad_restart = [
            line for line in lines
            if line.startswith("Restart=") and line != "Restart=no"
        ]
        if is_oneshot and bad_restart:
            rel = unit.relative_to(root)
            errors.append(f"{rel}: Type=oneshot cannot set {bad_restart[0]}")
    return errors


def check_overlay_symlinks(root: Path = ROOT) -> list[str]:
    """Ensure relative symlinks under files/system/usr/lib/systemd resolve."""
    errors: list[str] = []
    systemd_root = root / "files/system/usr/lib/systemd"
    if not systemd_root.is_dir():
        return errors

    for path in sorted(systemd_root.rglob("*")):
        if not path.is_symlink():
            continue
        target = os.readlink(path)
        if target == "/dev/null" or target.startswith("/"):
            continue
        resolved = (path.parent / target).resolve()
        # Upstream units (e.g. oo7-daemon.service, systemd-oomd.service) live in
        # the base image rather than files/system, so only flag broken links that
        # point to a mercury-* unit missing from the overlay.
        if Path(target).name.startswith("mercury-") and not resolved.exists():
            errors.append(f"{path.relative_to(root)}: broken symlink -> {target}")
    return errors


def check_os_release_and_sudoers(root: Path = ROOT) -> list[str]:
    """Catch stale ostree refs and duplicate sudoers entries."""
    errors: list[str] = []
    os_release = root / "include/os-release.yml"
    if os_release.is_file() and "ostree-image-signed:" in os_release.read_text(encoding="utf-8"):
        errors.append("include/os-release.yml: stale ostree-image-signed: IMAGE_REF")

    sudoers_dir = root / "files/system/etc/sudoers.d"
    if sudoers_dir.is_dir():
        for path in sorted(sudoers_dir.iterdir()):
            if not path.is_file():
                continue
            text = path.read_text(encoding="utf-8")
            if re.search(r"/usr/bin/bootc upgrade.*(/usr/sbin/bootc upgrade|/usr/bin/bootc upgrade)", text):
                errors.append(f"{path.relative_to(root)}: duplicate bootc upgrade rule (/usr/sbin is a symlink to /usr/bin)")
    return errors


def run_doctor(root: Path = ROOT, *, run_tests: bool = True) -> int:
    """Run all fast static repo checks (and optionally the Python test suite)."""
    errors: list[str] = []
    errors.extend(check_systemd_units(root))
    errors.extend(check_overlay_symlinks(root))
    errors.extend(check_os_release_and_sudoers(root))

    if errors:
        for err in errors:
            print(f"ERROR: {err}", file=sys.stderr)
        return 1

    print("OK: static systemd, overlay symlink, os-release, and sudoers checks passed")

    if run_tests:
        for script in sorted((root / "scripts").glob("*.sh")) + sorted((root / "scripts/vm").glob("*.sh")):
            res = subprocess.run(["bash", "-n", str(script)], cwd=root)
            if res.returncode != 0:
                return res.returncode
        res = subprocess.run(
            [sys.executable, "-B", "-m", "unittest", "discover", "-s", "tests", "-p", "test_*.py"],
            cwd=root,
        )
        return res.returncode
    return 0


DISPATCH: dict[str, list[str]] = {
    "update": [sys.executable, "scripts/update_sources.py"],
    "iso": [sys.executable, "scripts/build_iso.py"],
    "export": ["bash", "scripts/export.sh"],
    "vm-test": ["bash", "scripts/vm/install-test.sh"],
    "cargo-sources": [sys.executable, "scripts/generate_cargo_sources.py"],
    "ghostty-sources": [sys.executable, "scripts/generate_ghostty_sources.py"],
}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="mercury-dev",
        description="Unified Mercury repo maintenance CLI.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    doc = sub.add_parser("doctor", help="Run fast static repo hygiene checks and unit tests")
    doc.add_argument("--no-tests", action="store_true", help="Skip unittest discovery")

    for name in DISPATCH:
        p = sub.add_parser(name, help=f"Run {name} maintenance workflow")
        p.add_argument("args", nargs=argparse.REMAINDER)

    ns = parser.parse_args(argv)
    if ns.command == "doctor":
        return run_doctor(ROOT, run_tests=not ns.no_tests)

    cmd = [*DISPATCH[ns.command], *ns.args]
    return subprocess.run(cmd, cwd=ROOT).returncode


if __name__ == "__main__":
    sys.exit(main())
