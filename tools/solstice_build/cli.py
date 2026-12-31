"""Unified CLI entry point for Project Solstice bootc/BuildStream images."""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

from tools.solstice_build import bst, doctor, keygen, vm
from tools.solstice_build.config import ImageConfig


def _run_lint(config: ImageConfig) -> int:
    env = config.env_dict()
    rootfs = env.get("MERCURY_ROOTFS", "")
    target = ["--rootfs", f"{rootfs}:O"] if rootfs else ["--pull=never", config.image]
    res = subprocess.run(
        [*config.sudo_cmd, "podman", "run", "--rm", "--privileged", *target, "bootc", "container", "lint"],
        cwd=config.root, check=False,
    )
    if res.returncode != 0:
        return res.returncode

    checks = r"""
set -uo pipefail
STATUS=0; SD=/usr/lib/systemd
fail() { echo "FAIL: $1" >&2; STATUS=1; }
[[ -e /usr/lib/composefs/setup-root-conf.toml ]] || fail "missing composefs setup-root-conf.toml"
for f in /usr/lib/ostree/prepare-root.conf /etc/ostree/prepare-root.conf; do [[ ! -e $f ]] || fail "$f selects ostree"; done
ukis=(/boot/EFI/Linux/*.efi)
[[ ${#ukis[@]} -eq 1 && -s ${ukis[0]} ]] || fail "expected one UKI under /boot/EFI/Linux"
for f in /usr/lib/modules/*/vmlinuz /usr/lib/modules/*/initramfs.img; do [[ ! -e $f ]] || fail "unsplit kernel file remains: $f"; done
[[ -x "$SD/system-generators/zram-generator" && -f "$SD/zram-generator.conf" ]] || fail "zram misconfigured"
[[ ! -e "$SD/system-generators/zswap-generator" && ! -e /usr/lib/zswap-generator && ! -e /usr/lib/sysctl.d/50-zswap.conf ]] || fail "GNOME OS zswap still shipped"
for u in systemd-oomd.service systemd-oomd.socket; do [[ -f "$SD/system/$u" ]] || fail "$u missing"; done
[[ -x "$SD/systemd-oomd" && -L "$SD/system/multi-user.target.wants/systemd-oomd.service" && -L "$SD/system/sockets.target.wants/systemd-oomd.socket" ]] || fail "systemd-oomd not enabled"
for d in system/system.slice.d user/app.slice.d user/background.slice.d; do
    grep -qx "ManagedOOMMemoryPressure=kill" "$SD/$d/10-mercury-oomd.conf" 2>/dev/null || fail "$d missing oomd policy"
done
grep -rqs "ManagedOOM" "$SD/user/session.slice.d" "$SD/user/slice.d" && fail "oomd reaches session.slice"
[[ "$STATUS" -eq 0 ]] && echo "PASS: composefs/zram/oomd configuration OK"
exit "$STATUS"
"""
    return subprocess.run(
        [*config.sudo_cmd, "podman", "run", "--rm", "-i", *target, "bash", "-s"],
        input=checks, text=True, cwd=config.root, check=False,
    ).returncode


def _run_sbom(config: ImageConfig) -> int:
    for d in (".cache/buildstream", ".cache/pip", ".config/buildstream-generate"):
        (Path.home() / d).mkdir(parents=True, exist_ok=True)
    sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=config.root, capture_output=True, text=True, check=False).stdout.strip() or "unknown"
    script = (
        f"bst --no-colors -o secure_boot_signing false show --deps none {config.target} >/dev/null\n"
        "for i in 1 2 3; do\n"
        "  pip install --quiet git+https://gitlab.com/BuildStream/buildstream-sbom.git@0706fec3bedf6f73bd9d2fed32c2aed585feef8d && break\n"
        '  [[ "$i" == 3 ]] && exit 1; sleep 5\n'
        "done\n"
        f"rm -f /src/{config.name}.spdx.json.tmp\n"
        f"buildstream-sbom {config.target} --spdx-name {config.name} "
        f'--spdx-namespace "{config.sbom_namespace}/{sha}" '
        f'--spdx-creator "Tool: buildstream-sbom" --spdx-creator "Organization: {config.sbom_organization}" '
        f"--deps all --option secure_boot_signing false --output /src/{config.name}.spdx.json.tmp\n"
        f"mv -f /src/{config.name}.spdx.json.tmp /src/{config.name}.spdx.json\n"
    )
    res = subprocess.run(
        [
            "podman", "run", "--rm", "--privileged", "--device", "/dev/fuse", "--network=host",
            "-v", f"{config.root}:/src:rw",
            "-v", f"{Path.home() / '.cache/buildstream'}:/root/.cache/buildstream:rw",
            "-v", f"{Path.home() / '.config/buildstream-generate'}:/root/.config/buildstream-generate:rw",
            "-v", f"{Path.home() / '.cache/pip'}:/root/.cache/pip:rw",
            "-w", "/src",
            config.bst2_image, "bash", "-euo", "pipefail", "-c", script,
        ],
        cwd=config.root, check=False,
    )
    return res.returncode


