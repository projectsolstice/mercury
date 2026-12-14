"""Carry filesystem metadata across BuildStream's content store to Chunkah."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import stat
import sys


def children(directory):
    # Sorted traversal makes the metadata and hardlink representatives stable.
    with os.scandir(directory) as entries:
        return sorted(entries, key=lambda e: e.name)


def capture(root, output, *, read_xattrs=True):
    """Record metadata, including file capabilities when running under fakecap."""
    links = {}

    def visit(path, rel):
        info = path.lstat()
        attrs = {}
        link = None
        if stat.S_ISREG(info.st_mode):
            if info.st_nlink > 1:
                key = info.st_dev, info.st_ino
                link = links.get(key)
                links.setdefault(key, rel)
            if read_xattrs:
                for name in sorted(os.listxattr(path, follow_symlinks=False)):
                    # Internal CAS checksums are invalid after stamping os-release.
                    if name != "user.checksum.sha256":
                        attrs[name] = os.getxattr(path, name, follow_symlinks=False).hex()
        elif not (stat.S_ISDIR(info.st_mode) or stat.S_ISLNK(info.st_mode)):
            raise ValueError(f"unsupported file type: {rel}")
        row = [rel, info.st_mode, info.st_uid, info.st_gid, attrs, link]
        print(json.dumps(row, separators=(",", ":")), file=output)
        if stat.S_ISDIR(info.st_mode):
            for entry in children(path):
                visit(path / entry.name, rel.rstrip("/") + "/" + entry.name)

    visit(root, "/")


def merge(bundle, boot_manifest, prefixes, required):
    """Merge only additive boot files, never following an existing symlink."""
    root = bundle / "rootfs"
    upper = bundle / "boot-layer"
    owners = bundle / "ownership.tsv"
    base_paths = {line.split("\t", 1)[0] for line in owners.read_text().splitlines()}
    for path in required:
        if path not in base_paths or not os.path.lexists(root / path.lstrip("/")):
            raise ValueError(f"required base path missing: {path}")

    def add(src, dst, rel):
        for entry in children(src):
            path = rel + "/" + entry.name
            target = dst / entry.name
            directory = entry.is_dir(follow_symlinks=False)
            if ".wh." in entry.name:
                raise ValueError(f"boot whiteout: {path}")
            if not any(path == p or path.startswith(p + "/") or
                       (directory and p.startswith(path + "/")) for p in prefixes):
                raise ValueError(f"outside allowed boot paths: {path}")
            if os.path.lexists(target):
                if not directory or not stat.S_ISDIR(target.lstat().st_mode):
                    raise ValueError(f"boot path conflicts with base: {path}")
            elif directory:
                target.mkdir()
            if directory:
                add(Path(entry.path), target, path)
            else:
                os.rename(entry.path, target)
        src.rmdir()

    # Unlike the base under fakecap, the boot tree comes straight from CAS.
    # It has no stored xattrs and its mount can reject listxattr with ENOTSUP.
    with (bundle / "metadata.jsonl").open("a") as out:
        capture(upper, out, read_xattrs=False)
    add(upper, root, "")
    with owners.open("a") as out:
        out.write(boot_manifest.read_text())


def stamp(path, version):
    if not re.fullmatch(r"[0-9]{8}", version):
        raise ValueError("expected YYYYMMDD")
    data = path.read_text()
    for key in ("VERSION_ID", "IMAGE_VERSION"):
        data, count = re.subn(rf"^{key}=.*$", f'{key}="{version}"', data, flags=re.M)
        if count != 1:
            raise ValueError(f"expected exactly one {key} in os-release")
    path.write_text(data)


def restore(root, metadata, owners, version):
    """Restore metadata on a private checkout (caller must chroot first)."""
    stamp(root / "usr/lib/os-release", version)
    # Match the SDK's normalized image epoch, including newly created dirs.
    epoch = int(os.environ.get("SOURCE_DATE_EPOCH", "1320937200"))
    seen = set()
    for line in metadata:
        rel, mode, uid, gid, attrs, link = json.loads(line)
        if not rel.startswith("/") or ".." in rel.split("/"):
            raise ValueError(f"invalid image path: {rel}")
        path = root / rel.lstrip("/")
        info = path.lstat()
        if stat.S_IFMT(info.st_mode) != stat.S_IFMT(mode):
            raise ValueError(f"file type changed: {rel}")
        if rel in seen:
            if stat.S_ISDIR(mode):
                continue  # shared base and boot parent, base metadata wins
            raise ValueError(f"duplicate image path: {rel}")
        seen.add(rel)
        if link is not None:
            if link not in seen or link == rel or not stat.S_ISREG(mode):
                raise ValueError(f"invalid hardlink: {rel}")
            path.unlink()
            os.link(root / link.lstrip("/"), path, follow_symlinks=False)
            continue
        # chown clears setuid and file capabilities. Set them in this order.
        os.chown(path, uid, gid, follow_symlinks=False)
        if not stat.S_ISLNK(mode):
            os.chmod(path, stat.S_IMODE(mode))
        for key, value in attrs.items():
            os.setxattr(path, key, bytes.fromhex(value), follow_symlinks=False)
        os.utime(path, (epoch, epoch), follow_symlinks=False)
    if owners is not None:
        label(root, owners)
    print(f"Restored {len(seen)} entries")


def label(root, owners, *, uki_only=False):
    """Apply Chunkah component xattrs (caller must chroot first)."""
    epoch = int(os.environ.get("SOURCE_DATE_EPOCH", "1320937200"))
    labeled = 0
    if not uki_only:
        for line in owners:
            if line.startswith("#") or not line.strip():
                continue
            name, component, interval = line.rstrip("\n").split("\t")
            path = root / name.lstrip("/")
            try:
                info = path.lstat()
            except FileNotFoundError:
                continue  # split out into the UKI (vmlinuz / initramfs.img)
            if stat.S_ISREG(info.st_mode):
                os.setxattr(path, "user.component", component.encode(), follow_symlinks=False)
                os.setxattr(path, "user.update-interval", interval.encode(), follow_symlinks=False)
                labeled += 1
    uki_dir = root / "boot/EFI/Linux"
    if uki_dir.is_dir():
        root_info = root.lstat()
        for rel_dir in ("boot", "boot/EFI", "boot/EFI/Linux"):
            d = root / rel_dir
            os.chown(d, root_info.st_uid, root_info.st_gid, follow_symlinks=False)
            os.chmod(d, 0o755)
            os.utime(d, (epoch, epoch), follow_symlinks=False)
        for uki in sorted(uki_dir.glob("*.efi")):
            os.chown(uki, root_info.st_uid, root_info.st_gid, follow_symlinks=False)
            os.chmod(uki, 0o644)
            os.setxattr(uki, "user.component", b"boot", follow_symlinks=False)
            os.setxattr(uki, "user.update-interval", b"weekly", follow_symlinks=False)
            os.utime(uki, (epoch, epoch), follow_symlinks=False)
            labeled += 1
    print(f"Labeled {labeled} entries")


def _is_split_kernel_path(rel):
    parts = rel.strip("/").split("/")
    return (len(parts) == 5 and parts[:3] == ["usr", "lib", "modules"]
            and parts[4] in ("vmlinuz", "initramfs.img", ".vmlinuz.hmac"))


def verify(root, metadata):
    """Verify modes, ownership, hardlinks, xattrs, and boot mount points."""
    scripts_dir = str(Path(__file__).resolve().parent)
    if scripts_dir not in sys.path:
        sys.path.insert(0, scripts_dir)
    from uki_pe import find_ukis

    ukis = find_ukis(root)
    has_uki = bool(ukis)
    root_info = root.lstat()
    for uki in ukis:
        info = uki.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_size == 0:
            raise ValueError(f"invalid UKI: /{uki.relative_to(root)}")
        if (stat.S_IMODE(info.st_mode), info.st_uid, info.st_gid) != (0o644, root_info.st_uid, root_info.st_gid):
            raise ValueError(f"unexpected UKI mode or ownership: /{uki.relative_to(root)}")
    seen = set()
    for line in metadata:
        rel, mode, uid, gid, attrs, link = json.loads(line)
        if rel in seen or rel in ("/", "/sysroot") or rel.startswith("/sysroot/"):
            continue
        if has_uki and _is_split_kernel_path(rel):
            if os.path.lexists(root / rel.lstrip("/")):
                raise ValueError(f"UKI image still contains split kernel file: {rel}")
            continue
        seen.add(rel)
        path = root / rel.lstrip("/")
        info = path.lstat()
        if (info.st_mode, info.st_uid, info.st_gid) != (mode, uid, gid):
            raise ValueError(f"import changed mode or ownership: {rel} "
                             f"expected {mode:o} {uid}:{gid}, got {info.st_mode:o} {info.st_uid}:{info.st_gid}")
        if link is not None:
            target = (root / link.lstrip("/")).lstat()
            if (info.st_dev, info.st_ino) != (target.st_dev, target.st_ino):
                raise ValueError(f"import broke hardlink: {rel} -> {link}")
        for key, value in attrs.items():
            try:
                actual = os.getxattr(path, key, follow_symlinks=False).hex()
            except OSError as exc:
                raise ValueError(f"import dropped {key}: {rel}") from exc
            if actual != value:
                raise ValueError(f"import changed {key}: {rel}")
    for name in ("dev", "proc", "sys", "run"):
        if "/" + name not in seen or not stat.S_ISDIR((root / name).lstat().st_mode):
            raise ValueError(f"missing boot mount point: /{name}")
    print(f"Verified {len(seen)} entries")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    save = commands.add_parser("capture")
    save.add_argument("root", type=Path)
    save.add_argument("metadata", type=Path)
    combine = commands.add_parser("merge")
    combine.add_argument("bundle", type=Path)
    combine.add_argument("owners", type=Path)
    combine.add_argument("--allow-prefix", action="append", required=True)
    combine.add_argument("--require-base-path", action="append", required=True)
    apply = commands.add_parser("restore")
    apply.add_argument("bundle", type=Path)
    apply.add_argument("version")
    tag = commands.add_parser("label")
    tag.add_argument("bundle", type=Path)
    tag.add_argument("--uki-only", action="store_true")
    check = commands.add_parser("verify")
    check.add_argument("root", type=Path)
    check.add_argument("metadata", type=Path)
    args = parser.parse_args()
    if args.command == "capture":
        with args.metadata.open("w") as out:
            capture(args.root, out)
    elif args.command == "merge":
        merge(args.bundle, args.owners, args.allow_prefix, args.require_base_path)
    elif args.command == "verify":
        # Import uki_pe before chrooting into the target rootfs.
        scripts_dir = str(Path(__file__).resolve().parent)
        if scripts_dir not in sys.path:
            sys.path.insert(0, scripts_dir)
        import uki_pe  # noqa: F401
        with args.metadata.open() as metadata:
            os.chroot(args.root)
            os.chdir("/")
            verify(Path("/"), metadata)
    elif args.command == "label":
        with (args.bundle / "ownership.tsv").open() as owners:
            os.chroot(args.bundle / "rootfs")
            os.chdir("/")
            label(Path("/"), owners, uki_only=args.uki_only)
    else:
        with (args.bundle / "metadata.jsonl").open() as metadata, \
             (args.bundle / "ownership.tsv").open() as owners:
            # Contain absolute symlinks within the disposable rootfs.
            os.chroot(args.bundle / "rootfs")
            os.chdir("/")
            restore(Path("/"), metadata, owners, args.version)


if __name__ == "__main__":
    main()
