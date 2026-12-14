"""Offline tests for the BuildStream to Chunkah filesystem handoff."""
import errno
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts import image_rootfs as image


class RootfsTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.bundle = Path(tmp.name)
        self.root = self.bundle / "rootfs"
        self.upper = self.bundle / "boot-layer"
        (self.root / "usr/lib").mkdir(parents=True)
        for name in ("dev", "proc", "sys", "run"):
            (self.root / name).mkdir()
        self.release = self.root / "usr/lib/os-release"
        self.release.write_text('VERSION_ID="0"\nIMAGE_VERSION="0"\n')
        self.owners = self.bundle / "ownership.tsv"
        self.owners.write_text("# header\n/usr/lib/os-release\tbase\tmonthly\n")
        self.metadata = self.bundle / "metadata.jsonl"
        self.boot_owners = self.bundle / "boot.tsv"
        self.boot_owners.write_text("/usr/lib/modules/kernel\tboot\tweekly\n")
        self.kernel = self.upper / "usr/lib/modules/kernel"
        self.kernel.parent.mkdir(parents=True)
        self.kernel.write_bytes(b"kernel")

    def merge(self):
        with self.metadata.open("w") as out:
            image.capture(self.root, out)
        image.merge(self.bundle, self.boot_owners, ["/usr/lib/modules"], ["/usr/lib/os-release"])

    def test_only_base_requires_xattr_support(self):
        unsupported = OSError(errno.ENOTSUP, "boot CAS mount")
        with patch.object(os, "listxattr", side_effect=unsupported):
            with self.assertRaises(OSError):
                image.capture(self.root, io.StringIO())
        with self.metadata.open("w") as out:
            image.capture(self.root, out)
        with patch.object(os, "listxattr", side_effect=unsupported) as probe:
            image.merge(self.bundle, self.boot_owners, ["/usr/lib/modules"], ["/usr/lib/os-release"])
            probe.assert_not_called()
        self.assertEqual((self.root / "usr/lib/modules/kernel").read_bytes(), b"kernel")

    def test_round_trip(self):
        self.release.chmod(0o640)
        os.setxattr(self.release, "user.fixture", b"\0\xff")
        (self.root / "link").symlink_to("usr/lib/os-release")
        self.merge()
        self.assertFalse(self.upper.exists())
        os.removexattr(self.release, "user.fixture")
        self.release.chmod(0o644)
        with self.metadata.open() as meta, self.owners.open() as owners:
            image.restore(self.root, meta, owners, "20261214")
        self.assertEqual(self.release.read_text(), 'VERSION_ID="20261214"\nIMAGE_VERSION="20261214"\n')
        self.assertEqual(os.getxattr(self.release, "user.fixture"), b"\0\xff")
        self.assertEqual(os.getxattr(self.release, "user.component"), b"base")
        kernel = self.root / "usr/lib/modules/kernel"
        self.assertEqual(os.getxattr(kernel, "user.update-interval"), b"weekly")
        self.assertEqual(kernel.read_bytes(), b"kernel")
        self.assertEqual(os.readlink(self.root / "link"), "usr/lib/os-release")
        with self.metadata.open() as meta:
            image.verify(self.root, meta)
        self.release.chmod(0o777)
        with self.metadata.open() as meta, self.assertRaisesRegex(ValueError, "ownership"):
            image.verify(self.root, meta)
        self.release.chmod(0o640)
        os.removexattr(self.release, "user.fixture")
        with self.metadata.open() as meta, self.assertRaisesRegex(ValueError, "dropped user.fixture"):
            image.verify(self.root, meta)

    def test_missing_mount_target_fails_before_boot(self):
        (self.root / "sys").rmdir()
        self.merge()
        with self.metadata.open() as meta, self.assertRaisesRegex(ValueError, "/sys"):
            image.verify(self.root, meta)

    def test_preserve_hardlinks(self):
        os.link(self.release, self.root / "same")
        self.merge()
        self.release.unlink()
        self.release.write_bytes((self.root / "same").read_bytes())
        with self.metadata.open() as meta, self.owners.open() as owners:
            image.restore(self.root, meta, owners, "20261214")
        self.assertTrue(self.release.samefile(self.root / "same"))
        with self.metadata.open() as meta:
            image.verify(self.root, meta)
        (self.root / "same").unlink()
        (self.root / "same").write_bytes(self.release.read_bytes())
        (self.root / "same").chmod(self.release.stat().st_mode & 0o7777)
        with self.metadata.open() as meta, self.assertRaisesRegex(ValueError, "hardlink"):
            image.verify(self.root, meta)

    def test_capabilities_follow_ownership_and_mode(self):
        info = self.release.stat()
        row = ["/usr/lib/os-release", info.st_mode, 0, 0, {"security.capability": "00ff"}, None]
        calls = []
        with patch.object(os, "chown", side_effect=lambda *a, **kw: calls.append("owner")), \
             patch.object(os, "chmod", side_effect=lambda *a: calls.append("mode")), \
             patch.object(os, "setxattr", side_effect=lambda p, k, v, **kw: calls.append((k, v))):
            image.restore(self.root, [json.dumps(row)], io.StringIO(), "20261214")
        self.assertEqual(calls, ["owner", "mode", ("security.capability", b"\0\xff")])

    def test_whiteout(self):
        self.kernel.rename(self.kernel.with_name(".wh.kernel"))
        with self.assertRaisesRegex(ValueError, "whiteout"):
            self.merge()

    def test_prefix_and_symlink_boundary(self):
        (self.upper / "etc").symlink_to("/usr")
        with self.assertRaisesRegex(ValueError, "outside allowed"):
            self.merge()

    def test_base_symlink_cannot_redirect_merge(self):
        (self.root / "usr/lib/modules").symlink_to(self.bundle)
        with self.assertRaisesRegex(ValueError, "conflicts"):
            self.merge()
        self.assertFalse((self.bundle / "kernel").exists())

    def test_file_collision(self):
        target = self.root / "usr/lib/modules/kernel"
        target.parent.mkdir()
        target.write_text("existing")
        with self.assertRaisesRegex(ValueError, "conflicts"):
            self.merge()
        self.assertEqual(target.read_text(), "existing")

    def test_required_base_file(self):
        self.release.unlink()
        with self.assertRaisesRegex(ValueError, "required base path"):
            self.merge()

    def test_invalid_stamp(self):
        with self.assertRaises(ValueError):
            image.stamp(self.release, "bad")
        self.release.write_text("VERSION_ID=0\n")
        with self.assertRaisesRegex(ValueError, "IMAGE_VERSION"):
            image.stamp(self.release, "20261214")

    def test_uki_split_restore_label_and_verify(self):
        kdir = self.upper / "usr/lib/modules/6.19.0"
        kdir.mkdir(parents=True)
        (kdir / "vmlinuz").write_bytes(b"vmlinuz")
        (kdir / "initramfs.img").write_bytes(b"initrd")
        self.boot_owners.write_text(
            "/usr/lib/modules/kernel\tboot\tweekly\n"
            "/usr/lib/modules/6.19.0/vmlinuz\tboot\tweekly\n"
            "/usr/lib/modules/6.19.0/initramfs.img\tboot\tweekly\n"
        )
        self.merge()
        # restore without owners leaves Chunkah xattrs unset until label runs.
        with self.metadata.open() as meta:
            image.restore(self.root, meta, None, "20261214")
        with self.assertRaises(OSError):
            os.getxattr(self.release, "user.component")
        # Simulate split-kernel-and-rootfs + ukify output.
        (self.root / "usr/lib/modules/6.19.0/vmlinuz").unlink()
        (self.root / "usr/lib/modules/6.19.0/initramfs.img").unlink()
        uki = self.root / "boot/EFI/Linux/6.19.0.efi"
        uki.parent.mkdir(parents=True)
        uki.write_bytes(b"MZ-uki")
        with self.owners.open() as owners:
            image.label(self.root, owners)
        self.assertEqual(os.getxattr(uki, "user.component"), b"boot")
        self.assertEqual(os.getxattr(uki, "user.update-interval"), b"weekly")
        self.assertEqual(os.getxattr(self.release, "user.component"), b"base")
        with patch.object(os, "chown"):
            with self.metadata.open() as meta:
                image.verify(self.root, meta)
        # Leftover vmlinuz alongside a UKI must fail verification.
        (self.root / "usr/lib/modules/6.19.0/vmlinuz").write_bytes(b"vmlinuz")
        with self.metadata.open() as meta, self.assertRaisesRegex(ValueError, "split kernel file"):
            image.verify(self.root, meta)
