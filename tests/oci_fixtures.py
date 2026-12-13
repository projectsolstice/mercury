"""Shared OCI layouts, layer entries and ownership fixtures for offline tests."""

import hashlib
import io
import json
import os
import tarfile

from scripts import ownership_metadata as metadata

MANIFEST = "application/vnd.oci.image.manifest.v1+json"
CONFIG = "application/vnd.oci.image.config.v1+json"


def tar_bytes(entries):
    stream = io.BytesIO()
    with tarfile.open(fileobj=stream, mode="w", format=tarfile.PAX_FORMAT) as archive:
        for member, data in entries:
            archive.addfile(member, io.BytesIO(data) if member.isfile() else None)
    return stream.getvalue()


def layout_at(root, layers):
    write_layout(root, [tar_bytes(entries) for entries in layers])
    return root


def write_layout(root, tars):
    """A build-oci shaped layout: real config, platform and bootc annotation."""
    blobs = root / "blobs/sha256"
    blobs.mkdir(parents=True)

    def blob(data, media_type):
        digest = hashlib.sha256(data).hexdigest()
        (blobs / digest).write_bytes(data)
        return {"mediaType": media_type, "digest": "sha256:" + digest, "size": len(data)}

    config = {"created": "2011-11-11T11:11:11Z", "architecture": "amd64", "os": "linux",
              "config": {"Labels": {"containers.bootc": "1"}},
              "rootfs": {"type": "layers", "diff_ids": ["sha256:" + hashlib.sha256(t).hexdigest() for t in tars]},
              "history": [{"comment": "Import Bluefin layer"}]}
    manifest = {"schemaVersion": 2, "layers": [blob(t, "application/vnd.oci.image.layer.v1.tar") for t in tars],
                "config": blob(json.dumps(config).encode(), CONFIG)}
    descriptor = blob(json.dumps(manifest).encode(), MANIFEST)
    descriptor["platform"] = {"os": "linux", "architecture": "amd64"}
    descriptor["annotations"] = {"org.opencontainers.image.ref.name": "ghcr.io/projectsolstice/mercury:latest"}
    (root / "index.json").write_text(json.dumps({"schemaVersion": 2, "manifests": [descriptor]}))
    (root / "oci-layout").write_text('{"imageLayoutVersion":"1.0.0"}')
    return descriptor["digest"]


def entry(path, kind="file", data=b"data", target="", **attributes):
    member = tarfile.TarInfo(path)
    member.uid, member.gid = os.getuid(), os.getgid()
    member.mtime = 1321009871
    member.mode = 0o755 if kind == "directory" else 0o644
    member.type = {"file": tarfile.REGTYPE, "directory": tarfile.DIRTYPE,
                   "link": tarfile.LNKTYPE, "symlink": tarfile.SYMTYPE,
                   "char": tarfile.CHRTYPE, "block": tarfile.BLKTYPE}[kind]
    member.linkname = target
    member.size = len(data) if kind == "file" else 0
    for name, value in attributes.items():
        setattr(member, name, value)
    return member, data


BASE_OWNER = {"component": "mercury/tool.bst", "producer": "mercury:mercury/tool.bst", "interval": "weekly"}
BOOT_OWNER = {"component": "mercury/boot.bst", "producer": "mercury:mercury/boot.bst", "interval": "monthly"}


def base_layer():
    return [entry("usr", "directory"), entry("usr/bin", "directory"), entry("usr/bin/tool"),
            entry("usr/bin/link", "symlink", target="tool", mode=0o777), entry("usr/lib", "directory"),
            entry("usr/lib/os-release", data=b"VERSION_ID=0\nNAME=Mercury\n")]


def boot_layer():
    return [entry("usr", "directory"), entry("usr/lib", "directory"),
            entry("usr/lib/modules", "directory"), entry("usr/lib/modules/6.1", "directory"),
            entry("usr/lib/modules/6.1/vmlinuz", data=b"kernel"),
            entry("usr/lib/modules/6.1/modules.dep", data=b"dep")]


def structure(entries):
    kinds = {tarfile.DIRTYPE: "directory", tarfile.SYMTYPE: "symlink"}
    return {member.name: kinds.get(member.type, "file") for member, _ in entries}


def finalize_fixture(root, basis_path, arch, output):
    """Construct an exact snapshot for unit tests without a production CLI mode."""
    owners, _, layer_artifact, basis_digest = metadata._load_basis(basis_path)
    payload = metadata._final_payload(metadata.snapshot(root), owners, layer_artifact,
                                      basis_digest, arch, "sha256:" + "0" * 64)
    metadata._write_json(output, payload)


def unlabeled_snapshot(root):
    """snapshot() without host-assigned SELinux labels.

    Tar extraction does not restore security.selinux and SELinux hosts label
    fresh files on creation, so a tar-recorded snapshot can never carry it.
    Strip it on the filesystem side so fixtures work on SELinux hosts.
    """
    tree = _snapshot(root)
    for record in tree.values():
        record.get("xattrs", {}).pop("security.selinux", None)
    return tree


_snapshot = metadata.snapshot
