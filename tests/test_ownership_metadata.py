#!/usr/bin/env python3
"""Offline safety tests for ownership sidecar metadata."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from scripts import ownership_metadata as metadata
from tests.oci_fixtures import finalize_fixture, unlabeled_snapshot, write_layout

ROOT = Path(__file__).resolve().parents[1]


class OwnershipMetadataTests(unittest.TestCase):
    def make_root(self, directory: Path) -> Path:
        root = directory / "root"
        (root / "usr/lib").mkdir(parents=True)
        (root / "usr/bin").mkdir()
        (root / "usr/lib/os-release").write_text("VERSION_ID=0\nIMAGE_VERSION=0\nNAME=Mercury\n")
        executable = root / "usr/bin/tool"
        executable.write_text("tool\n")
        executable.chmod(0o755)
        os.symlink("tool", root / "usr/bin/link")
        os.link(executable, root / "usr/bin/tool-alias")
        return root

    def basis(self, root: Path, destination: Path) -> Path:
        structure = metadata._structure(root)
        entries = []
        for path, file_type in structure.items():
            if file_type in ("file", "symlink"):
                entries.append({
                    "path": "/" + path,
                    "component": "mercury/tool.bst",
                    "producer": "mercury:mercury/tool.bst",
                    "interval": "weekly",
                })
        destination.write_text(json.dumps({
            "schema": 3,
            "layer_artifact": "mercury/oci-layers-mercury/fixture",
            "structure": structure,
            "entries": entries,
        }))
        return destination

    def test_finalize_and_exact_export(self):
        with tempfile.TemporaryDirectory() as temporary:
            tmp = Path(temporary)
            root = self.make_root(tmp)
            basis = self.basis(root, tmp / "basis.json")
            sidecar = tmp / "sidecar.json"
            metadata.verify_basis(root, basis)
            finalize_fixture(root, basis, "x86_64", sidecar)
            manifest = tmp / "manifest.tsv"
            metadata.validate_exported(root, sidecar, "x86_64", manifest)
            release = root / "usr/lib/os-release"
            release_mtime = os.stat(release).st_mtime_ns
            release.write_text("VERSION_ID=20260101\nIMAGE_VERSION=20260101\nNAME=Mercury\n")
            os.utime(release, ns=(release_mtime, release_mtime))
            with self.assertRaisesRegex(ValueError, "unexplained changes"):
                metadata.validate_exported(root, sidecar, "x86_64", manifest)
            release.write_text("VERSION_ID=0\nIMAGE_VERSION=0\nNAME=Mercury\n")
            os.utime(release, ns=(release_mtime, release_mtime))
            metadata.validate_exported(root, sidecar, "x86_64", manifest)
            self.assertIn("/usr/bin/tool\tmercury/tool.bst\tweekly", manifest.read_text())

    def test_oci_finalization_and_immutable_image_rebinding(self):
        with tempfile.TemporaryDirectory() as temporary:
            tmp = Path(temporary)
            root = self.make_root(tmp)
            basis = self.basis(root, tmp / "basis.json")
            layout = tmp / "layout"
            layer = tmp / "layer.tar"
            with tarfile.open(layer, "w", format=tarfile.GNU_FORMAT) as archive:
                for child in sorted(root.iterdir()):
                    archive.add(child, arcname=child.name, recursive=True)
            manifest_digest = write_layout(layout, [layer.read_bytes()])

            source_sidecar = tmp / "source.json"
            metadata.finalize_oci(layout, root, basis, "amd64", source_sidecar)
            source = json.loads(source_sidecar.read_text())
            self.assertEqual(source["binding"], "oci-layout")
            self.assertEqual(source["oci_manifest_digest"], manifest_digest)

            exported = tmp / "exported"
            exported.mkdir()
            with tarfile.open(layer) as archive:
                archive.extractall(exported, filter="data")
            link_mtime = source["snapshot"]["usr/bin/link"]["mtime_ns"]
            os.utime(exported / "usr/bin/link", ns=(link_mtime, link_mtime), follow_symlinks=False)
            release = exported / "usr/lib/os-release"
            release_mtime = os.stat(release).st_mtime_ns
            release.write_text("VERSION_ID=20260101\nIMAGE_VERSION=20260101\nNAME=Mercury\n")
            os.utime(release, ns=(release_mtime, release_mtime))
            rebound = tmp / "rebound.json"
            manifest_tsv = tmp / "manifest.tsv"
            image_id = "a" * 64
            metadata.rebind_exported(exported, source_sidecar, image_id, "amd64", rebound, manifest_tsv)
            final = json.loads(rebound.read_text())
            self.assertEqual(final["binding"], "final-image")
            self.assertEqual(final["image_id"], image_id)
            metadata.validate_exported(exported, rebound, "amd64", manifest_tsv)
            (exported / "usr/bin/tool").write_text("tampered")
            with self.assertRaisesRegex(ValueError, "unexplained changes"):
                metadata.validate_exported(exported, rebound, None, None)

    def test_export_accepts_only_inherited_host_labels(self):
        with tempfile.TemporaryDirectory() as directory:
            tmp = Path(directory)
            root = self.make_root(tmp)
            source, output = tmp / "source.json", tmp / "bound.json"
            with mock.patch.object(metadata, "snapshot", unlabeled_snapshot):
                finalize_fixture(root, self.basis(root, tmp / "basis.json"), "amd64", source)
            label = {"security.selinux": "host"}
            with mock.patch.object(metadata, "_xattrs", return_value=label):
                metadata.rebind_exported(root, source, "a" * 64, "amd64", output, None)
                metadata.validate_exported(root, output, "amd64", None)
            for extra in ({"security.selinux": "other"}, {"security.capability": "changed"}):
                def attrs(path, info):
                    return label if path == root else {**label, **extra}
                with mock.patch.object(metadata, "_xattrs", attrs), self.assertRaises(ValueError):
                    metadata.rebind_exported(root, source, "a" * 64, "amd64", output, None)

    def test_chunkify_rejects_tsv_corruption_and_freezes_validated_bytes(self):
        with tempfile.TemporaryDirectory() as temporary:
            tmp = Path(temporary)
            root = self.make_root(tmp)
            sidecar, manifest, frozen = tmp / "final.json", tmp / "manifest.tsv", tmp / "frozen.tsv"
            finalize_fixture(root, self.basis(root, tmp / "basis.json"), "amd64", sidecar)
            state = json.loads(sidecar.read_text())
            state.update(binding="final-image", image_id="a" * 64)
            sidecar.write_text(json.dumps(state))
            metadata.validate_exported(root, sidecar, None, manifest)
            original = manifest.read_bytes()
            for data in (b"", original[:40], original.replace(b"weekly", b"monthly")):
                manifest.write_bytes(data)
                with self.assertRaisesRegex(ValueError, "TSV does not match"):
                    metadata.prepare_chunkify_manifest(sidecar, "a" * 64, manifest, frozen)
                self.assertFalse(frozen.exists())
            manifest.write_bytes(original)
            with self.assertRaisesRegex(ValueError, "not bound"):
                metadata.prepare_chunkify_manifest(sidecar, "b" * 64, manifest, frozen)
            metadata.prepare_chunkify_manifest(sidecar, "a" * 64, manifest, frozen)
            manifest.write_bytes(b"changed after validation")
            self.assertEqual(frozen.read_bytes(), original)

    def test_no_fixture_only_cli_command(self):
        result = subprocess.run([sys.executable, ROOT / "scripts/ownership_metadata.py", "finalize"],
                                text=True, capture_output=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("invalid choice", result.stderr)

    def test_rejects_mismatch_arch_drift_and_hardlink_conflict(self):
        with tempfile.TemporaryDirectory() as temporary:
            tmp = Path(temporary)
            root = self.make_root(tmp)
            basis = self.basis(root, tmp / "basis.json")
            sidecar = tmp / "sidecar.json"
            finalize_fixture(root, basis, "x86_64", sidecar)
            with self.assertRaisesRegex(ValueError, "architecture"):
                metadata.validate_exported(root, sidecar, "amd64", None)
            final = json.loads(sidecar.read_text())
            for entry in final["entries"]:
                if entry["path"] == "/usr/bin/tool-alias":
                    entry["component"] = "other.bst"
            sidecar.write_text(json.dumps(final))
            with self.assertRaisesRegex(ValueError, "conflicting hardlink"):
                metadata.validate_exported(root, sidecar, None, None)
            (root / "usr/bin/unexpected").write_text("drift")
            with self.assertRaisesRegex(ValueError, "unexplained changes"):
                metadata.validate_exported(root, sidecar, None, None)

    def test_symlink_is_not_followed_and_basis_checks_structure_not_bytes(self):
        with tempfile.TemporaryDirectory() as temporary:
            tmp = Path(temporary)
            root = self.make_root(tmp)
            outside = tmp / "outside"
            outside.write_text("outside")
            os.symlink(outside, root / "usr/bin/outside")
            tree = metadata.snapshot(root)
            self.assertEqual(tree["usr/bin/outside"]["type"], "symlink")
            self.assertNotIn("outside", tree)
            basis = self.basis(root, tmp / "basis.json")

            # Ownership remains valid if a cache-equivalent artifact realization
            # differs only in bytes; finalization binds those exact bytes later.
            (root / "usr/bin/tool").write_text("different realization")
            metadata.verify_basis(root, basis)
            (root / "usr/bin/tool").unlink()
            (root / "usr/bin/tool").mkdir()
            with self.assertRaisesRegex(ValueError, "structure"):
                metadata.verify_basis(root, basis)

    def test_snapshot_records_xattrs_and_export_rejects_xattr_drift(self):
        with tempfile.TemporaryDirectory() as temporary:
            tmp = Path(temporary)
            root = self.make_root(tmp)
            tool = root / "usr/bin/tool"
            try:
                os.setxattr(tool, "user.mercury-test", b"one")
            except OSError as error:
                self.skipTest(f"test filesystem does not support user xattrs: {error}")
            basis = self.basis(root, tmp / "basis.json")
            sidecar = tmp / "sidecar.json"
            finalize_fixture(root, basis, "x86_64", sidecar)
            final = json.loads(sidecar.read_text())
            self.assertIn("user.mercury-test", final["snapshot"]["usr/bin/tool"]["xattrs"])
            os.setxattr(tool, "user.mercury-test", b"two")
            with self.assertRaisesRegex(ValueError, "unexplained changes"):
                metadata.validate_exported(root, sidecar, None, None)


if __name__ == "__main__":
    unittest.main()
