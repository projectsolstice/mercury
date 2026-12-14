"""Exercise the packaging and UKI order without BuildStream, Podman or root."""
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class ExportTests(unittest.TestCase):
    def run_export(self, *, ci=True, signing=False, failure=None):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            if signing and failure != "missing_key":
                (root / "files/boot-keys/private").mkdir(parents=True)
                (root / "files/boot-keys/modules").mkdir(parents=True)
                (root / "files/boot-keys/pcr").mkdir(parents=True)
                (root / "files/boot-keys/private/secure-boot.key").write_text("KEY")
                (root / "files/boot-keys/modules/linux-module-cert.crt").write_text("CERT")
                (root / "files/boot-keys/private/tpm2-pcr-private-key.pem").write_text("PCR_PRIV")
                (root / "files/boot-keys/pcr/tpm2-pcr-public-key.pem").write_text("PCR_PUB\n")
            result = subprocess.run(["bash", "-c", r'''
                image=mercury:latest SUDO_CMD="" chunkah_image=chunkah:test
                OCI_IMAGE_CREATED="" OCI_IMAGE_REVISION=revision OCI_IMAGE_VERSION=release
                secure_boot_signing=$4
                failure=$2
                fixture() {
                    mkdir -p "$1/rootfs"
                    echo ownership >"$1/ownership.tsv"
                }
                chown() { :; }
                just() { echo "$@" >>calls; local path=${!#}; fixture "${path#/src/}"; }
                python3() {
                    echo "$@" >>calls
                    if [[ $2 == -c ]]; then
                        command python3 "$@"
                        return $?
                    fi
                    if [[ $2 == scripts/uki_pe.py ]]; then
                        case "$4" in
                            .cmdline)
                                local extra=""
                                [[ $secure_boot_signing == true ]] && extra=" lockdown=integrity"
                                if [[ $failure == digest ]]; then
                                    echo "quiet composefs.digest=v1-sha512-12:bad$extra"
                                else
                                    echo "quiet composefs.digest=v1-sha512-12:deadbeef$extra"
                                fi
                                return 0 ;;
                            .pcrpkey)
                                [[ $secure_boot_signing == true ]] || return 1
                                echo "PCR_PUB"
                                return 0 ;;
                            .pcrsig)
                                [[ $secure_boot_signing == true ]] || return 1
                                echo '{"sha256":[{"pcrs":[11],"pkfp":"abc","pol":"def","sig":"ghi"}]}'
                                return 0 ;;
                        esac
                    fi
                    [[ $3 != verify || $failure != verify ]] || return 42
                }
                podman() {
                    echo "$@" >>calls
                    case "$1 $2" in
                        'image exists') return 1 ;;
                        'pull --quiet') echo sha256:final ;;
                        'image mount')
                            mkdir -p mounted/boot/EFI/Linux mounted/usr/lib/systemd
                            echo uki >mounted/boot/EFI/Linux/6.19.0.efi
                            [[ $secure_boot_signing == true ]] && printf 'PCR_PUB\n' >mounted/usr/lib/systemd/tpm2-pcr-public-key.pem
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
            ''', "export", str(ROOT / "scripts/export.sh"), failure or "", str(int(ci)),
                "true" if signing else "false"],
                cwd=tmp, text=True, capture_output=True)
            expected_rc = {"verify": 42, "digest": 1, "missing_key": 1}.get(failure, 0)
            self.assertEqual(result.returncode, expected_rc, result.stderr)
            if failure == "missing_key":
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
            if failure:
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
        self.assertIn("/run/secrets/tpm2-pcr-private-key.pem:ro", calls)
        self.assertIn("/run/secrets/tpm2-pcr-public-key.pem:ro", calls)
        self.assertIn("--no-sign-kernel", calls)
        self.assertIn("--pcr-private-key /run/secrets/tpm2-pcr-private-key.pem", calls)
        self.assertIn("--pcr-public-key /run/secrets/tpm2-pcr-public-key.pem", calls)
        self.assertIn("--pcrpkey /run/secrets/tpm2-pcr-public-key.pem", calls)
        self.assertIn("--phases enter-initrd", calls)

    def test_local_signed_export_verifies_pcr_sections(self):
        calls = self.run_export(ci=False, signing=True)
        self.assertIn(".pcrpkey --text", calls)
        self.assertIn(".pcrsig --text", calls)

    def test_signing_fails_closed_without_key(self):
        self.run_export(signing=True, failure="missing_key")

    def test_failed_verification_does_not_retag(self):
        self.run_export(ci=False, failure="verify")

    def test_digest_mismatch_does_not_retag(self):
        self.run_export(ci=False, failure="digest")

    def test_local_export_performs_own_checkout_and_verifies_digest(self):
        calls = self.run_export(ci=False)
        self.assertEqual(calls.count("pull --quiet oci:"), 1)
        self.assertIn("bst artifact checkout oci/mercury.bst", calls)
        self.assertNotIn("--hardlinks", calls)
