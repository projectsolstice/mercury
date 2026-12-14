#!/usr/bin/env python3
"""Build an offline Mercury live ISO from a local Podman image."""

import argparse
import concurrent.futures
from contextlib import contextmanager
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile

try:
    from compression import zstd
except ImportError:
    zstd = None

try:
    from scripts.uki_pe import extract_section, find_ukis
except ImportError:
    from uki_pe import extract_section, find_ukis

DEFAULT_IMAGE = "localhost/mercury:latest"
DEFAULT_LABEL = "MERCURY_LIVE"
DEFAULT_COMPRESSION_LEVEL = 6
DEFAULT_TOOLS_IMAGE = "localhost/mercury-iso-tools:latest"
ALPINE_BASE_IMAGE = (
    "docker.io/library/alpine:3.21"
    "@sha256:bc21487101ae47172509130ee1092cc273a831968d64b617776d1f69c81e42ab"
)
TOOLS_CONTAINERFILE = (
    f"FROM {ALPINE_BASE_IMAGE}\n"
    "RUN apk add --no-cache squashfs-tools xorriso mtools dosfstools zstd python3\n"
)
MIB = 1024 * 1024
LIVE_SCRIPT = "usr/libexec/mercury/live-mount"
LIVE_SERVICE = "usr/lib/systemd/system/mercury-live-mount.service"
SYSTEM_UNITS = "etc/systemd/system"
MASKED_UNITS = (
    "bootc-root-setup.service",
    "ostree-prepare-root.service",
    "systemd-repart.service",
    "sysroot.mount",
)


def validate_label(label):
    if not re.fullmatch(r"[A-Z0-9_-]{1,32}", label):
        raise ValueError("ISO label must be 1–32 characters from A–Z, 0–9, '_' or '-'")
    return label


def live_mount_script(label):
    return f"""#!/bin/bash
set -eu
modprobe squashfs || true
modprobe overlay || true
label='{label}'
by_label="/dev/disk/by-label/$label"
deadline=$((SECONDS + 30))
command -v udevadm >/dev/null && udevadm settle --timeout=1 || true
dev=
while (( SECONDS < deadline )); do
    if [[ -b "$by_label" ]]; then dev="$by_label"; break; fi
    dev=$(blkid -L "$label" 2>/dev/null || true)
    [[ -b "$dev" ]] && break
    sleep 0.2
done
[[ -b "$dev" ]] || {{ echo "Mercury live ISO with label $label was not found" >&2; exit 1; }}
mkdir -p /run/initramfs/live /run/initramfs/ro /run/initramfs/rw /sysroot
mount -o ro "$dev" /run/initramfs/live
mount -t squashfs -o ro,loop /run/initramfs/live/LiveOS/rootfs.squashfs /run/initramfs/ro
mount -t tmpfs -o mode=0755,size=50% tmpfs /run/initramfs/rw
mkdir -p /run/initramfs/rw/upper /run/initramfs/rw/work
mount -t overlay overlay -o lowerdir=/run/initramfs/ro,upperdir=/run/initramfs/rw/upper,workdir=/run/initramfs/rw/work /sysroot
"""


def append_newc(archive, inode, name, mode, data):
    name = name.encode("ascii") + b"\0"
    fields = (inode, mode, 0, 0, 2 if stat.S_ISDIR(mode) else 1,
              0, len(data), 0, 0, 0, 0, len(name), 0)
    archive.extend(b"070701" + "".join(f"{f:08x}" for f in fields).encode("ascii") + name)
    archive.extend(b"\0" * (-len(archive) % 4) + data)
    archive.extend(b"\0" * (-len(archive) % 4))