def _check_base_cache_key_invariance(config: ImageConfig) -> int:
    """Verify the base image cache key is identical with and without Secure Boot signing."""
    if not config.base_target:
        return 0
    keys: dict[str, str] = {}
    for signing in ("false", "true"):
        res = bst.run_bst(
            ["--no-colors", "show", "--deps", "none", "--format", "%{full-key}", config.base_target],
            config,
            capture=True,
            env={"BST_FLAGS": "", "BST_FLAGS_OVERRIDE": "", "BUILD_SECURE_BOOT_SIGNING": signing},
        )
        if res.returncode != 0:
            return res.returncode
        lines = [line.strip() for line in (res.stdout or "").splitlines() if line.strip()]
        keys[signing] = lines[-1] if lines else ""
        if not re.fullmatch(r"[0-9a-f]{64}", keys[signing]):
            print(f"ERROR: unexpected {config.base_target} cache key: {keys[signing]!r}", file=sys.stderr)
            return 1
    if not keys["false"] or keys["false"] != keys["true"]:
        print(
            f"ERROR: {config.base_target} cache key depends on secure_boot_signing "
            f"(false={keys['false']!r}, true={keys['true']!r})",
            file=sys.stderr,
        )
        return 1
    print(f"OK: {config.base_target} cache key invariant across secure_boot_signing ({keys['false'][:12]})")
    return 0


