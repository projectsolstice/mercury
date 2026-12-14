"""Carry filesystem metadata across BuildStream's content store to Chunkah."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import stat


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
    components = {}
    for line in owners:
        if line.startswith("#") or not line.strip():
            continue
        name, component, interval = line.rstrip("\n").split("\t")
        components[name] = (component.encode(), interval.encode())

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
        if stat.S_ISREG(mode) and rel in components:
            component, interval = components[rel]
            os.setxattr(path, "user.component", component)
            os.setxattr(path, "user.update-interval", interval)
        os.utime(path, (epoch, epoch), follow_symlinks=False)
    print(f"Restored {len(seen)} entries")


def verify(root, metadata):
    """Verify modes, ownership, hardlinks, xattrs, and boot mount points."""
    seen = set()
    for line in metadata:
        rel, mode, uid, gid, attrs, link = json.loads(line)
        if rel in seen or rel in ("/", "/sysroot") or rel.startswith("/sysroot/"):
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
        with args.metadata.open() as metadata:
            os.chroot(args.root)
            os.chdir("/")
            verify(Path("/"), metadata)
    else:
        with (args.bundle / "metadata.jsonl").open() as metadata, (args.bundle / "ownership.tsv").open() as owners:
            # Contain absolute symlinks within the disposable rootfs.
            os.chroot(args.bundle / "rootfs")
            os.chdir("/")
            restore(Path("/"), metadata, owners, args.version)


if __name__ == "__main__":
    main()
