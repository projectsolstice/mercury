"""Exercise export paths without checking out or pulling an image."""

from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class ExportTests(unittest.TestCase):
    def run_export(self, ci, fail=False):
        with tempfile.TemporaryDirectory() as tmp:
            result = subprocess.run(["bash", "-c", r'''
                HOME=$PWD
                mkdir -p "$HOME/.cache/buildstream"
                image_name=mercury image=mercury:latest SUDO_CMD=""
                OCI_IMAGE_CREATED="" OCI_IMAGE_REVISION="" BUILD_EXPORT_FOR_CHUNKAH=$1
                fail=$2
                just() {
                    echo "$@" >>calls
                    local dest=${!#}
                    dest=${dest#/src/}
                    dest=${dest/#\/root\//$HOME/}
                    mkdir -p "$dest/.mercury"
                    echo ownership >"$dest/.mercury/ownership.tsv"
                }
                podman() {
                    echo "$@" >>calls
                    case $1 in
                        pull)
                            test -f "${3#oci:}/.mercury/ownership.tsv" || return 2
                            [[ $fail == 0 ]] || return 42
                            echo sha256:base ;;
                        build) echo sha256:final >.build-ownership/final-image-id ;;
                    esac
                }
                source "$3"
            ''', "export", str(int(ci)), str(int(fail)), str(ROOT / "scripts/export.sh")],
                cwd=tmp, text=True, capture_output=True)
            root = Path(tmp)
            self.assertEqual(result.returncode, 42 if fail else 0, result.stderr)
            self.assertEqual(list((root / ".cache/buildstream").iterdir()), [])
            if not fail:
                self.assertEqual((root / ".build-ownership/final.tsv").read_text(), "ownership\n")
            return (root / "calls").read_text()

    def test_ci_checkout_and_cleanup(self):
        calls = self.run_export(True)
        self.assertIn("--hardlinks --directory /root/.cache/buildstream/", calls)
        self.assertNotIn("--squash-all", calls)
        self.run_export(True, fail=True)

    def test_local_checkout_and_squash(self):
        calls = self.run_export(False)
        self.assertIn("--directory /src/.build-out", calls)
        self.assertIn("--squash-all", calls)
        self.assertNotIn("--hardlinks", calls)