def main(argv: list[str] | None = None) -> int:
    raw = list(sys.argv[1:] if argv is None else argv)
    config = ImageConfig.load()
    if raw and raw[0] == "bst":
        return bst.run_bst(raw[1:], config).returncode
    if raw and raw[0] == "update-sources":
        return subprocess.run([sys.executable, "scripts/update_sources.py", *raw[1:]], cwd=config.root, check=False).returncode

    parser = argparse.ArgumentParser(prog="solstice-build", description="Unified Project Solstice image build & maintenance CLI.")
    sub = parser.add_subparsers(dest="command", required=True)

    doc = sub.add_parser("doctor", help="Run fast static repo hygiene checks and unit tests")
    doc.add_argument("--no-tests", action="store_true")

    sub.add_parser("validate", help="Run doctor and validate full BuildStream graph")

    p_bst = sub.add_parser("bst", help="Run bst inside pinned bst2 container")
    p_bst.add_argument("args", nargs=argparse.REMAINDER)

    p_cp = sub.add_parser("cache-proxy", help="Start or stop GHCR BuildStream cache proxy")
    p_cp.add_argument("action", nargs="?", default="start", choices=("start", "stop"))

    sub.add_parser("test-cache-proxy", help="Run cache proxy integration tests")
    sub.add_parser("build", help="Build target image and export to Podman")
    sub.add_parser("export", help="Pack image with Chunkah and load into Podman")

    p_pack = sub.add_parser("pack-checked-out", help="Pack an already checked-out bundle")
    p_pack.add_argument("scratch")

    p_vuki = sub.add_parser("verify-uki", help="Verify UKI composefs digest and PCR signatures")
    p_vuki.add_argument("rootfs")

    p_iso = sub.add_parser("iso", help="Build offline UEFI live installer ISO")
    p_iso.add_argument("--output", default=None)
    p_iso.add_argument("--image", default=None)

    sub.add_parser("vm-test", help="Run QEMU unencrypted + LUKS2 install and boot checks")

    p_vmb = sub.add_parser("vm-boot", help="Boot an ISO or disk image in QEMU with serial + SMBIOS root autologin")
    p_vmb.add_argument("--iso", type=Path, default=None)
    p_vmb.add_argument("--disk", type=Path, default=None)
    p_vmb.add_argument("--memory", type=int, default=4096)
    p_vmb.add_argument("--cpus", type=int, default=4)
    p_vmb.add_argument("--no-autologin", action="store_true")

    p_upd = sub.add_parser("update-sources", help="Update CI-managed source pins")
    p_upd.add_argument("args", nargs=argparse.REMAINDER)

    sub.add_parser("lint", help="Run bootc container lint and composefs/zram/oomd checks")

    p_abi = sub.add_parser(
        "abi-smoke",
        help="Verify host glibc/Mesa/Vulkan ABI compatibility against kuiper/nixpkgs-unstable",
    )
    p_abi.add_argument("rootfs")
    p_abi.add_argument("--skip-nixpkgs", action="store_true")
    p_abi.add_argument("--run-in-rootfs", action="store_true")

    sub.add_parser("sbom", help="Generate SPDX SBOM")

    p_ver = sub.add_parser("verify", help="Verify cosign signature of published image")
    p_ver.add_argument("image_ref", nargs="?", default="")

    sub.add_parser("clean", help="Remove generated build and test artifacts")

    p_sbk = sub.add_parser("secure-boot-keygen", help="Generate Secure Boot key pair")
    p_sbk.add_argument("kind", nargs="?", default="release")

    p_pcr = sub.add_parser("pcr-keygen", help="Generate TPM2 PCR 11 signing key pair")
    p_pcr.add_argument("kind", nargs="?", default="release")

    p_eval = sub.add_parser("eval", help="Print a config value (bst2_image, chunkah_image, target, ...)")
    p_eval.add_argument("field")

    ns = parser.parse_args(raw)

    if ns.command == "doctor":
        return doctor.run_doctor(config.root, run_tests=not ns.no_tests)
    if ns.command == "validate":
        rc = doctor.run_doctor(config.root, run_tests=True)
        if rc != 0:
            return rc
        rc = bst.run_bst(["show", "--deps", "all", config.target], config).returncode
        if rc != 0:
            return rc
        return _check_base_cache_key_invariance(config)
    if ns.command == "cache-proxy":
        return bst.cache_proxy(ns.action, config)
    if ns.command == "test-cache-proxy":
        return bst.test_cache_proxy(config)
    if ns.command == "build":
        rc = bst.run_bst(["build", config.target], config).returncode
        if rc != 0:
            return rc
        return subprocess.run(["bash", "scripts/export.sh"], cwd=config.root, env=config.env_dict(), check=False).returncode
    if ns.command == "export":
        return subprocess.run(["bash", "scripts/export.sh"], cwd=config.root, env=config.env_dict(), check=False).returncode
    if ns.command == "pack-checked-out":
        return subprocess.run(["bash", "scripts/export.sh", "--checked-out", ns.scratch], cwd=config.root, env=config.env_dict(), check=False).returncode
    if ns.command == "verify-uki":
        return subprocess.run(["bash", "scripts/export.sh", "--verify-uki", ns.rootfs], cwd=config.root, env=config.env_dict(), check=False).returncode
    if ns.command == "iso":
        out = ns.output or f"{config.name}-live.iso"
        img = ns.image or f"localhost/{config.image}"
        exists = subprocess.run(["podman", "image", "exists", img], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False).returncode == 0
        if exists or not img.startswith("localhost/"):
            cmd = [sys.executable, "scripts/build_iso.py", "--no-sudo", "--image", img, "--output", out]
        else:
            cmd = [*config.sudo_cmd, sys.executable, "scripts/build_iso.py", "--image", img, "--output", out]
        return subprocess.run(cmd, cwd=config.root, check=False).returncode
    if ns.command == "vm-test":
        return vm.vm_test(config)
    if ns.command == "vm-boot":
        return vm.vm_boot(config, iso=ns.iso, disk=ns.disk, memory_mb=ns.memory, cpus=ns.cpus, autologin_root=not ns.no_autologin)
    if ns.command == "lint":
        return _run_lint(config)
    if ns.command == "abi-smoke":
        cmd = [sys.executable, "scripts/abi_smoke_test.py", ns.rootfs]
        if ns.skip_nixpkgs:
            cmd.append("--skip-nixpkgs")
        if ns.run_in_rootfs:
            cmd.append("--run-in-rootfs")
            if config.sudo_cmd:
                cmd.append("--sudo")
        return subprocess.run(cmd, cwd=config.root, env=config.env_dict(), check=False).returncode
    if ns.command == "sbom":
        return _run_sbom(config)
    if ns.command == "verify":
        ref = ns.image_ref or config.published_ref
        return subprocess.run(
            [
                "cosign", "verify",
                "--certificate-identity-regexp", config.cosign_identity_regexp,
                "--certificate-oidc-issuer", "https://token.actions.githubusercontent.com",
                ref,
            ],
            check=False,
        ).returncode
    if ns.command == "clean":
        for name in ("bootable.raw", ".ovmf-vars.fd", f"{config.name}-live.iso", "install-test.raw", "install-test-luks.raw", "install-test-serial.log", "install-test-vars.fd"):
            (config.root / name).unlink(missing_ok=True)
        for pattern in (".build-out", ".build-out.*", ".build-ownership"):
            for p in config.root.glob(pattern):
                if p.is_dir():
                    subprocess.run([*config.sudo_cmd, "rm", "-rf", str(p)], check=False)
                else:
                    p.unlink(missing_ok=True)
        return 0
    if ns.command == "secure-boot-keygen":
        return keygen.secure_boot_keygen(ns.kind, config)
    if ns.command == "pcr-keygen":
        return keygen.pcr_keygen(ns.kind, config)
    if ns.command == "eval":
        val = getattr(config, ns.field, None)
        if val is None:
            print(f"unknown config field: {ns.field}", file=sys.stderr)
            return 2
        print(val)
        return 0
    return 2
