"""QEMU VM test and interactive serial/SMBIOS boot helpers."""

from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from tools.solstice_build.config import ImageConfig

OVMF_CODE_CANDIDATES = (
    "/usr/share/edk2/ovmf/OVMF_CODE.fd",
    "/usr/share/OVMF/OVMF_CODE_4M.fd",
    "/usr/share/OVMF/OVMF_CODE.fd",
    "/usr/share/qemu/ovmf-x86_64-code.bin",
)
OVMF_VARS_CANDIDATES = (
    "/usr/share/edk2/ovmf/OVMF_VARS.fd",
    "/usr/share/OVMF/OVMF_VARS_4M.fd",
    "/usr/share/OVMF/OVMF_VARS.fd",
    "/usr/share/qemu/ovmf-x86_64-vars.bin",
)


def _first_existing(paths: tuple[str, ...]) -> str:
    for p in paths:
        if os.access(p, os.R_OK):
            return p
    raise FileNotFoundError(f"No readable OVMF firmware found among: {', '.join(paths)}")


def vm_test(config: ImageConfig) -> int:
    env = config.env_dict()
    if not env.get("MERCURY_ROOTFS"):
        check = subprocess.run([*config.sudo_cmd, "podman", "image", "exists", config.image], check=False)
        if check.returncode != 0:
            print(f"Missing {config.image}. Run build first.", file=sys.stderr)
            return 1
    return subprocess.run(["bash", "scripts/vm/install-test.sh"], cwd=config.root, env=env, check=False).returncode


def vm_boot(
    config: ImageConfig,
    *,
    iso: Path | None = None,
    disk: Path | None = None,
    memory_mb: int = 4096,
    cpus: int = 4,
    autologin_root: bool = True,
    serial_stdio: bool = True,
) -> int:
    """Boot an ISO and/or disk image under UEFI+KVM with optional SMBIOS root autologin."""
    if iso is None and disk is None:
        print("Provide at least one of --iso or --disk", file=sys.stderr)
        return 2

    ovmf_code = _first_existing(OVMF_CODE_CANDIDATES)
    ovmf_vars_src = _first_existing(OVMF_VARS_CANDIDATES)
    with tempfile.TemporaryDirectory(prefix="solstice-vm-") as td:
        vars_copy = Path(td) / "OVMF_VARS.fd"
        shutil.copy2(ovmf_vars_src, vars_copy)
        cmd = [
            "qemu-system-x86_64",
            "-enable-kvm", "-cpu", "host", "-machine", "q35",
            "-m", str(memory_mb), "-smp", str(cpus),
            "-drive", f"if=pflash,format=raw,readonly=on,file={ovmf_code}",
            "-drive", f"if=pflash,format=raw,file={vars_copy}",
            "-netdev", "user,id=net0",
            "-device", "virtio-net-pci,netdev=net0",
        ]
        if disk is not None:
            fmt = "qcow2" if disk.suffix == ".qcow2" else "raw"
            cmd.extend(["-drive", f"file={disk},format={fmt},if=virtio"])
        if iso is not None:
            cmd.extend(["-cdrom", str(iso)])
        if autologin_root:
            cmd.extend([
                "-smbios", "type=11,value=io.systemd.credential:agetty.autologin=root",
                "-smbios", "type=11,value=io.systemd.credential:passwd.plaintext-password.root=mercury",
            ])
        if serial_stdio:
            cmd.extend(["-nographic"])
        return subprocess.run(cmd, check=False).returncode
