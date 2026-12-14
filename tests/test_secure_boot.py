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

    def test_tpm_reseal_pcrs_handles_empty_legacy_rotated_and_skips_pin_pcrlock(self):
        result = self.run_helper(r"""
cryptsetup() {
    case "$3" in
        /dev/empty)   echo '{"tokens":{}}' ;;
        /dev/legacy)  echo '{"tokens":{"0":{"type":"systemd-tpm2","tpm2-pcrs":[7],"tpm2-pin":false,"tpm2_pubkey":null,"tpm2_pcrlock":false}}}' ;;
        /dev/rotated) echo '{"tokens":{"0":{"type":"systemd-tpm2","tpm2-pcrs":[7],"tpm2-pin":false,"tpm2_pubkey":"T0xELUtFWQ==","tpm2_pubkey_pcrs":[11],"tpm2_pcrlock":false}}}' ;;
        /dev/pin)     echo '{"tokens":{"0":{"type":"systemd-tpm2","tpm2-pcrs":[7],"tpm2-pin":true,"tpm2_pubkey":"T0xELUtFWQ==","tpm2_pcrlock":false}}}' ;;
        /dev/pcrlock) echo '{"tokens":{"0":{"type":"systemd-tpm2","tpm2-pcrs":[7],"tpm2-pin":false,"tpm2_pcrlock":true}}}' ;;
    esac
}
echo "empty=$(tpm_reseal_pcrs /dev/empty)"
echo "legacy=$(tpm_reseal_pcrs /dev/legacy)"
echo "rotated=$(tpm_reseal_pcrs /dev/rotated)"
echo "pin=$(tpm_reseal_pcrs /dev/pin)"
echo "pcrlock=$(tpm_reseal_pcrs /dev/pcrlock)"
""")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "empty=7\nlegacy=7\nrotated=7\npin=\npcrlock=\n")

    def test_sign_modules_signs_compressed_and_plain_modules_in_parallel(self):
        script = Path(__file__).resolve().parents[1] / "files/boot-keys/sign.sh"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "private").mkdir()
            (root / "modules").mkdir()
            (root / "mods/sub").mkdir(parents=True)
            bin_dir = root / "bin"
            bin_dir.mkdir()
            (root / "private/secure-boot.key").write_text("KEY")
            (root / "modules/linux-module-cert.crt").write_text("CERT")
            (root / "mods/a.ko").write_bytes(b"plain-a")
            (root / "mods/sub/b.ko.zst").write_bytes(b"ZST:compressed-b")
            (root / "mods/sub/c.ko.zst").write_bytes(b"ZST:compressed-c")

            fake_openssl = bin_dir / "openssl"
            fake_openssl.write_text(
                "#!/usr/bin/env bash\n"
                "case \"$1\" in\n"
                "  pkey) echo PUBKEY ;;\n"
                "  x509) if [[ $* == *'-outform DER'* ]]; then echo DER > signing-cert.der; else echo PUBKEY; fi ;;\n"
                "esac\n"
            )
            fake_zstd = bin_dir / "zstd"
            fake_zstd.write_text(
                "#!/usr/bin/env bash\n"
                "set -euo pipefail\n"
                "decompress=0\n"
                "files=()\n"
                "for arg in \"$@\"; do\n"
                "  case \"$arg\" in\n"
                "    -d) decompress=1 ;;\n"
                "    -*) ;;\n"
                "    *) files+=(\"$arg\") ;;\n"
                "  esac\n"
                "done\n"
                "for f in \"${files[@]}\"; do\n"
                "  if (( decompress )); then\n"
                "    sed 's/^ZST://' \"$f\" > \"${f%.zst}\"\n"
                "    rm -f \"$f\"\n"
                "  else\n"
                "    printf 'ZST:%s' \"$(cat \"$f\")\" > \"${f}.zst\"\n"
                "    rm -f \"$f\"\n"
                "  fi\n"
                "done\n"
            )
            fake_sign = bin_dir / "sign-file"
            fake_sign.write_text(
                "#!/usr/bin/env bash\n"
                "printf ':SIGNED' >> \"$4\"\n"
            )
            for tool in (fake_openssl, fake_zstd, fake_sign):
                tool.chmod(0o755)

            env = {**subprocess.os.environ, "PATH": f"{bin_dir}:{subprocess.os.environ['PATH']}"}
            res = subprocess.run(["bash", str(script), "modules", str(root / "mods")],
                                 cwd=root, env=env, capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertIn("Signed 3 kernel modules", res.stdout)
            self.assertEqual((root / "mods/a.ko").read_bytes(), b"plain-a:SIGNED")
            self.assertEqual((root / "mods/sub/b.ko.zst").read_bytes(), b"ZST:compressed-b:SIGNED")
            self.assertEqual((root / "mods/sub/c.ko.zst").read_bytes(), b"ZST:compressed-c:SIGNED")
            self.assertFalse((root / "mods/sub/b.ko").exists())
            self.assertFalse((root / "mods/sub/c.ko").exists())
