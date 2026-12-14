"""Unit tests for the pure-Python UKI PE section reader."""
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest

from scripts import uki_pe

ROOT = Path(__file__).resolve().parents[1]


def build_pe(sections: list[tuple[str, bytes, int | None]]) -> bytes:
    """Build a minimal valid PE32+ image with the given (name, data, padded_size) sections."""
    pe_offset = 0x80
    opt_size = 0x10
    hdrs_offset = pe_offset + 24 + opt_size
    data_offset = (hdrs_offset + len(sections) * 40 + 0x1FF) & ~0x1FF

    buf = bytearray(data_offset)
    buf[0:2] = b"MZ"
    struct.pack_into("<I", buf, 0x3C, pe_offset)
    buf[pe_offset:pe_offset + 4] = b"PE\0\0"
    struct.pack_into("<HHIIIHH", buf, pe_offset + 4, 0x8664, len(sections), 0, 0, 0, opt_size, 0)

    cursor = data_offset
    for idx, (name, payload, padded) in enumerate(sections):
        raw_size = padded if padded is not None else ((len(payload) + 0x1FF) & ~0x1FF or 0x200)
        hdr_pos = hdrs_offset + idx * 40
        buf[hdr_pos:hdr_pos + 8] = name.encode("ascii").ljust(8, b"\0")[:8]
        struct.pack_into("<IIII", buf, hdr_pos + 8, len(payload), 0x1000 * (idx + 1), raw_size, cursor)
        buf.extend(payload.ljust(raw_size, b"\0"))
        cursor += raw_size
    return bytes(buf)


class UkiPeTests(unittest.TestCase):
    def test_extract_sections_respects_virtual_size(self):
        with tempfile.TemporaryDirectory() as tmp:
            uki = Path(tmp) / "mercury.efi"
            uki.write_bytes(build_pe([
                (".linux", b"LINUX-KERNEL-BYTES", 512),
                (".initrd", b"\x28\xb5\x2f\xfdinitrd-data", 512),
                (".cmdline", b"quiet splash composefs.digest=v1-sha512-12:abcd\0", 512),
            ]))
            self.assertEqual(uki_pe.extract_section(uki, ".linux"), b"LINUX-KERNEL-BYTES")
            self.assertEqual(uki_pe.extract_section(uki, ".initrd"), b"\x28\xb5\x2f\xfdinitrd-data")
            self.assertEqual(uki_pe.read_cmdline(uki), "quiet splash composefs.digest=v1-sha512-12:abcd")

            out = Path(tmp) / "vmlinuz"
            res = subprocess.run([sys.executable, "-I", str(ROOT / "scripts/uki_pe.py"),
                                  str(uki), ".linux", str(out)], capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertEqual(out.read_bytes(), b"LINUX-KERNEL-BYTES")

            res = subprocess.run([sys.executable, "-I", str(ROOT / "scripts/uki_pe.py"),
                                  str(uki), ".cmdline", "--text"], capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertEqual(res.stdout.strip(), "quiet splash composefs.digest=v1-sha512-12:abcd")

    def test_rejects_non_pe_and_missing_section(self):
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "bad.efi"
            bad.write_bytes(b"not a pe file")
            with self.assertRaisesRegex(ValueError, "missing MZ"):
                uki_pe.read_pe_sections(bad)

            uki = Path(tmp) / "empty.efi"
            uki.write_bytes(build_pe([(".linux", b"k", 512)]))
            with self.assertRaises(KeyError):
                uki_pe.extract_section(uki, ".cmdline")

    def test_build_iso_extracts_kernel_and_initrd_from_uki(self):
        from scripts import build_iso as iso
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "root"
            scratch = Path(tmp) / "scratch"
            uki = root / "boot/EFI/Linux/6.19.0.efi"
            uki.parent.mkdir(parents=True)
            scratch.mkdir()
            uki.write_bytes(build_pe([
                (".linux", b"KERNEL", 512),
                (".initrd", b"INITRD", 512),
            ]))
            files = iso.kernel_files(root, scratch)
            self.assertEqual(files["EFI/mercury/vmlinuz"].read_bytes(), b"KERNEL")
            self.assertEqual(files["EFI/mercury/initramfs.img"].read_bytes(), b"INITRD")