def build_live_overlay_cpio(label=DEFAULT_LABEL):
    validate_label(label)
    service = b"""[Unit]
Description=Mount Mercury live ISO root filesystem
DefaultDependencies=no
ConditionPathExists=/etc/initrd-release
ConditionKernelCommandLine=mercury.live=1
After=systemd-udevd.service local-fs-pre.target
Before=initrd-root-fs.target
OnFailure=emergency.target
OnFailureJobMode=isolate

[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=/usr/libexec/mercury/live-mount
StandardOutput=journal
StandardError=journal+console
"""
    entries = {
        LIVE_SCRIPT: (stat.S_IFREG | 0o755, live_mount_script(label).encode("ascii")),
        LIVE_SERVICE: (stat.S_IFREG | 0o644, service),
        f"{SYSTEM_UNITS}/initrd-root-fs.target.wants/mercury-live-mount.service":
            (stat.S_IFLNK | 0o777, f"/{LIVE_SERVICE}".encode("ascii")),
        **{f"{SYSTEM_UNITS}/{u}": (stat.S_IFLNK | 0o777, b"/dev/null") for u in MASKED_UNITS},
    }
    for name in tuple(entries):
        for parent in Path(name).parents:
            if parent != Path("."):
                entries.setdefault(parent.as_posix(), (stat.S_IFDIR | 0o755, b""))

    archive = bytearray()
    for inode, (name, (mode, data)) in enumerate(sorted(entries.items()), 1):
        append_newc(archive, inode, name, mode, data)
    append_newc(archive, 0, "TRAILER!!!", 0, b"")
    if zstd_cli := shutil.which("zstd"):
        return subprocess.run([zstd_cli, "-q", "-3", "-T1", "-c"],
                              input=bytes(archive), stdout=subprocess.PIPE, check=True).stdout
    return zstd.compress(archive, level=3) if zstd is not None else bytes(archive)


def render_loader_configs():
    entry = ("linux   /EFI/mercury/vmlinuz\n"
             "initrd  /EFI/mercury/initramfs.img\n"
             "initrd  /EFI/mercury/live-overlay.img\n")
    return {
        "loader/loader.conf": "default mercury-live.conf\ntimeout 3\nconsole-mode auto\neditor no\n",
        "loader/entries/mercury-live.conf":
            f"title   Try or Install Mercury\n{entry}"
            "options rd.systemd.gpt_auto=0 mercury.live=1 quiet splash loglevel=3 rd.udev.log_level=3\n",
        "loader/entries/mercury-live-serial.conf":
            f"title   Try or Install Mercury (Serial Console)\n{entry}"
            "options rd.systemd.gpt_auto=0 mercury.live=1 console=ttyS0,115200n8 console=tty0 systemd.log_target=console\n",
    }


def kernel_files(root, scratch=None):
    ukis = find_ukis(root)
    if len(ukis) > 1:
        raise ValueError(f"Expected one UKI under {root / 'boot/EFI/Linux'}, found {len(ukis)}")
    if len(ukis) == 1:
        if scratch is None:
            raise ValueError("Extracting kernel files from a UKI requires a scratch directory")
        out_dir = scratch / "uki-kernel"
        out_dir.mkdir(parents=True, exist_ok=True)
        vmlinuz = out_dir / "vmlinuz"
        initrd = out_dir / "initramfs.img"
        vmlinuz.write_bytes(extract_section(ukis[0], ".linux"))
        initrd.write_bytes(extract_section(ukis[0], ".initrd"))
        return {"EFI/mercury/vmlinuz": vmlinuz, "EFI/mercury/initramfs.img": initrd}
    modules = root / "usr/lib/modules"
    kernels = sorted(p for p in modules.glob("*") if p.is_dir())
    if len(kernels) != 1:
        raise ValueError(f"Expected one kernel directory under {modules}, found {len(kernels)}")
    paths = [kernels[0] / name for name in ("vmlinuz", "initramfs.img")]
    for p in paths:
        if not p.is_file():
            raise ValueError(f"Missing kernel boot file: {p}")
    return {f"EFI/mercury/{p.name}": p for p in paths}


