#!/usr/bin/env python3
"""Build an offline Mercury live ISO from a local Podman image."""

import argparse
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


DEFAULT_IMAGE = "localhost/mercury:latest"
DEFAULT_LABEL = "MERCURY_LIVE"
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
if command -v udevadm >/dev/null; then
    udevadm settle --timeout=1 || true
fi
dev=
while (( SECONDS < deadline )); do
    if [[ -b "$by_label" ]]; then
        dev="$by_label"
        break
    fi
    dev=$(blkid -L "$label" 2>/dev/null || true)
    if [[ -b "$dev" ]]; then
        break
    fi
    sleep 0.2
done
if [[ ! -b "$dev" ]]; then
    echo "Mercury live ISO with label $label was not found" >&2
    exit 1
fi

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
    archive.extend(b"070701" + "".join(f"{field:08x}" for field in fields).encode("ascii"))
    archive.extend(name)
    archive.extend(b"\0" * (-len(archive) % 4))
    archive.extend(data)
    archive.extend(b"\0" * (-len(archive) % 4))


def build_live_overlay_cpio(label=DEFAULT_LABEL):
    """Return the initrd overlay as zstd-compressed or plain newc bytes."""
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
    }
    for unit in MASKED_UNITS:
        entries[f"{SYSTEM_UNITS}/{unit}"] = (stat.S_IFLNK | 0o777, b"/dev/null")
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
    if zstd is not None:
        return zstd.compress(archive, level=3)
    return bytes(archive)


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


def kernel_files(root):
    modules = root / "usr/lib/modules"
    kernels = sorted(path for path in modules.glob("*") if path.is_dir())
    if len(kernels) != 1:
        raise ValueError(f"Expected one kernel directory under {modules}, found {len(kernels)}")
    paths = [kernels[0] / name for name in ("vmlinuz", "initramfs.img")]
    for path in paths:
        if not path.is_file():
            raise ValueError(f"Missing kernel boot file: {path}")
    return {f"EFI/mercury/{path.name}": path for path in paths}


def select_efi_bootloaders(root):
    systemd_boot = root / "usr/lib/systemd/boot/efi/systemd-bootx64.efi"
    shim_dir = root / "usr/lib/mercury/secure-boot"
    signed_chain = {
        "EFI/BOOT/BOOTX64.EFI": shim_dir / "shimx64.efi",
        "EFI/BOOT/mmx64.efi": shim_dir / "mmx64.efi",
        "EFI/BOOT/grubx64.efi": systemd_boot.with_suffix(".efi.signed"),
    }
    if all(path.is_file() for path in signed_chain.values()):
        return signed_chain
    if any(path.exists() for path in signed_chain.values()) or shim_dir.exists():
        missing = [str(path) for path in signed_chain.values() if not path.is_file()]
        raise ValueError(f"Incomplete signed EFI chain: {', '.join(missing)}")
    if not systemd_boot.is_file():
        raise ValueError(f"Unsigned loader is missing: {systemd_boot}")
    return {"EFI/BOOT/BOOTX64.EFI": systemd_boot}


