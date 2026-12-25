"""Unit tests for scripts/abi_smoke_test.py."""

from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import abi_smoke_test as abi  # noqa: E402


class TestAbiSmoke(unittest.TestCase):
    def test_version_parsing_and_glibc_comparison(self):
        self.assertEqual(abi.parse_version("2.42"), (2, 42, 0))
        self.assertEqual(abi.parse_version("2.42-51"), (2, 42, 0))
        self.assertEqual(
            abi.max_glibc_version_from_text("GLIBC_2.2.5\nGLIBC_2.38\nGLIBC_2.41\n"),
            (2, 41, 0),
        )
        self.assertEqual(abi.check_glibc_compatibility((2, 40, 0), (2, 42, 0), (2, 38, 0)), [])
        self.assertEqual(abi.check_glibc_compatibility((2, 42, 0), (2, 42, 0), (2, 42, 0)), [])

        errs = abi.check_glibc_compatibility((2, 43, 0), (2, 42, 0), (2, 40, 0))
        self.assertEqual(len(errs), 1)
        self.assertIn("2.43 > nixpkgs-unstable glibc 2.42", errs[0])

    def test_symbolic_and_llvm_visibility_detection(self):
        self.assertTrue(abi.has_symbolic_binding(" 0x0000000000000010 (SYMBOLIC) 0x0\n"))
        self.assertTrue(abi.has_symbolic_binding(" 0x000000000000001e (FLAGS) SYMBOLIC BIND_NOW\n"))
        self.assertFalse(abi.has_symbolic_binding(" 0x000000000000001e (FLAGS) BIND_NOW\n"))

        clean_dynsym = (
            "   1: 0000000000000000     0 FUNC    GLOBAL DEFAULT  UND LLVMContextCreate\n"
            "   2: 0000000000001000    32 FUNC    LOCAL  HIDDEN    12 LLVMContextCreate\n"
            "   3: 0000000000002000    32 FUNC    GLOBAL DEFAULT   12 vk_icdGetInstanceProcAddr\n"
        )
        self.assertEqual(abi.exported_llvm_symbols(clean_dynsym), [])

        leaked_dynsym = (
            "   1: 0000000000001000    32 FUNC    GLOBAL DEFAULT   12 LLVMContextCreate\n"
            "   2: 0000000000002000    32 FUNC    WEAK   DEFAULT   12 _ZN4llvm5ValueD1Ev\n"
        )
        self.assertEqual(
            abi.exported_llvm_symbols(leaked_dynsym),
            ["LLVMContextCreate", "_ZN4llvm5ValueD1Ev"],
        )

    def test_end_to_end_mock_rootfs_with_local_catalog(self):
        if shutil.which("zstd") is None:
            self.skipTest("zstd not installed")

        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "rootfs"
            libdir = root / "usr/lib/x86_64-linux-gnu"
            gl_lib = libdir / "GL/default/lib"
            icd_dir = libdir / "GL/default/share/vulkan/icd.d"
            gl_lib.mkdir(parents=True)
            icd_dir.mkdir(parents=True)

            (libdir / "libc.so.6").write_bytes(b"\x7fELF...GLIBC_2.38\x00GLIBC_2.40\x00")
            (libdir / "libvulkan.so.1").write_bytes(b"\x7fELF...GLIBC_2.34\x00")
            (gl_lib / "libEGL.so.1").write_bytes(b"\x7fELF...GLIBC_2.34\x00")
            (gl_lib / "libGL.so.1").write_bytes(b"\x7fELF...GLIBC_2.34\x00")
            (gl_lib / "libvulkan_lvp.so").write_bytes(b"\x7fELF...GLIBC_2.38\x00")
            (icd_dir / "lvp_icd.x86_64.json").write_text(
                json.dumps(
                    {
                        "file_format_version": "1.0.0",
                        "ICD": {
                            "api_version": "1.4.305",
                            "library_path": "../../../lib/libvulkan_lvp.so",
                        },
                    }
                ),
                encoding="utf-8",
            )

            icds = abi.discover_vulkan_icds(root)
            self.assertEqual(len(icds), 1)
            self.assertEqual(icds[0][1].name, "libvulkan_lvp.so")

            def write_catalog(glibc_ver: str) -> Path:
                cat_path = Path(td) / f"catalog-{glibc_ver}.json.zst"
                raw = json.dumps({"glibc": {"version": glibc_ver, "paths": []}}).encode()
                res = subprocess.run(["zstd", "-q", "-c"], input=raw, capture_output=True, check=True)
                cat_path.write_bytes(res.stdout)
                return cat_path

            # Patch check_mesa_llvm_isolation since our fixture isn't a real ELF for readelf.
            orig_check = abi.check_mesa_llvm_isolation
            abi.check_mesa_llvm_isolation = lambda _p: (True, "mocked -Bsymbolic")
            try:
                ok_cat = write_catalog("2.42")
                self.assertEqual(
                    abi.run_abi_smoke(root, check_nixpkgs=True, catalog_url=str(ok_cat)),
                    0,
                )
                old_cat = write_catalog("2.39")
                self.assertEqual(
                    abi.run_abi_smoke(root, check_nixpkgs=True, catalog_url=str(old_cat)),
                    1,
                )
            finally:
                abi.check_mesa_llvm_isolation = orig_check


if __name__ == "__main__":
    unittest.main()
