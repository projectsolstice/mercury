"""Exercise the packaging and UKI order without BuildStream, Podman or root."""
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class ExportTests(unittest.TestCase):
    def run_export(self, fail=False, ci=True, signing=False, digest_mismatch=False, missing_key=False):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            if signing and not missing_key:
                (root / "files/boot-keys/private").mkdir(parents=True)
                (root / "files/boot-keys/modules").mkdir(parents=True)
                (root / "files/boot-keys/private/secure-boot.key").write_text("KEY")
                (root / "files/boot-keys/modules/linux-module-cert.crt").write_text("CERT")
            result = subprocess.run(["bash", "-c", r'''
                image=mercury:latest SUDO_CMD="" chunkah_image=chunkah:test
                OCI_IMAGE_CREATED="" OCI_IMAGE_REVISION=revision OCI_IMAGE_VERSION=release
                secure_boot_signing=$4
                fail=$2
                mismatch=$5
                fixture() {
                    mkdir -p "$1/rootfs"
                    echo ownership >"$1/ownership.tsv"
                }
                chown() { :; }
                just() { echo "$@" >>calls; local path=${!#}; fixture "${path#/src/}"; }
                python3() {
                    echo "$@" >>calls
                    if [[ $2 == scripts/uki_pe.py ]]; then
                        local extra=""
                        [[ $secure_boot_signing == true ]] && extra=" lockdown=integrity"
                        if [[ $mismatch == 1 ]]; then
                            echo "quiet composefs.digest=v1-sha512-12:bad$extra"
                        else
                            echo "quiet composefs.digest=v1-sha512-12:deadbeef$extra"
                        fi
                        return 0
                    fi
                    [[ $3 != verify || $fail == 0 ]] || return 42
                }
                podman() {
                    echo "$@" >>calls
                    case "$1 $2" in
                        'image exists') return 1 ;;
                        'pull --quiet') echo sha256:final ;;
                        'image mount')
                            mkdir -p mounted/boot/EFI/Linux
                            echo uki >mounted/boot/EFI/Linux/6.19.0.efi
                            echo "$PWD/mounted" ;;
                        'run --rm')
                            if [[ " $* " == *" bootc container ukify "* ]]; then
                                local prev="" arg
                                for arg in "$@"; do
                                    if [[ $prev == -v && $arg == *:/work:rw ]]; then
                                        mkdir -p "${arg%:/work:rw}/bundle/rootfs/boot/EFI/Linux"
                                        echo uki >"${arg%:/work:rw}/bundle/rootfs/boot/EFI/Linux/6.19.0.efi"
                                    fi
                                    prev=$arg
                                done
                                return 0
                            fi
                            if [[ " $* " == *" compute-composefs-digest "* ]]; then
                                echo deadbeef
                                return 0
                            fi ;;
                    esac
                }
                script=$1
                if [[ $3 == 1 ]]; then
                    fixture .build-out.test/bundle
                    source "$script" --checked-out .build-out.test
                else
                    source "$script"
                fi
            ''', "export", str(ROOT / "scripts/export.sh"), str(int(fail)), str(int(ci)),
                "true" if signing else "false", str(int(digest_mismatch))],
                cwd=tmp, text=True, capture_output=True)
            expected_rc = 1 if (missing_key or digest_mismatch) else (42 if fail else 0)
            self.assertEqual(result.returncode, expected_rc, result.stderr)
            if missing_key:
                self.assertIn("secure_boot_signing=true requires", result.stderr)
                return ""
            calls = (root / "calls").read_text()
            if ci:
                self.assertTrue((root / ".build-out.test/bundle").exists())
                self.assertTrue((root / ".build-out.test/bundle/rootfs/boot/EFI/Linux/6.19.0.efi").is_file())
                self.assertNotIn("pull --quiet oci:", calls)
                self.assertIn("--tag latest", calls)
                return calls
            self.assertEqual(list(root.glob(".build-out.*")), [])
            self.assertIn("image umount final", calls)
            if fail or digest_mismatch:
                self.assertNotIn("tag final", calls)
            else:
                self.assertLess(calls.index(" restore "), calls.index(" label "))
                self.assertLess(calls.index(" label "), calls.index("bootc container ukify"))
                self.assertLess(calls.index("bootc container ukify"), calls.index(" label --uki-only "))
                self.assertLess(calls.index(" label --uki-only "), calls.index("chunkah:test"))
                self.assertLess(calls.index(" verify "), calls.rindex("compute-composefs-digest"))
                self.assertLess(calls.rindex("compute-composefs-digest"), calls.index("tag final"))
            return calls

    def test_ci_packs_once_unsigned(self):
        calls = self.run_export()
        self.assertNotIn("bst artifact checkout", calls)
        self.assertIn("SIGN_UKI=false", calls)
        self.assertNotIn("/run/secrets/secure-boot.key:ro", calls)
        self.assertIn("--label containers.bootc=1", calls)
        self.assertIn("--label org.opencontainers.image.revision=revision", calls)
        self.assertIn("--label org.opencontainers.image.version=release", calls)

    def test_ci_signs_uki_when_enabled(self):
        calls = self.run_export(signing=True)
        self.assertIn("SIGN_UKI=true", calls)
        self.assertIn("/run/secrets/secure-boot.key:ro", calls)
        self.assertIn("/run/secrets/secure-boot.crt:ro", calls)

    def test_signing_fails_closed_without_key(self):
        self.run_export(signing=True, missing_key=True)

    def test_failed_verification_does_not_retag(self):
        self.run_export(fail=True, ci=False)

    def test_digest_mismatch_does_not_retag(self):
        self.run_export(digest_mismatch=True, ci=False)

    def test_local_export_performs_own_checkout_and_verifies_digest(self):
        calls = self.run_export(ci=False)
        self.assertEqual(calls.count("pull --quiet oci:"), 1)
        self.assertIn("bst artifact checkout oci/mercury.bst", calls)
        self.assertNotIn("--hardlinks", calls)