def efi_image_size(payload_bytes):
    alignment = 4 * MIB
    sized = ((payload_bytes + 32 * MIB + alignment - 1) // alignment) * alignment
    return max(64 * MIB, sized)


def missing_pack_tools():
    missing = [name for name in ("mksquashfs", "xorriso", "mmd", "mcopy") if not shutil.which(name)]
    if not (shutil.which("mkfs.vfat") or shutil.which("mkfs.fat")):
        missing.append("mkfs.vfat or mkfs.fat (dosfstools)")
    return missing


def preflight(*, require_sudo=False, require_podman=True, require_pack_tools=True):
    missing = []
    if require_podman and not shutil.which("podman"):
        missing.append("podman")
    if require_sudo and not shutil.which("sudo"):
        missing.append("sudo")
    mkfs = shutil.which("mkfs.vfat") or shutil.which("mkfs.fat")
    if require_pack_tools:
        missing.extend(missing_pack_tools())
    if missing:
        raise ValueError("Missing host tools: " + ", ".join(missing)
                         + ". Install the listed tools and retry.")
    return mkfs


def resolve_use_container(tools_mode):
    if tools_mode == "container":
        return True
    if tools_mode == "host":
        return False
    return bool(missing_pack_tools())


def ensure_source_image(image):
    probe = subprocess.run(["podman", "image", "exists", "--", image], check=False)
    if probe.returncode == 0:
        return
    if image.startswith("localhost/"):
        raise ValueError(
            f"Local image not found in podman: {image}. "
            "Run `just build` / `just export` or pass a pullable image such as "
            "ghcr.io/projectsolstice/mercury:latest."
        )
    subprocess.run(["podman", "pull", "--", image], check=True)


def ensure_tools_image(tools_image=DEFAULT_TOOLS_IMAGE):
    probe = subprocess.run(["podman", "image", "exists", "--", tools_image], check=False)
    if probe.returncode == 0:
        return
    if tools_image != DEFAULT_TOOLS_IMAGE:
        raise ValueError(f"Tools container image not found in podman: {tools_image}")
    with tempfile.TemporaryDirectory(prefix="mercury-iso-tools-ctx-") as ctx:
        subprocess.run(
            ["podman", "build", "-t", tools_image, "-f", "-", ctx],
            input=TOOLS_CONTAINERFILE.encode("ascii"),
            check=True,
        )


@contextmanager
def scratch_directory(workdir, keep):
    if workdir is None:
        candidates = {Path(tempfile.gettempdir()), Path("/var/tmp")}
        workdir = max((path for path in candidates if os.access(path, os.W_OK | os.X_OK)),
                      key=lambda path: (shutil.disk_usage(path).free, path == Path("/var/tmp")))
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
    build_failed = False
    try:
        root = Path(mount)
        if not root.is_absolute():
            raise ValueError("Podman did not return an absolute image mount path")
        yield root
    except BaseException:
        build_failed = True
        raise
    finally:
        try:
            subprocess.run(["podman", "image", "umount", "--", image], check=True)
        except (OSError, subprocess.CalledProcessError) as error:
            if not build_failed:
                raise
            print(f"Failed to unmount {image}: {error}", file=sys.stderr)


def build_efi_image(path, boot_files, mkfs):
    with path.open("wb") as esp:
        esp.truncate(efi_image_size(sum(source.stat().st_size for source in boot_files.values())))
    subprocess.run([mkfs, "-F", "32", str(path)], check=True)
    for directory in ("EFI", "EFI/BOOT", "EFI/mercury", "loader", "loader/entries"):
        subprocess.run(["mmd", "-i", str(path), f"::/{directory}"], check=True)
    for destination, source in boot_files.items():
        subprocess.run(["mcopy", "-i", str(path), str(source), f"::/{destination}"], check=True)


def export_oci_dir(image, oci_dir):
    if skopeo := shutil.which("skopeo"):
        subprocess.run([skopeo, "copy", "--dest-compress-format", "zstd",
                        f"containers-storage:{image}", f"oci:{oci_dir}"], check=True)
    else:
        subprocess.run(["podman", "save", "--format", "oci-dir",
                        "-o", str(oci_dir), "--", image], check=True)


def pack_iso_from_root(root, scratch, output, *, label=DEFAULT_LABEL,
                       compression_level=15, mkfs=None):
    validate_label(label)
    if not 1 <= compression_level <= 22:
        raise ValueError("SquashFS zstd compression level must be between 1 and 22")
    if mkfs is None:
        mkfs = preflight(require_podman=False, require_pack_tools=True)
    root = Path(root)
    scratch = Path(scratch)
    output = Path(output).absolute()
    output.parent.mkdir(parents=True, exist_ok=True)
    iso_root = scratch / "iso"
    live_os = iso_root / "LiveOS"
    live_os.mkdir(parents=True, exist_ok=True)
    esp = iso_root / "efiboot.img"

    temporary_output = output.with_name(f".{output.name}.tmp.{os.getpid()}")
    temporary_output.unlink(missing_ok=True)
    try:
        boot_files = kernel_files(root) | select_efi_bootloaders(root)
        overlay = scratch / "live-overlay.img"
        overlay.write_bytes(build_live_overlay_cpio(label))
        boot_files["EFI/mercury/live-overlay.img"] = overlay
        for destination, config in render_loader_configs().items():
            path = scratch / destination
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(config, encoding="ascii")
            boot_files[destination] = path
        build_efi_image(esp, boot_files, mkfs)

        subprocess.run([
            "mksquashfs", str(root), str(live_os / "rootfs.squashfs"),
            "-comp", "zstd", "-Xcompression-level", str(compression_level),
            "-noappend", "-wildcards", "-e", "var/cache/*", "tmp/*",
            "run/*", "proc/*", "sys/*", "dev/*",
        ], check=True)

        subprocess.run([
            "xorriso", "-as", "mkisofs", "-o", str(temporary_output), "-V", label,
            "-iso-level", "3", "-R", "-J", "-joliet-long", "-e", "efiboot.img",
            "-no-emul-boot", "-efi-boot-part", "--efi-boot-image", str(iso_root),
        ], check=True)

        if os.geteuid() == 0 and "SUDO_UID" in os.environ and "SUDO_GID" in os.environ:
            os.chown(temporary_output, int(os.environ["SUDO_UID"]), int(os.environ["SUDO_GID"]))
        temporary_output.replace(output)
    except BaseException:
        temporary_output.unlink(missing_ok=True)
        raise
    return output


def build_iso(image=DEFAULT_IMAGE, output="mercury-live.iso", *, label=DEFAULT_LABEL,
              compression_level=15, workdir=None, keep_workdir=False,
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
            script_dir = Path(__file__).resolve().parent
            subprocess.run([
                "podman", "run", "--rm", "--security-opt", "label=disable",
                "--mount", f"type=image,src={image},dst=/mnt/root",
                "-v", f"{script_dir}:/scripts:ro",
                "-v", f"{scratch}:/work",
                "-v", f"{output.parent}:/out",
                tools_image,
                "python3", "/scripts/build_iso.py", "--in-container",
                "--root", "/mnt/root",
                "--scratch", "/work",
                "--output", f"/out/{output.name}",
                "--label", label,
                "--compression-level", str(compression_level),
            ], check=True)
            if os.geteuid() == 0 and "SUDO_UID" in os.environ and "SUDO_GID" in os.environ:
                os.chown(output, int(os.environ["SUDO_UID"]), int(os.environ["SUDO_GID"]))
            return output

        temporary_output = output.with_name(f".{output.name}.tmp.{os.getpid()}")
        temporary_output.unlink(missing_ok=True)
        try:
            with mounted_image(image) as root:
                boot_files = kernel_files(root) | select_efi_bootloaders(root)
                overlay = scratch / "live-overlay.img"
                overlay.write_bytes(build_live_overlay_cpio(label))
                boot_files["EFI/mercury/live-overlay.img"] = overlay
                for destination, config in render_loader_configs().items():
                    path = scratch / destination
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_text(config, encoding="ascii")
                    boot_files[destination] = path
                build_efi_image(iso_root / "efiboot.img", boot_files, mkfs)
                export_oci_dir(image, oci)
                subprocess.run([
                    "mksquashfs", str(root), str(iso_root / "LiveOS/rootfs.squashfs"),
                    "-comp", "zstd", "-Xcompression-level", str(compression_level),
                    "-noappend", "-wildcards", "-e", "var/cache/*", "tmp/*",
                    "run/*", "proc/*", "sys/*", "dev/*",
                ], check=True)

            subprocess.run([
                "xorriso", "-as", "mkisofs", "-o", str(temporary_output), "-V", label,
                "-iso-level", "3", "-R", "-J", "-joliet-long", "-e", "efiboot.img",
                "-no-emul-boot", "-efi-boot-part", "--efi-boot-image", str(iso_root),
            ], check=True)

            if os.geteuid() == 0 and "SUDO_UID" in os.environ and "SUDO_GID" in os.environ:
                os.chown(temporary_output, int(os.environ["SUDO_UID"]), int(os.environ["SUDO_GID"]))
            temporary_output.replace(output)
        except BaseException:
            temporary_output.unlink(missing_ok=True)
            raise
    return output


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", default=DEFAULT_IMAGE)
    parser.add_argument("--output", default="mercury-live.iso")
    parser.add_argument("--label", default=DEFAULT_LABEL)
    parser.add_argument("--compression-level", type=int, default=15)
    parser.add_argument("--workdir", help="Parent directory for build scratch space")
    parser.add_argument("--keep-workdir", action="store_true", help="Preserve build scratch space")
    parser.add_argument("--no-sudo", action="store_true", help="Use the current user's Podman storage")
    parser.add_argument(
        "--tools",
        choices=("auto", "host", "container"),
        default="auto",
        help="Where to run mksquashfs/xorriso/mtools/dosfstools (default: auto)",
    )
    parser.add_argument(
        "--tools-image",
        default=DEFAULT_TOOLS_IMAGE,
        help="Container image providing ISO packing tools when running containerized",
    )
    parser.add_argument("--in-container", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--root", help=argparse.SUPPRESS)
    parser.add_argument("--scratch", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    try:
        validate_label(args.label)
        if args.in_container:
            if not args.root or not args.scratch:
                raise ValueError("--in-container requires --root and --scratch")
            output = pack_iso_from_root(
                args.root, args.scratch, args.output,
                label=args.label, compression_level=args.compression_level,
            )
            print(f"Created {output}")
            return 0

        use_container = resolve_use_container(args.tools)
        if os.geteuid() != 0:
            if not args.no_sudo:
                preflight(require_sudo=True, require_podman=True, require_pack_tools=not use_container)
                return subprocess.run([
                    "sudo", "--", sys.executable, str(Path(__file__).resolve()),
                    "--no-sudo", *argv,
                ]).returncode
            if not use_container:
                preflight(require_sudo=False, require_podman=True, require_pack_tools=True)
                return subprocess.run([
                    "podman", "unshare", sys.executable, str(Path(__file__).resolve()),
                    "--no-sudo", *argv,
                ]).returncode

        output = build_iso(
            args.image, args.output, label=args.label,
            compression_level=args.compression_level, workdir=args.workdir,
            keep_workdir=args.keep_workdir, tools=args.tools,
            tools_image=args.tools_image,
        )
    except subprocess.CalledProcessError as error:
        detail = f": {error.stderr.strip()}" if error.stderr else ""
        print(f"ISO build failed: {error.cmd[0]} exited with status {error.returncode}{detail}",
              file=sys.stderr)
        return 1
    except (OSError, ValueError) as error:
        print(f"ISO build failed: {error}", file=sys.stderr)
        return 1
    print(f"Created {output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
