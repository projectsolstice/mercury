"""Exercise the actual ESP helpers with disposable files and fake firmware."""
import subprocess
import tempfile
import unittest
from pathlib import Path


class SecureBootTests(unittest.TestCase):
    def run_helper(self, body):
        script = Path(__file__).resolve().parents[1] / "files/secure-boot/mercury-secure-boot"
        helpers = script.read_text().rsplit('\ncase "${1:-}" in', 1)[0]
        with tempfile.TemporaryDirectory() as tmp:
            return subprocess.run(["bash", "-c", helpers + "\n" + body], cwd=tmp,
                                  capture_output=True, text=True)

    def test_match_only_current_esp(self):
        result = self.run_helper(r"""
esp_dev() { echo /dev/fake; }
blkid() {
    [[ $* == '-p -s PART_ENTRY_UUID -o value /dev/fake' ]] || exit 1
    echo aabbccdd-1234-1234-1234-123456789abc
}
efibootmgr() {
    cat <<'END'
Boot0001* Mercury HD(1,GPT,11223344-1234-1234-1234-123456789abc,0x800,0x100)/File(\EFI\mercury\shimx64.efi)
Boot0002* Mercury HD(1,GPT,AABBCCDD-1234-1234-1234-123456789ABC,0x800,0x100)/File(\EFI\mercury\shimx64.efi)
END
}
boot_entry /esp
""")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "0002")

    def test_unknown_esp_fails_closed(self):
        result = self.run_helper("""
esp_dev() { echo /dev/fake; }
blkid() { echo ''; }
boot_entry /esp
""")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("invalid GPT", result.stderr)

    def test_failed_copy_preserves_previous_loader_and_stops(self):
        result = self.run_helper("""
src=source
sdboot=loader
mkdir -p source esp/EFI/mercury
echo old >esp/EFI/mercury/shimx64.efi
echo old >esp/EFI/mercury/shimx64.efi.new
install() { return 42; }
trap 'cat esp/EFI/mercury/shimx64.efi; test -e esp/EFI/mercury/shimx64.efi.new && echo unmoved' EXIT
install_files esp
""")
        self.assertEqual(result.returncode, 42)
        self.assertEqual(result.stdout, "old\nunmoved\n")

    def test_update_refreshes_both_boot_paths_once(self):
        result = self.run_helper(r"""
src=source
sdboot=loader
mkdir source
echo shim >source/shimx64.efi
echo manager >source/mmx64.efi
echo first >loader
sync() { echo flushed; }
install_files esp
install_files esp
echo second >loader
install_files esp
for dir in esp/EFI/mercury esp/EFI/BOOT; do
    cmp loader "$dir/grubx64.efi"
    cmp source/mmx64.efi "$dir/mmx64.efi"
done
cmp source/shimx64.efi esp/EFI/mercury/shimx64.efi
cmp source/shimx64.efi esp/EFI/BOOT/BOOTX64.EFI
""")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines().count("flushed"), 2)

    def test_tpm_seal_uses_signed_pcr11_and_fails_closed_without_pubkey(self):
        missing = self.run_helper("""
pcr_pubkey=missing.pem
tpm_seal /dev/vda2 7
""")
        self.assertNotEqual(missing.returncode, 0)
        self.assertIn("missing missing.pem", missing.stderr)

        present = self.run_helper("""
pcr_pubkey=pub.pem
echo PUB >pub.pem
systemd-cryptenroll() { printf '%s\n' "$*"; }
tpm_seal /dev/vda2 7
tpm_seal --interactive /dev/vda2 7
""")
        self.assertEqual(present.returncode, 0, present.stderr)
        self.assertEqual(
            present.stdout.splitlines(),
            [
                "--unlock-tpm2-device=auto --tpm2-device=auto --tpm2-public-key=pub.pem --tpm2-public-key-pcrs=11 --tpm2-pcrs=7 --tpm2-pcrlock= --wipe-slot=tpm2 /dev/vda2",
                "--tpm2-device=auto --tpm2-public-key=pub.pem --tpm2-public-key-pcrs=11 --tpm2-pcrs=7 --tpm2-pcrlock= --wipe-slot=tpm2 /dev/vda2",
            ],
        )

    def test_tpm_mercury_pcrs_matches_only_legacy_and_mercury_signed_tokens(self):
        result = self.run_helper(r"""
pcr_pubkey=pub.pem
printf 'MERCURY-PUB' >pub.pem
pub_b64=$(base64 -w0 <pub.pem)
cryptsetup() {
    case "$3" in
        /dev/legacy)  echo '{"tokens":{"0":{"type":"systemd-tpm2","tpm2-pcrs":[7],"tpm2-pin":false,"tpm2_pubkey":null,"tpm2_pcrlock":false}}}' ;;
        /dev/mercury) printf '{"tokens":{"0":{"type":"systemd-tpm2","tpm2-pcrs":[7],"tpm2-pin":false,"tpm2_pubkey":"%s","tpm2_pubkey_pcrs":[11],"tpm2_pcrlock":false}}}\n' "$pub_b64" ;;
        /dev/custom)  echo '{"tokens":{"0":{"type":"systemd-tpm2","tpm2-pcrs":[7],"tpm2-pin":false,"tpm2_pubkey":"Rk9SRUlHTg==","tpm2_pubkey_pcrs":[11],"tpm2_pcrlock":false}}}' ;;
        /dev/pin)     printf '{"tokens":{"0":{"type":"systemd-tpm2","tpm2-pcrs":[7],"tpm2-pin":true,"tpm2_pubkey":"%s","tpm2_pcrlock":false}}}\n' "$pub_b64" ;;
    esac
}
echo "legacy=$(tpm_mercury_pcrs /dev/legacy)"
echo "mercury=$(tpm_mercury_pcrs /dev/mercury)"
echo "custom=$(tpm_mercury_pcrs /dev/custom)"
echo "pin=$(tpm_mercury_pcrs /dev/pin)"
""")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "legacy=7\nmercury=7\ncustom=\npin=\n")

    def test_tpm_suspend_uses_password_env_when_set(self):
        result = self.run_helper(r"""
pcr_pubkey=pub.pem
printf 'MERCURY-PUB' >pub.pem
tpm_state="$PWD/state"
luks_volumes() { echo /dev/vda2; }
tpm_mercury_pcrs() { echo 7; }
cryptsetup() { echo 11111111-2222-3333-4444-555555555555; }
systemd-cryptenroll() { printf '%s\n' "$*" >>enroll.log; }
PASSWORD=secret tpm_suspend
cat enroll.log
""")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("--tpm2-device=auto --tpm2-pcrs= --tpm2-pcrlock= /dev/vda2", result.stdout)
        self.assertNotIn("--unlock-tpm2-device=auto", result.stdout)
