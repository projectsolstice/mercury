import os
from pathlib import Path
import stat
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from scripts import build_iso as iso


class LiveOverlayTests(unittest.TestCase):
    def parse_archive(self, archive):
        entries = {}
        offset = 0
        while offset < len(archive):
            self.assertEqual(offset % 4, 0)
            self.assertEqual(archive[offset:offset + 6], b"070701")
            offset += 6
            fields = [int(archive[start:start + 8], 16)
                      for start in range(offset, offset + 104, 8)]
            inode, mode, uid, gid, links, mtime, size, *devices, name_size, checksum = fields
            self.assertEqual((uid, gid, mtime, checksum), (0, 0, 0, 0))
            self.assertEqual(devices, [0, 0, 0, 0])
            offset += 104
            name_bytes = archive[offset:offset + name_size]
            self.assertTrue(name_bytes.endswith(b"\0"))
            name = name_bytes[:-1].decode("ascii")
            offset += name_size
            padding = -offset % 4
            self.assertEqual(archive[offset:offset + padding], b"\0" * padding)
            offset += padding
            data = archive[offset:offset + size]
            self.assertEqual(len(data), size)
            offset += size
            padding = -offset % 4
            self.assertEqual(archive[offset:offset + padding], b"\0" * padding)
            offset += padding

            if name == "TRAILER!!!":
                self.assertEqual((inode, mode, links, size), (0, 0, 1, 0))
                self.assertEqual(offset, len(archive))
                return entries
            self.assertNotIn(name, entries)
            self.assertEqual(inode, len(entries) + 1)
            self.assertEqual(links, 2 if stat.S_ISDIR(mode) else 1)
            if Path(name).parent != Path("."):
                self.assertEqual(entries[str(Path(name).parent)], (stat.S_IFDIR | 0o755, b""))
            entries[name] = mode, data
        self.fail("Missing TRAILER!!!")

    def test_archive_is_deterministic_newc_with_live_mount_and_masks(self):
        with patch.object(iso.shutil, "which", return_value=None), patch.object(iso, "zstd", None):
            archive = iso.build_live_overlay_cpio("TEST-LIVE_01")
            self.assertEqual(archive, iso.build_live_overlay_cpio("TEST-LIVE_01"))
        entries = self.parse_archive(archive)
        self.assertEqual(list(entries), sorted(entries))
        mode, script = entries["usr/libexec/mercury/live-mount"]
        self.assertEqual(mode, stat.S_IFREG | 0o755)
        for snippet in (
            b"#!/bin/bash\n", b"label='TEST-LIVE_01'", b"/dev/disk/by-label/",
            b'blkid -L "$label"', b"SECONDS + 30", b"sleep 0.2", b"modprobe squashfs",
            b"modprobe overlay", b"LiveOS/rootfs.squashfs", b"tmpfs -o mode=0755,size=50%",
            b"mount -t overlay overlay", b"/sysroot",
        ):
            self.assertIn(snippet, script)
        service_path = "usr/lib/systemd/system/mercury-live-mount.service"
        mode, service = entries[service_path]
        self.assertEqual(mode, stat.S_IFREG | 0o644)
        for directive in (
            b"ConditionPathExists=/etc/initrd-release", b"ConditionKernelCommandLine=mercury.live=1",
            b"Before=initrd-root-fs.target", b"OnFailure=emergency.target",
            b"ExecStart=/usr/libexec/mercury/live-mount",
            b"StandardOutput=journal", b"StandardError=journal+console",
        ):
            self.assertIn(directive, service.splitlines())
        link_mode = stat.S_IFLNK | 0o777
        links = {name: value for name, value in entries.items() if stat.S_ISLNK(value[0])}
        self.assertEqual(links, {
            "etc/systemd/system/initrd-root-fs.target.wants/mercury-live-mount.service":
                (link_mode, f"/{service_path}".encode("ascii")),
            "etc/systemd/system/bootc-root-setup.service": (link_mode, b"/dev/null"),
            "etc/systemd/system/ostree-prepare-root.service": (link_mode, b"/dev/null"),
            "etc/systemd/system/systemd-repart.service": (link_mode, b"/dev/null"),
            "etc/systemd/system/sysroot.mount": (link_mode, b"/dev/null"),
        })

    def test_zstd_command_receives_newc_bytes(self):
        result = subprocess.CompletedProcess("zstd", 0, stdout=b"compressed")
        with patch.object(iso.shutil, "which", return_value="/bin/zstd"), \
                patch.object(iso.subprocess, "run", return_value=result) as run:
            self.assertEqual(iso.build_live_overlay_cpio(), b"compressed")
        self.assertEqual(run.call_args.args[0], ["/bin/zstd", "-q", "-3", "-T1", "-c"])
        self.parse_archive(run.call_args.kwargs["input"])
        self.assertTrue(run.call_args.kwargs["check"])

    def test_python_zstd_fallback(self):
        with patch.object(iso.shutil, "which", return_value=None), patch.object(iso, "zstd") as zstd:
            zstd.compress.return_value = b"compressed"
            self.assertEqual(iso.build_live_overlay_cpio(), b"compressed")
        self.parse_archive(zstd.compress.call_args.args[0])
        self.assertEqual(zstd.compress.call_args.kwargs, {"level": 3})


