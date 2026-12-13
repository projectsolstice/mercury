"""Exercise the packaging order without BuildStream, Podman or root."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class ExportTests(unittest.TestCase):
    def run_export(self, fail=False, ci=True):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "scripts").mkdir()
            shutil.copy(ROOT / "scripts/pack-image.sh", root / "scripts")
            result = subprocess.run(["bash", "-c", r'''
                image=mercury:latest SUDO_CMD=""
                OCI_IMAGE_CREATED="" OCI_IMAGE_REVISION=revision OCI_IMAGE_VERSION=release
                fail=$2
                fixture() {
                    mkdir -p "$1/rootfs"
                    echo ownership >"$1/ownership.tsv"
                }
                chown() { :; }
                just() { echo "$@" >>calls; local path=${!#}; fixture "${path#/src/}"; }
                python3() {
                    echo "$@" >>calls
                    [[ $3 != verify || $fail == 0 ]] || return 42
                }
                podman() {
                    echo "$@" >>calls
                    case "$1 $2" in
                        'pull --quiet') echo sha256:final ;;
                        'image mount') echo /mounted ;;
                    esac
                }
                script=$1
                if [[ $3 == 1 ]]; then
                    fixture .build-out.test/bundle
                    source "$script" --checked-out .build-out.test
                else
                    source "$script"
                fi
            ''', "export", str(ROOT / "scripts/export.sh"), str(int(fail)), str(int(ci))],
                cwd=tmp, text=True, capture_output=True)
            self.assertEqual(result.returncode, 42 if fail else 0, result.stderr)
            calls = (root / "calls").read_text()
            if ci:
                self.assertTrue((root / ".build-out.test/bundle").exists())
                self.assertNotIn("pull --quiet oci:", calls)
                self.assertIn("--tag latest", calls)
                return calls
            self.assertEqual(list(root.glob(".build-out.*")), [])
            self.assertIn("image umount final", calls)
            if fail:
                self.assertNotIn("tag final", calls)
            else:
                self.assertLess(calls.index(" verify "), calls.index("tag final"))
                self.assertEqual((root / ".build-ownership/final.tsv").read_text(), "ownership\n")
            return calls

    def test_ci_packs_once(self):
        calls = self.run_export()
        self.assertNotIn("bst artifact checkout", calls)
        self.assertIn("--label containers.bootc=1", calls)
        self.assertIn("--label org.opencontainers.image.revision=revision", calls)
        self.assertIn("--label org.opencontainers.image.version=release", calls)

    def test_failed_verification_does_not_retag(self):
        self.run_export(fail=True, ci=False)

    def test_local_export_performs_own_checkout(self):
        calls = self.run_export(ci=False)
        self.assertEqual(calls.count("pull --quiet oci:"), 1)
        self.assertIn("bst artifact checkout oci/mercury.bst", calls)
        self.assertNotIn("--hardlinks", calls)
