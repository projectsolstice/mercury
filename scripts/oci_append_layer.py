#!/usr/bin/env python3
"""Append one additive layer to a single-image OCI layout and merge ownership TSVs."""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import os
import re
import sys
import tarfile
import tempfile
from pathlib import Path
from typing import Any, NoReturn

LAYER_MEDIA_TYPE = "application/vnd.oci.image.layer.v1.tar"


def _fail(message: str) -> NoReturn:
    raise ValueError(message)


def _blob(layout: Path, digest: str) -> Path:
    if not isinstance(digest, str) or not re.fullmatch(r"sha256:[0-9a-f]{64}", digest):
        _fail(f"invalid blob digest: {digest!r}")
    return layout / "blobs/sha256" / digest.removeprefix("sha256:")


def _copy_layer(source: Path, output: Path, expected: str | None = None) -> str:
    """Hash the bytes as they are copied and publish only a verified blob."""
    blobs = output / "blobs/sha256"
    digest = hashlib.sha256()
    with tempfile.TemporaryDirectory(dir=blobs) as scratch:
        staged = Path(scratch) / "layer"
        with source.open("rb") as src, staged.open("wb") as dst:
            while block := src.read(1024 * 1024):
                digest.update(block)
                dst.write(block)
        actual = "sha256:" + digest.hexdigest()
        if expected is not None and actual != expected:
            _fail(f"base layer does not match its digest: {expected}")
        staged.replace(_blob(output, actual))
    return actual


def _read_blob(layout: Path, descriptor: dict[str, Any]) -> dict[str, Any]:
    data = _blob(layout, descriptor.get("digest")).read_bytes()
    if hashlib.sha256(data).hexdigest() != descriptor["digest"].removeprefix("sha256:"):
        _fail(f"blob does not match its digest: {descriptor['digest']}")
    value = json.loads(data)
    if not isinstance(value, dict):
        _fail(f"blob is not a JSON object: {descriptor['digest']}")
    return value


def _write_blob(output: Path, data: bytes, media_type: str) -> dict[str, Any]:
    digest = hashlib.sha256(data).hexdigest()
    (output / "blobs/sha256" / digest).write_bytes(data)
    return {"mediaType": media_type, "digest": "sha256:" + digest, "size": len(data)}


def read_manifest(path: Path) -> dict[str, tuple[str, str]]:
    entries: dict[str, tuple[str, str]] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line or line.startswith("#"):
            continue
        rel, comp, interval = line.split("\t", 2)
        entries[rel] = (comp, interval)
    return entries


def merge_manifests(
    base_path: Path,
    upper_path: Path,
    out_path: Path,
    require_base_paths: list[str] = (),
) -> None:
    entries = read_manifest(base_path)
    missing = [p for p in require_base_paths if p not in entries]
    if missing:
        _fail(f"required base paths missing: {', '.join(missing)}")
    entries.update(read_manifest(upper_path))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    lines = ["# path\tcomponent\tinterval\n"]
    lines.extend(f"{p}\t{c}\t{i}\n" for p, (c, i) in sorted(entries.items()))
    out_path.write_text("".join(lines), encoding="utf-8")


def check_upper_tree(upper: Path, allow_prefixes: list[str]) -> None:
    prefixes = [p.rstrip("/") for p in allow_prefixes]
    for root, dirs, files in os.walk(upper):
        for name in (*dirs, *files):
            if ".wh." in name:
                _fail(f"overlay contains whiteout: {name}")
        for name in files:
            rel = "/" + (Path(root) / name).relative_to(upper).as_posix()
            if prefixes and not any(rel == p or rel.startswith(p + "/") for p in prefixes):
                _fail(f"overlay path outside allowed prefixes: {rel}")


def append_layer(base: Path, layer_tar: Path, output: Path, comment: str) -> dict[str, Any]:
    index = json.loads((base / "index.json").read_text(encoding="utf-8"))
    manifests = index.get("manifests")
    if not isinstance(manifests, list) or len(manifests) != 1:
        _fail("base layout must contain exactly one image manifest")
    manifest = _read_blob(base, manifests[0])
    config = _read_blob(base, manifest["config"])
    layers = manifest.get("layers")
    diff_ids = config.get("rootfs", {}).get("diff_ids")
    if not isinstance(layers, list) or not layers or not isinstance(diff_ids, list) or len(diff_ids) != len(layers):
        _fail("base image has inconsistent layers and diff IDs")
    if any(layer.get("mediaType") != LAYER_MEDIA_TYPE for layer in layers):
        _fail("base image layers must be uncompressed OCI tars")

    (output / "blobs/sha256").mkdir(parents=True, exist_ok=True)
    for layer in layers:
        _copy_layer(_blob(base, layer["digest"]), output, layer["digest"])

    layer_digest = _copy_layer(layer_tar, output)
    new_layer = {
        "mediaType": LAYER_MEDIA_TYPE,
        "digest": layer_digest,
        "size": _blob(output, layer_digest).stat().st_size,
    }

    new_config = copy.deepcopy(config)
    new_config["rootfs"]["diff_ids"] = diff_ids + [layer_digest]
    new_config["history"] = list(config.get("history", [])) + [{"comment": comment}]
    config_desc = _write_blob(output, json.dumps(new_config).encode(), manifest["config"]["mediaType"])

    new_manifest = copy.deepcopy(manifest)
    new_manifest["layers"] = layers + [new_layer]
    new_manifest["config"] = config_desc
    descriptor = _write_blob(output, json.dumps(new_manifest).encode(), manifests[0]["mediaType"])
    for key in ("platform", "annotations"):
        if key in manifests[0]:
            descriptor[key] = copy.deepcopy(manifests[0][key])

    new_index = copy.deepcopy(index)
    new_index["manifests"] = [descriptor]
    (output / "index.json").write_text(json.dumps(new_index), encoding="utf-8")
    (output / "oci-layout").write_text(json.dumps({"imageLayoutVersion": "1.0.0"}), encoding="utf-8")
    return descriptor


def build_layer_tar(upper: Path, destination: Path) -> None:
    from oci_builder.layer_builder import create_layer  # staged by components/oci-builder.bst

    with tarfile.open(destination, mode="w:") as archive:
        create_layer(archive, str(upper), [])


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", type=Path, required=True)
    parser.add_argument("--upper", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--comment", required=True)
    parser.add_argument("--allow-prefix", action="append", default=[])
    parser.add_argument("--require-base-path", action="append", default=[])
    parser.add_argument("--base-manifest", type=Path)
    parser.add_argument("--upper-manifest", type=Path)
    parser.add_argument("--manifest-out", type=Path)
    args = parser.parse_args()
    try:
        check_upper_tree(args.upper, args.allow_prefix)
        args.output.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=args.output) as scratch:
            layer = Path(scratch) / "layer.tar"
            build_layer_tar(args.upper, layer)
            append_layer(args.base, layer, args.output, args.comment)
        if args.manifest_out:
            merge_manifests(args.base_manifest, args.upper_manifest, args.manifest_out, args.require_base_path)
    except (OSError, ValueError, KeyError) as error:
        print(f"oci append layer: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
