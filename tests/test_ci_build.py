"""Exercise CI target selection without running BuildStream."""

import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class CiBuildTests(unittest.TestCase):
    def run_ci(self, targets, graph="", packages=True):
        with tempfile.TemporaryDirectory() as tmp:
            stub = Path(tmp) / "just"
            stub.write_text("""#!/bin/bash
if [[ $2 == --no-colors ]]; then
    [[ $3 == show && $4 == --deps && $5 == run ]] || exit 2
    [[ $GRAPH != fail ]] || exit 42
    echo "$GRAPH"
else
    echo "$@"
fi
""")
            stub.chmod(0o755)
            return subprocess.run(
                ["bash", "scripts/build-ci.sh"], cwd=ROOT, text=True, capture_output=True,
                env=dict(os.environ, PATH=f"{tmp}:{os.environ['PATH']}", TARGETS=targets,
                         PACKAGE_SLICE=str(packages).lower(), GRAPH=graph),
            )

    def test_package_slice_excludes_stacks_and_junctions(self):
        result = self.run_ci("deps.bst system/deps.bst", """stack deps.bst
stack virt/virtualization.bst
manual virt/libvirt.bst
manual gnome-build-meta.bst:freedesktop-sdk.bst:components/qemu.bst
stack system/deps.bst
manual system/kuiper.bst""")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines()[-1],
                         "bst build --deps none virt/libvirt.bst system/kuiper.bst")

    def test_invalid_selection_never_builds_default_image(self):
        for graph in ("fail", "", "stack deps.bst", "manual missing.bst"):
            with self.subTest(graph=graph):
                result = self.run_ci("deps.bst", graph)
                self.assertNotEqual(result.returncode, 0)
                self.assertNotIn("bst build", result.stdout)

    def test_complete_targets_keep_default_dependency_handling(self):
        for target in ("oci/layers/boot.bst", "oci/mercury.bst", "oci/mercury-base.bst"):
            result = self.run_ci(target, "fail", packages=False)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.strip(), "bst build " + target)