def select_efi_bootloaders(root):
    sdboot = root / "usr/lib/systemd/boot/efi/systemd-bootx64.efi"
    shim = root / "usr/lib/mercury/secure-boot"
    signed = {
        "EFI/BOOT/BOOTX64.EFI": shim / "shimx64.efi",
        "EFI/BOOT/mmx64.efi": shim / "mmx64.efi",
        "EFI/BOOT/grubx64.efi": sdboot.with_suffix(".efi.signed"),
    }
    if all(p.is_file() for p in signed.values()):
        return signed
    if any(p.exists() for p in signed.values()) or shim.exists():
        missing = [str(p) for p in signed.values() if not p.is_file()]
        raise ValueError(f"Incomplete signed EFI chain: {', '.join(missing)}")
    if not sdboot.is_file():
        raise ValueError(f"Unsigned loader is missing: {sdboot}")
    return {"EFI/BOOT/BOOTX64.EFI": sdboot}


def efi_image_size(payload_bytes):
    align = 4 * MIB
    return max(64 * MIB, ((payload_bytes + 32 * MIB + align - 1) // align) * align)


def missing_pack_tools():
    missing = [n for n in ("mksquashfs", "xorriso", "mmd", "mcopy") if not shutil.which(n)]
    if not (shutil.which("mkfs.vfat") or shutil.which("mkfs.fat")):
        missing.append("mkfs.vfat or mkfs.fat (dosfstools)")
    return missing


def preflight(*, require_sudo=False, require_podman=True, require_pack_tools=True):
    missing = []
    if require_podman and not shutil.which("podman"):
        missing.append("podman")
    if require_sudo and not shutil.which("sudo"):
        missing.append("sudo")
    if require_pack_tools:
        missing.extend(missing_pack_tools())
    if missing:
        raise ValueError("Missing host tools: " + ", ".join(missing) + ". Install the listed tools and retry.")
    return shutil.which("mkfs.vfat") or shutil.which("mkfs.fat")


def resolve_use_container(tools_mode):
    return True if tools_mode == "container" else False if tools_mode == "host" else bool(missing_pack_tools())


def ensure_source_image(image):
    if subprocess.run(["podman", "image", "exists", "--", image], check=False).returncode == 0:
        return
    if image.startswith("localhost/"):
        raise ValueError(f"Local image not found in podman: {image}. Run `just build` / `just export` or pass a pullable image.")
    subprocess.run(["podman", "pull", "--", image], check=True)


def ensure_tools_image(tools_image=DEFAULT_TOOLS_IMAGE):
    if subprocess.run(["podman", "image", "exists", "--", tools_image], check=False).returncode == 0:
        return
    if tools_image != DEFAULT_TOOLS_IMAGE:
        raise ValueError(f"Tools container image not found in podman: {tools_image}")
    with tempfile.TemporaryDirectory(prefix="mercury-iso-tools-ctx-") as ctx:
        subprocess.run(["podman", "build", "-t", tools_image, "-f", "-", ctx],
                       input=TOOLS_CONTAINERFILE.encode("ascii"), check=True)


def _chown_sudo(path):
    if os.geteuid() == 0 and "SUDO_UID" in os.environ and "SUDO_GID" in os.environ:
        os.chown(path, int(os.environ["SUDO_UID"]), int(os.environ["SUDO_GID"]))


@contextmanager
def scratch_directory(workdir, keep):
    if workdir is None:
        candidates = {Path(tempfile.gettempdir()), Path("/var/tmp")}
        workdir = max((p for p in candidates if os.access(p, os.W_OK | os.X_OK)),
                      key=lambda p: (shutil.disk_usage(p).free, p == Path("/var/tmp")))
    else:
        workdir = Path(workdir).resolve()
        workdir.mkdir(parents=True, exist_ok=True)
    if keep:
        scratch = Path(tempfile.mkdtemp(prefix="mercury-iso-", dir=workdir))
        print(f"Keeping scratch directory at {scratch}", file=sys.stderr)
        yield scratch
    else:
        with tempfile.TemporaryDirectory(prefix="mercury-iso-", dir=workdir) as scratch:
            yield Path(scratch)


@contextmanager
def mounted_image(image):
    mount = subprocess.run(["podman", "image", "mount", "--", image],
                           check=True, capture_output=True, text=True).stdout.strip()
    failed = False
    try:
        root = Path(mount)
        if not root.is_absolute():
            raise ValueError("Podman did not return an absolute image mount path")
        yield root
    except BaseException:
        failed = True
        raise
    finally:
        try:
            subprocess.run(["podman", "image", "umount", "--", image], check=True)
        except (OSError, subprocess.CalledProcessError) as error:
            if not failed:
                raise
            print(f"Failed to unmount {image}: {error}", file=sys.stderr)


def build_efi_image(path, boot_files, mkfs):
    with path.open("wb") as esp:
        esp.truncate(efi_image_size(sum(s.stat().st_size for s in boot_files.values())))
    subprocess.run([mkfs, "-F", "32", str(path)], check=True)
    for d in ("EFI", "EFI/BOOT", "EFI/mercury", "loader", "loader/entries"):
        subprocess.run(["mmd", "-i", str(path), f"::/{d}"], check=True)
    for dst, src in boot_files.items():
        subprocess.run(["mcopy", "-i", str(path), str(src), f"::/{dst}"], check=True)


def export_oci_dir(image, oci_dir):
    if skopeo := shutil.which("skopeo"):
        subprocess.run([skopeo, "copy", "--dest-compress-format", "zstd",
                        f"containers-storage:{image}", f"oci:{oci_dir}"], check=True)
    else:
        subprocess.run(["podman", "save", "--format", "oci-dir", "-o", str(oci_dir), "--", image], check=True)


def _pack_root(root, scratch, iso_root, *, label, compression_level, mkfs, after_efi=None):
    live_os = iso_root / "LiveOS"
    live_os.mkdir(parents=True, exist_ok=True)
    boot_files = kernel_files(root, scratch) | select_efi_bootloaders(root)
    overlay = scratch / "live-overlay.img"
    overlay.write_bytes(build_live_overlay_cpio(label))
    boot_files["EFI/mercury/live-overlay.img"] = overlay
    for dst, cfg in render_loader_configs().items():
        p = scratch / dst
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(cfg, encoding="ascii")
        boot_files[dst] = p
    build_efi_image(iso_root / "efiboot.img", boot_files, mkfs)
    squashfs_cmd = [
        "mksquashfs", str(root), str(live_os / "rootfs.squashfs"),
        "-comp", "zstd", "-Xcompression-level", str(compression_level),
        "-noappend", "-wildcards", "-e", "var/cache/*", "tmp/*",
        "run/*", "proc/*", "sys/*", "dev/*",
    ]
    if after_efi:
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(after_efi)
            try:
                subprocess.run(squashfs_cmd, check=True)
            finally:
                future.result()
    else:
        subprocess.run(squashfs_cmd, check=True)


def _write_iso(iso_root, output, label):
    tmp = output.with_name(f".{output.name}.tmp.{os.getpid()}")
    tmp.unlink(missing_ok=True)
    try:
        subprocess.run([
            "xorriso", "-as", "mkisofs", "-o", str(tmp), "-V", label,
            "-iso-level", "3", "-R", "-J", "-joliet-long", "-e", "efiboot.img",
            "-no-emul-boot", "-efi-boot-part", "--efi-boot-image", str(iso_root),
        ], check=True)
        _chown_sudo(tmp)
        tmp.replace(output)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    return output


def pack_iso_from_root(root, scratch, output, *, label=DEFAULT_LABEL, compression_level=DEFAULT_COMPRESSION_LEVEL, mkfs=None):
    validate_label(label)
    if not 1 <= compression_level <= 22:
        raise ValueError("SquashFS zstd compression level must be between 1 and 22")
    mkfs = mkfs or preflight(require_podman=False, require_pack_tools=True)
    root, scratch, output = Path(root), Path(scratch), Path(output).absolute()
    output.parent.mkdir(parents=True, exist_ok=True)
    iso_root = scratch / "iso"
    _pack_root(root, scratch, iso_root, label=label, compression_level=compression_level, mkfs=mkfs)
    return _write_iso(iso_root, output, label)


def build_iso(image=DEFAULT_IMAGE, output="mercury-live.iso", *, label=DEFAULT_LABEL,
              compression_level=DEFAULT_COMPRESSION_LEVEL, workdir=None, keep_workdir=False,
              tools="auto", tools_image=DEFAULT_TOOLS_IMAGE):
    validate_label(label)
    if not 1 <= compression_level <= 22:
        raise ValueError("SquashFS zstd compression level must be between 1 and 22")
    use_container = resolve_use_container(tools)
    mkfs = preflight(require_podman=True, require_pack_tools=not use_container)
    ensure_source_image(image)
    output = Path(output).absolute()
    output.parent.mkdir(parents=True, exist_ok=True)

    with scratch_directory(workdir, keep_workdir) as scratch:
        iso_root = scratch / "iso"
        (iso_root / "LiveOS").mkdir(parents=True, exist_ok=True)
        oci = iso_root / "mercury-oci"

        if use_container:
            ensure_tools_image(tools_image)
            export_oci_dir(image, oci)
            subprocess.run([
                "podman", "run", "--rm", "--security-opt", "label=disable",
                "--mount", f"type=image,src={image},dst=/mnt/root",
                "-v", f"{Path(__file__).resolve().parent}:/scripts:ro",
                "-v", f"{scratch}:/work", "-v", f"{output.parent}:/out",
                tools_image, "python3", "/scripts/build_iso.py", "--in-container",
                "--root", "/mnt/root", "--scratch", "/work", "--output", f"/out/{output.name}",
                "--label", label, "--compression-level", str(compression_level),
            ], check=True)
            _chown_sudo(output)
            return output

        with mounted_image(image) as root:
            _pack_root(root, scratch, iso_root, label=label, compression_level=compression_level,
                       mkfs=mkfs, after_efi=lambda: export_oci_dir(image, oci))
        return _write_iso(iso_root, output, label)


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", default=DEFAULT_IMAGE)
    parser.add_argument("--output", default="mercury-live.iso")
    parser.add_argument("--label", default=DEFAULT_LABEL)
    parser.add_argument("--compression-level", type=int, default=DEFAULT_COMPRESSION_LEVEL)
    parser.add_argument("--workdir")
    parser.add_argument("--keep-workdir", action="store_true")
    parser.add_argument("--no-sudo", action="store_true")
    parser.add_argument("--tools", choices=("auto", "host", "container"), default="auto")
    parser.add_argument("--tools-image", default=DEFAULT_TOOLS_IMAGE)
    parser.add_argument("--in-container", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--root", help=argparse.SUPPRESS)
    parser.add_argument("--scratch", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    try:
        validate_label(args.label)
        if args.in_container:
            if not args.root or not args.scratch:
                raise ValueError("--in-container requires --root and --scratch")
            out = pack_iso_from_root(args.root, args.scratch, args.output,
                                     label=args.label, compression_level=args.compression_level)
            print(f"Created {out}")
            return 0
        use_container = resolve_use_container(args.tools)
        if os.geteuid() != 0:
            if not args.no_sudo:
                preflight(require_sudo=True, require_podman=True, require_pack_tools=not use_container)
                return subprocess.run(["sudo", "--", sys.executable, str(Path(__file__).resolve()),
                                       "--no-sudo", *argv]).returncode
            if not use_container:
                preflight(require_sudo=False, require_podman=True, require_pack_tools=True)
                return subprocess.run(["podman", "unshare", sys.executable, str(Path(__file__).resolve()),
                                       "--no-sudo", *argv]).returncode
        out = build_iso(args.image, args.output, label=args.label, compression_level=args.compression_level,
                        workdir=args.workdir, keep_workdir=args.keep_workdir,
                        tools=args.tools, tools_image=args.tools_image)
    except subprocess.CalledProcessError as error:
        detail = f": {error.stderr.strip()}" if error.stderr else ""
        print(f"ISO build failed: {error.cmd[0]} exited with status {error.returncode}{detail}", file=sys.stderr)
        return 1
    except (OSError, ValueError) as error:
        print(f"ISO build failed: {error}", file=sys.stderr)
        return 1
    print(f"Created {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
