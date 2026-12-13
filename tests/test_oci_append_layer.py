"""Thin boot-layer OCI assembly and ownership TSV tests."""
from __future__ import annotations

import hashlib
import io
import json
import os
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path

from scripts import oci_append_layer as append

ROOT = Path(__file__).resolve().parents[1]


def _tar_bytes(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:") as tar:
        for name, data in files.items():
            info = tarfile.TarInfo(name=name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return buf.getvalue()


def _make_layout(path: Path, layers: list[bytes]) -> Path:
    blobs = path / "blobs/sha256"
    blobs.mkdir(parents=True, exist_ok=True)
    descs, diff_ids = [], []
    for raw in layers:
        dig = hashlib.sha256(raw).hexdigest()
        (blobs / dig).write_bytes(raw)
        descs.append({"mediaType": append.LAYER_MEDIA_TYPE, "digest": f"sha256:{dig}", "size": len(raw)})
        diff_ids.append(f"sha256:{dig}")
    cfg = json.dumps({"architecture": "amd64", "os": "linux", "rootfs": {"type": "layers", "diff_ids": diff_ids},
                      "history": [{"comment": "base"}]}).encode()
    cfg_dig = hashlib.sha256(cfg).hexdigest()
    (blobs / cfg_dig).write_bytes(cfg)
    mf = json.dumps({"schemaVersion": 2, "mediaType": "application/vnd.oci.image.manifest.v1+json",
                     "config": {"mediaType": "application/vnd.oci.image.config.v1+json", "digest": f"sha256:{cfg_dig}", "size": len(cfg)},
                     "layers": descs}).encode()
    mf_dig = hashlib.sha256(mf).hexdigest()
    (blobs / mf_dig).write_bytes(mf)
    entry = {"mediaType": "application/vnd.oci.image.manifest.v1+json", "digest": f"sha256:{mf_dig}", "size": len(mf),
             "platform": {"os": "linux", "architecture": "amd64"}, "annotations": {"org.opencontainers.image.ref.name": "mercury:latest"}}
    (path / "index.json").write_text(json.dumps({"schemaVersion": 2, "manifests": [entry]}))
    (path / "oci-layout").write_text(json.dumps({"imageLayoutVersion": "1.0.0"}))
    return path


def _read_blob(layout: Path, desc: dict) -> dict:
    return json.loads((layout / "blobs/sha256" / desc["digest"].split(":")[1]).read_bytes())


class AppendLayerTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.tmp = Path(self.temporary.name)
        self.base = _make_layout(self.tmp / "base", [_tar_bytes({"usr/bin/tool": b"x"})])
        self.layer = self.tmp / "boot.tar"
        self.layer.write_bytes(_tar_bytes({"usr/lib/modules/6.1/vmlinuz": b"kernel"}))
        self.output = self.tmp / "final"

    def tearDown(self):
        self.temporary.cleanup()

    def test_appends_layer_diff_id_and_history(self):
        desc = append.append_layer(self.base, self.layer, self.output, "Boot layer")
        base_entry = json.loads((self.base / "index.json").read_text())["manifests"][0]
        base_mf = _read_blob(self.base, base_entry)
        base_cfg = _read_blob(self.base, base_mf["config"])
        mf = _read_blob(self.output, desc)
        cfg = _read_blob(self.output, mf["config"])
        digest = "sha256:" + hashlib.sha256(self.layer.read_bytes()).hexdigest()

        for layer in mf["layers"]:
            blob = self.output / "blobs/sha256" / layer["digest"].split(":")[1]
            self.assertEqual(blob.stat().st_size, layer["size"])
            self.assertEqual("sha256:" + hashlib.sha256(blob.read_bytes()).hexdigest(), layer["digest"])
        self.assertEqual(mf["layers"][:-1], base_mf["layers"])
        self.assertEqual(mf["layers"][-1]["digest"], digest)
        self.assertEqual(cfg["rootfs"]["diff_ids"], base_cfg["rootfs"]["diff_ids"] + [digest])
        self.assertEqual(cfg["history"], base_cfg["history"] + [{"comment": "Boot layer"}])
        self.assertEqual(desc["annotations"], base_entry["annotations"])

    def test_rejects_bad_base_layouts(self):
        index = json.loads((self.base / "index.json").read_text())
        index["manifests"] *= 2
        (self.base / "index.json").write_text(json.dumps(index))
        with self.assertRaisesRegex(ValueError, "exactly one image manifest"):
            append.append_layer(self.base, self.layer, self.output, "Boot layer")

    def test_rejects_corrupt_and_compressed_base_layer(self):
        base_mf = _read_blob(self.base, json.loads((self.base / "index.json").read_text())["manifests"][0])
        blob = self.base / "blobs/sha256" / base_mf["layers"][0]["digest"].split(":")[1]
        blob.write_bytes(blob.read_bytes() + b"\0")
        with self.assertRaisesRegex(ValueError, "does not match its digest"):
            append.append_layer(self.base, self.layer, self.output, "Boot layer")

        self.assertEqual(list((self.output / "blobs/sha256").iterdir()), [])
        self.assertFalse((self.output / "index.json").exists())

    def test_multi_block_layer_copy(self):
        data = b"large layer" * 200000
        self.layer.write_bytes(data)
        desc = append.append_layer(self.base, self.layer, self.output, "Boot layer")
        layer = _read_blob(self.output, desc)["layers"][-1]
        self.assertEqual(layer["size"], len(data))
        self.assertEqual(layer["digest"], "sha256:" + hashlib.sha256(data).hexdigest())
        self.assertEqual(append._blob(self.output, layer["digest"]).read_bytes(), data)

    def test_upper_tree_checks_and_manifest_merge(self):
        upper = self.tmp / "upper"
        (upper / "usr/lib/modules/6.1").mkdir(parents=True)
        (upper / "usr/lib/modules/6.1/vmlinuz").write_bytes(b"k")
        append.check_upper_tree(upper, ["/usr/lib/modules"])

        (upper / "etc").mkdir()
        (upper / "etc/bad").write_bytes(b"x")
        with self.assertRaisesRegex(ValueError, "outside allowed prefixes"):
            append.check_upper_tree(upper, ["/usr/lib/modules"])
        (upper / "etc/bad").unlink()

        (upper / "usr/lib/modules/.wh.old").write_bytes(b"")
        with self.assertRaisesRegex(ValueError, "whiteout"):
            append.check_upper_tree(upper, ["/usr/lib/modules"])

        base_m, upper_m, out_m = self.tmp / "base.tsv", self.tmp / "upper.tsv", self.tmp / "out.tsv"
        base_m.write_text("# header\n/usr/bin/tool\tbase.bst\tmonthly\n")
        upper_m.write_text("# header\n/usr/lib/modules/6.1/vmlinuz\tkernel.bst\tweekly\n")
        append.merge_manifests(base_m, upper_m, out_m, ["/usr/bin/tool"])
        merged = append.read_manifest(out_m)
        self.assertEqual(merged["/usr/bin/tool"], ("base.bst", "monthly"))
        self.assertEqual(merged["/usr/lib/modules/6.1/vmlinuz"], ("kernel.bst", "weekly"))
        with self.assertRaisesRegex(ValueError, "required base paths missing"):
            append.merge_manifests(base_m, upper_m, out_m, ["/usr/bin/missing"])


def _staged_oci_builder():
    for candidate in sorted((ROOT / ".bst/staged-junctions/freedesktop-sdk.bst").glob("*/files/oci")):
        if (candidate / "oci_builder/layer_builder.py").is_file():
            return candidate
    return None


@unittest.skipUnless(_staged_oci_builder(), "freedesktop-sdk junction is not staged")
class RealLayerWriterTests(unittest.TestCase):
    def test_layer_has_no_whiteouts_and_keeps_every_file(self):
        sys.dont_write_bytecode = True
        sys.path.insert(0, str(_staged_oci_builder()))
        with tempfile.TemporaryDirectory() as temporary:
            tmp = Path(temporary)
            upper = tmp / "upper/usr/lib/modules/6.1"
            upper.mkdir(parents=True)
            (upper / "vmlinuz").write_bytes(b"kernel")
            os.symlink("vmlinuz", upper / "link")
            layer = tmp / "layer.tar"
            append.build_layer_tar(tmp / "upper", layer)
            with tarfile.open(layer) as archive:
                names = [member.name for member in archive]
            self.assertFalse([name for name in names if ".wh." in name])
            self.assertIn("usr/lib/modules/6.1/vmlinuz", names)
            self.assertIn("usr/lib/modules/6.1/link", names)


if __name__ == "__main__":
    unittest.main()
