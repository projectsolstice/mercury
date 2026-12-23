"""Fast static repo hygiene checks and unit test runner (`doctor`)."""

from __future__ import annotations

import os
from pathlib import Path
import re
import subprocess
import sys

from tools.solstice_build.config import DEFAULT_ROOT, ImageConfig


def check_systemd_units(root: Path = DEFAULT_ROOT) -> list[str]:
    """Catch invalid systemd unit directives statically before image build."""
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
            if line in ("Restart=always", "Restart=on-success")
        ]
        if is_oneshot and bad_restart:
            rel = unit.relative_to(root)
            errors.append(f"{rel}: Type=oneshot cannot set {bad_restart[0]}")
    return errors


def check_overlay_symlinks(root: Path = DEFAULT_ROOT) -> list[str]:
    """Ensure relative symlinks to image-owned systemd units resolve."""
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
        if Path(target).name.startswith("mercury-") and not resolved.exists():
            errors.append(f"{path.relative_to(root)}: broken symlink -> {target}")
    return errors


def check_os_release_and_sudoers(root: Path = DEFAULT_ROOT) -> list[str]:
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


def check_image_toml(root: Path = DEFAULT_ROOT) -> list[str]:
    """Ensure image.toml parses cleanly and pins container images by sha256 digest."""
    errors: list[str] = []
    if not (root / "image.toml").is_file():
        return ["image.toml: missing declarative image configuration"]
    try:
        cfg = ImageConfig.load(root)
    except Exception as exc:
        return [f"image.toml: failed to parse ({exc})"]
    for label, ref in (("containers.bst2", cfg.bst2_image), ("containers.chunkah", cfg.chunkah_image)):
        if "@sha256:" not in ref:
            errors.append(f"image.toml: {label} must be pinned by @sha256 digest")
    return errors


def check_files_hygiene(root: Path = DEFAULT_ROOT) -> list[str]:
    """Ensure local Python bytecode does not pollute files/ staged by BuildStream."""
    errors: list[str] = []
    files_dir = root / "files"
    if files_dir.is_dir():
        for bad in sorted(files_dir.rglob("__pycache__")):
            errors.append(f"{bad.relative_to(root)}: stray __pycache__ under files/ (run python3 -B)")
    return errors


def run_doctor(root: Path = DEFAULT_ROOT, *, run_tests: bool = True) -> int:
    errors: list[str] = []
    errors.extend(check_image_toml(root))
    errors.extend(check_systemd_units(root))
    errors.extend(check_overlay_symlinks(root))
    errors.extend(check_os_release_and_sudoers(root))
    errors.extend(check_files_hygiene(root))

    if errors:
        for err in errors:
            print(f"ERROR: {err}", file=sys.stderr)
        return 1

    print("OK: static image.toml, systemd, overlay symlink, os-release, and sudoers checks passed")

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
