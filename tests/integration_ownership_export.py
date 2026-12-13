"""Exercise the actual export recipe as a non-root sudo caller in isolation.

Only BST checkout is replaced with a prepared OCI fixture. Podman, sudo,
filesystem permissions, image mounts and the ownership validator are real.
No host sudo configuration is changed. Requires cached bst2 and Fedora images.
"""
from __future__ import annotations

import io
import os
import shutil
import subprocess
import tarfile
import tempfile
import unittest
from pathlib import Path

from scripts import ownership_metadata as metadata
from scripts.oci_append_layer import append_layer

REPO = Path(__file__).resolve().parents[1]
# The Justfile exports the pinned image as bst2_image; BST2_IMAGE overrides it.
RUNNER = os.environ["bst2_image"]


class ExportPrivilegeTests(unittest.TestCase):
    def test_nonroot_export_hashes_private_files_and_returns_owned_outputs(self):
        with tempfile.TemporaryDirectory(prefix="mercury-export-fixture-") as directory:
            tmp = Path(directory)
            layout = tmp / "layout"
            subprocess.run(["podman", "save", "--uncompressed", "--format", "oci-dir", "-o", str(tmp / "base"),
                            os.environ.get("EXPORT_FIXTURE_IMAGE", "quay.io/fedora/fedora:42")], check=True)
            layer = tmp / "fixture.tar"
            with tarfile.open(layer, "w") as archive:
                for name, data, mode in [("usr", None, 0o755), ("usr/lib", None, 0o755),
                                         ("root", None, 0o700),
                                         ("root/ownership-private", b"must be hashed with privilege\n", 0o600),
                                         ("usr/lib/os-release", b"NAME=Fixture\nVERSION_ID=0\nIMAGE_VERSION=0\n", 0o644)]:
                    entry = tarfile.TarInfo(name)
                    entry.mode, entry.uid, entry.gid, entry.mtime = mode, 0, 0, 1321009871
                    entry.type = tarfile.DIRTYPE if data is None else tarfile.REGTYPE
                    entry.size = len(data) if data is not None else 0
                    archive.addfile(entry, io.BytesIO(data) if data is not None else None)
            append_layer(tmp / "base", layer, layout, "ownership privilege fixture")
            tree, manifest_digest = metadata.oci_snapshot(layout)
            owners = {name: {"component": "fixture.bst", "producer": "fixture:fixture.bst", "interval": "monthly"}
                      for name, record in tree.items() if record["type"] in ("file", "symlink")}
            payload = metadata._final_payload(tree, owners, "fixture/layer/key", "0" * 64, "amd64", manifest_digest)
            payload["os_release_lines"] = ["NAME=Fixture\n", "VERSION_ID=0\n", "IMAGE_VERSION=0\n"]
            metadata._write_json(layout / ".mercury/ownership-final.json", payload)

            shutil.copy2(REPO / "Justfile", tmp / "Justfile")
            # Use the explicit runner seam; do not rewrite the Justfile wrapper.
            (tmp / "bst-checkout").write_text('''#!/usr/bin/env bash
set -euo pipefail
[[ "$#" = 5 && "$1" = artifact && "$2" = checkout && "$3" = oci/mercury.bst && "$4" = --directory && "$5" = /src/.build-out ]]
cp -a /work/layout /work/.build-out
''')
            (tmp / "bst-checkout").chmod(0o755)
            (tmp / "scripts").mkdir()
            shutil.copy2(REPO / "scripts/ownership_metadata.py", tmp / "scripts")
            shutil.copy2(REPO / "scripts/export.sh", tmp / "scripts")
            (tmp / "work").mkdir()
            (tmp / "runtime").mkdir()
            (tmp / "run.sh").write_text('''#!/usr/bin/env bash
set -euo pipefail
trap 'chown -R 0:0 /work /var/tmp; chmod -R u+rwX /work /var/tmp' EXIT
cp -a /fixtures/Justfile /fixtures/scripts /fixtures/layout /fixtures/bst-checkout /work/
# The minimal build runner has passwd entries but no shadow database.
pwconv
useradd --create-home runner
mkdir -p /etc/sudoers.d
chmod 0755 /etc/sudoers.d
printf 'runner ALL=(ALL) NOPASSWD: ALL\\n' > /etc/sudoers.d/ownership-fixture
chmod 0440 /etc/sudoers.d/ownership-fixture
# This store and sudo policy exist only inside this disposable test container.
printf '[storage]\\ndriver="vfs"\\nrunroot="/run/containers/storage"\\ngraphroot="/var/lib/containers/storage"\\n' > /etc/containers/storage.conf
chown -R runner:runner /work
chmod 0755 /work
sudo -u runner env HOME=/home/runner bash <<'RUNNER'
set -euo pipefail
cd /work
export BST_RUNNER=/work/bst-checkout
BUILD_IMAGE_NAME=ownership-fixture just export default
ID=$(sudo podman inspect --format "{{.Id}}" ownership-fixture)
MOUNT=$(sudo podman image mount "$ID")
trap 'sudo podman image umount "$ID" >/dev/null 2>&1 || true' EXIT
if cat "$MOUNT/root/ownership-private" 2>/dev/null; then
    echo "fixture did not enforce the non-root permission boundary" >&2; exit 1
fi
sudo test -f "$MOUNT/root/ownership-private"
python3 - "$ID" <<"PY"
import json, os, pathlib, sys
folder=pathlib.Path(".build-ownership") / sys.argv[1]
for name in ["ownership-final.json", "fakecap-manifest.tsv", "image-id"]:
    assert (folder/name).stat().st_uid == os.getuid(), name
state=json.loads((folder/"ownership-final.json").read_text())
assert state["snapshot"]["root/ownership-private"]["mode"] == 0o600
assert state["image_id"] == sys.argv[1]
print("PASS: real sudo export returned user-owned metadata")
PY
sudo podman image umount "$ID"
trap - EXIT
RUNNER
''')
            subprocess.run(["podman", "run", "--rm", "--pull=never", "--privileged", "--entrypoint", "/bin/bash",
                            "-v", f"{tmp}:/fixtures:ro", "-v", f"{tmp / 'work'}:/work:rw",
                            "-v", f"{tmp / 'runtime'}:/var/tmp:rw",
                            "-v", f"{shutil.which('just')}:/usr/local/bin/just:ro",
                            RUNNER, "/fixtures/run.sh"], check=True)


if __name__ == "__main__":
    unittest.main()