class BootFilesTests(unittest.TestCase):
    def test_loader_configs(self):
        configs = iso.render_loader_configs()
        self.assertEqual(configs.pop("loader/loader.conf").splitlines(),
                         ["default mercury-live.conf", "timeout 3", "console-mode auto", "editor no"])
        common = [
            ["linux", "/EFI/mercury/vmlinuz"],
            ["initrd", "/EFI/mercury/initramfs.img"],
            ["initrd", "/EFI/mercury/live-overlay.img"],
        ]
        for name, title, options in (
            ("mercury-live", "Try or Install Mercury",
             "rd.systemd.gpt_auto=0 mercury.live=1 quiet splash loglevel=3 rd.udev.log_level=3"),
            ("mercury-live-serial", "Try or Install Mercury (Serial Console)",
             "rd.systemd.gpt_auto=0 mercury.live=1 console=ttyS0,115200n8 console=tty0 systemd.log_target=console"),
        ):
            with self.subTest(name=name):
                lines = configs.pop(f"loader/entries/{name}.conf").splitlines()
                self.assertEqual([line.split(maxsplit=1) for line in lines],
                                 [["title", title], *common, ["options", options]])
        self.assertEqual(configs, {})

    def test_efi_selection_requires_complete_signed_chain(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            loader = root / "usr/lib/systemd/boot/efi/systemd-bootx64.efi"
            signed = loader.with_suffix(".efi.signed")
            shim_dir = root / "usr/lib/mercury/secure-boot"
            shim = shim_dir / "shimx64.efi"
            mok = shim_dir / "mmx64.efi"
            loader.parent.mkdir(parents=True)
            loader.touch()
            self.assertEqual(iso.select_efi_bootloaders(root), {"EFI/BOOT/BOOTX64.EFI": loader})
            for path in (signed, shim):
                path.parent.mkdir(parents=True, exist_ok=True)
                path.touch()
            with self.assertRaisesRegex(ValueError, "Incomplete signed EFI chain"):
                iso.select_efi_bootloaders(root)
            mok.touch()
            loader.unlink()
            self.assertEqual(iso.select_efi_bootloaders(root), {
                "EFI/BOOT/BOOTX64.EFI": shim,
                "EFI/BOOT/mmx64.efi": mok,
                "EFI/BOOT/grubx64.efi": signed,
            })
            shim.unlink()
            with self.assertRaisesRegex(ValueError, "Incomplete signed EFI chain"):
                iso.select_efi_bootloaders(root)

    def test_efi_image_size_rounds_up_with_headroom(self):
        self.assertEqual(iso.efi_image_size(0), 64 * iso.MIB)
        self.assertEqual(iso.efi_image_size(1), 64 * iso.MIB)
        self.assertEqual(iso.efi_image_size(32 * iso.MIB), 64 * iso.MIB)
        self.assertEqual(iso.efi_image_size(32 * iso.MIB + 1), 68 * iso.MIB)
        self.assertEqual(iso.efi_image_size(105 * iso.MIB), 140 * iso.MIB)

    def test_validate_label(self):
        for label in ("MERCURY_LIVE", "X", "A" * 32, "OS_2026-12"):
            self.assertEqual(iso.validate_label(label), label)
        for label in ("", "A" * 33, "lower", "BAD LABEL", "NO/PATH", "X\n", "É"):
            with self.subTest(label=label), self.assertRaises(ValueError):
                iso.validate_label(label)


class BuildIsoTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.workspace = Path(tmp.name)
        self.root = self.workspace / "image"
        self.output = self.workspace / "installer.iso"
        self.partial = self.output.with_name(f".{self.output.name}.tmp.{os.getpid()}")
        self.workdir = self.workspace / "scratch"
        self.image = "localhost/mercury:test"
        for name in (
            "usr/lib/modules/1.2.3/vmlinuz", "usr/lib/modules/1.2.3/initramfs.img",
            "usr/lib/systemd/boot/efi/systemd-bootx64.efi",
        ):
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"boot file")
        self.commands = []
        self.mcopy_contents = {}
        self.fail_command = None
        self.skopeo = "/bin/skopeo"
        self.expected_mount = ["podman", "image", "mount", "--", self.image]
        self.expected_umount = ["podman", "image", "umount", "--", self.image]
        for mocked in (
            patch.object(iso.shutil, "which", side_effect=self.which),
            patch.object(iso, "zstd", None),
            patch.object(iso.subprocess, "run", side_effect=self.run_command),
        ):
            mocked.start()
            self.addCleanup(mocked.stop)

    def which(self, command):
        if command == "skopeo":
            return self.skopeo
        if command not in {"zstd", "mkfs.vfat"}:
            return f"/bin/{command}"
        return None

    def run_command(self, argv, **kwargs):
        if argv[:3] == ["podman", "image", "exists"]:
            return subprocess.CompletedProcess(argv, 0)
        self.assertTrue(kwargs["check"])
        self.commands.append(argv)
        if argv == self.expected_mount:
            return subprocess.CompletedProcess(argv, 0, stdout=f"{self.root}\n")
        if argv[0] == "/bin/mkfs.fat":
            self.assertEqual(argv[1:3], ["-F", "32"])
            self.assertEqual(Path(argv[3]).stat().st_size, 64 * iso.MIB)
        if argv[0] == "mcopy":
            self.mcopy_contents[argv[-1]] = Path(argv[-2]).read_bytes()
        if argv[0] == "xorriso":
            self.assertEqual(self.output.read_bytes(), b"previous ISO")
            self.assertEqual(Path(argv[4]), self.partial)
            self.assertFalse(self.partial.exists())
            self.partial.write_bytes(b"new ISO")
        if argv[0] == self.fail_command:
            raise subprocess.CalledProcessError(1, argv)
        return subprocess.CompletedProcess(argv, 0)

    def build(self, **kwargs):
        self.output.write_bytes(b"previous ISO")
        return iso.build_iso(self.image, self.output, label="TEST-LIVE",
                             compression_level=9, workdir=self.workdir, **kwargs)

    def test_build_orchestrates_tools_and_publishes_atomically(self):
        self.assertEqual(self.build(), self.output)
        self.assertEqual(self.output.read_bytes(), b"new ISO")
        self.assertFalse(self.partial.exists())
        self.assertEqual(list(self.workdir.iterdir()), [])
        self.assertEqual(self.commands[0], self.expected_mount)
        self.assertEqual(self.commands[-2], self.expected_umount)
        iso_root = Path(self.commands[-1][-1])
        self.assertEqual(self.commands[-1], [
            "xorriso", "-as", "mkisofs", "-o", str(self.partial), "-V", "TEST-LIVE",
            "-iso-level", "3", "-R", "-J", "-joliet-long", "-e", "efiboot.img",
            "-no-emul-boot", "-efi-boot-part", "--efi-boot-image", str(iso_root),
        ])
        self.assertIn([
            "/bin/skopeo", "copy", "--dest-compress-format", "zstd",
            f"containers-storage:{self.image}", f"oci:{iso_root / 'mercury-oci'}",
        ], self.commands)
        self.assertIn([
            "mksquashfs", str(self.root), str(iso_root / "LiveOS/rootfs.squashfs"),
            "-comp", "zstd", "-Xcompression-level", "9", "-noappend", "-wildcards",
            "-e", "var/cache/*", "tmp/*", "run/*", "proc/*", "sys/*", "dev/*",
        ], self.commands)
        esp = str(iso_root / "efiboot.img")
        self.assertEqual([command for command in self.commands if command[0] == "mmd"], [
            ["mmd", "-i", esp, f"::/{name}"]
            for name in ("EFI", "EFI/BOOT", "EFI/mercury", "loader", "loader/entries")
        ])
        self.assertEqual([command[:3] for command in self.commands if command[0] == "mcopy"],
                         [["mcopy", "-i", esp]] * 7)
        self.assertEqual(set(self.mcopy_contents), {
            "::/EFI/BOOT/BOOTX64.EFI", "::/EFI/mercury/vmlinuz", "::/EFI/mercury/initramfs.img",
            "::/EFI/mercury/live-overlay.img", "::/loader/loader.conf",
            "::/loader/entries/mercury-live.conf", "::/loader/entries/mercury-live-serial.conf",
        })
        self.assertIn(b"TEST-LIVE", self.mcopy_contents["::/EFI/mercury/live-overlay.img"])

    def test_falls_back_to_podman_oci_export(self):
        self.skopeo = None
        self.build()
        oci = Path(self.commands[-1][-1]) / "mercury-oci"
        self.assertIn(["podman", "save", "--format", "oci-dir", "-o", str(oci), "--", self.image],
                      self.commands)

    def test_unmounts_and_cleans_up_after_squashfs_error(self):
        self.fail_command = "mksquashfs"
        with self.assertRaises(subprocess.CalledProcessError):
            self.build()
        self.assertEqual(self.commands[-1], self.expected_umount)
        self.assertEqual(self.output.read_bytes(), b"previous ISO")
        self.assertFalse(self.partial.exists())
        self.assertEqual(list(self.workdir.iterdir()), [])

    def test_unmounts_when_kernel_is_missing(self):
        (self.root / "usr/lib/modules/1.2.3/vmlinuz").unlink()
        with self.assertRaisesRegex(ValueError, "Missing kernel boot file"):
            self.build()
        self.assertEqual(self.commands, [self.expected_mount, self.expected_umount])
        self.assertEqual(self.output.read_bytes(), b"previous ISO")
        self.assertFalse(self.partial.exists())

    def test_preserves_output_and_removes_partial_iso_after_xorriso_error(self):
        self.fail_command = "xorriso"
        with self.assertRaises(subprocess.CalledProcessError):
            self.build()
        self.assertEqual(self.commands[-2], self.expected_umount)
        self.assertEqual(self.output.read_bytes(), b"previous ISO")
        self.assertFalse(self.partial.exists())

    def test_preflight_lists_all_missing_tools(self):
        with patch.object(iso.shutil, "which", return_value=None):
            with self.assertRaises(ValueError) as error:
                iso.build_iso(self.image, self.output, tools="host")
        for name in ("podman", "mksquashfs", "xorriso", "mmd", "mcopy", "mkfs.vfat", "mkfs.fat"):
            self.assertIn(name, str(error.exception))
        self.assertEqual(self.commands, [])

    def test_auto_mode_uses_tools_container_when_host_pack_tools_missing(self):
        def which_podman_only(command):
            return f"/bin/{command}" if command in {"podman", "skopeo"} else None

        calls = []

        def fake_run(argv, **kwargs):
            calls.append((argv, kwargs))
            if argv[:3] == ["podman", "image", "exists"]:
                return subprocess.CompletedProcess(
                    argv, 0 if argv[-1] == self.image else 1
                )
            return subprocess.CompletedProcess(argv, 0)

        with patch.object(iso.shutil, "which", side_effect=which_podman_only), \
                patch.object(iso.subprocess, "run", side_effect=fake_run):
            result = iso.build_iso(
                self.image, self.output, label="TEST-LIVE",
                compression_level=9, workdir=self.workdir, tools="auto",
            )
        self.assertEqual(result, self.output)
        self.assertEqual(calls[0][0], ["podman", "image", "exists", "--", self.image])
        self.assertEqual(calls[1][0], ["podman", "image", "exists", "--", iso.DEFAULT_TOOLS_IMAGE])
        self.assertEqual(calls[2][0][:4], ["podman", "build", "-t", iso.DEFAULT_TOOLS_IMAGE])
        self.assertIn(b"xorriso", calls[2][1]["input"])
        self.assertEqual(calls[3][0][0], "/bin/skopeo")
        run_cmd = calls[4][0]
        self.assertEqual(run_cmd[:5], ["podman", "run", "--rm", "--security-opt", "label=disable"])
        self.assertIn(f"type=image,src={self.image},dst=/mnt/root", run_cmd)
        self.assertIn("--in-container", run_cmd)
        self.assertIn(iso.DEFAULT_TOOLS_IMAGE, run_cmd)

    def test_pulls_remote_image_when_missing_locally(self):
        calls = []

        def fake_run(argv, **kwargs):
            calls.append(argv)
            if argv[:3] == ["podman", "image", "exists"]:
                return subprocess.CompletedProcess(argv, 1)
            return subprocess.CompletedProcess(argv, 0)

        with patch.object(iso.subprocess, "run", side_effect=fake_run):
            iso.ensure_source_image("ghcr.io/projectsolstice/mercury:latest")
        self.assertEqual(calls, [
            ["podman", "image", "exists", "--", "ghcr.io/projectsolstice/mercury:latest"],
            ["podman", "pull", "--", "ghcr.io/projectsolstice/mercury:latest"],
        ])


if __name__ == "__main__":
    unittest.main()
