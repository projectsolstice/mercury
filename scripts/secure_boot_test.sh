#!/usr/bin/env bash
# Negative Secure Boot probe: verify that shim/systemd-boot reject an unenrolled
# MOK and a tampered UKI. (Positive Secure Boot boot is verified end-to-end by
# install-test.sh on real installed disks.)
set -euo pipefail
source scripts/vm/firmware.sh

image=${1:?supply a signed Podman image or unpacked rootfs path}
repo_root=$(pwd)
code=$(secboot_ovmf_code)
template=$(secboot_ovmf_vars)

if [[ $image == --check-tooling ]]; then
    [[ -r $code && -r $template ]] || { echo "Missing OVMF pair: $code / $template" >&2; exit 1; }
    tmp=$(mktemp -d)
    trap 'rm -rf "$tmp"' EXIT
    openssl x509 -in files/boot-keys/modules/linux-module-cert.crt -outform DER -out "$tmp/test.der"
    prepare_secboot_vars "$tmp/test.fd" --add-mok "$MOK_GUID" "$tmp/test.der"
    exit 0
fi

sudo_cmd=()
[[ ${ROOTFUL:-0} == 1 ]] && sudo_cmd=(sudo)
podman=("${sudo_cmd[@]}" podman)
tmp=$(mktemp -d)
cid=
cleanup() {
    if [[ -n $cid ]]; then "${podman[@]}" rm "$cid" >/dev/null; fi
    rm -rf "$tmp"
}
trap cleanup EXIT
cd "$tmp"
if [[ $image != /* ]]; then
    cid=$("${podman[@]}" create --pull=never "$image")
fi
copy_path() {
    if [[ -n $cid ]]; then
        "${podman[@]}" cp "$cid:$1" - | tar -xOf - >"$2"
    else
        "${sudo_cmd[@]}" cat "$image$1" >"$2"
    fi
    test -s "$2"
}
# shellcheck disable=SC2016
if [[ -n $cid ]]; then
    uki=$("${podman[@]}" run --rm --pull=never --network=none --entrypoint /bin/sh "$image" \
        -ec 'found=""; count=0; for f in /boot/EFI/Linux/*.efi; do case "$f" in *.addon.efi) continue ;; esac; test -s "$f" || continue; found=$f; count=$((count + 1)); done; test "$count" = 1; echo "$found"')
else
    uki=$("${sudo_cmd[@]}" sh -ec \
        'root=$1; found=""; count=0; for f in "$root"/boot/EFI/Linux/*.efi; do case "$f" in *.addon.efi) continue ;; esac; test -s "$f" || continue; found=$f; count=$((count + 1)); done; test "$count" = 1; echo "${found#"$root"}"' \
        _ "$image")
fi

mkdir -p esp/EFI/BOOT esp/EFI/Linux esp/loader/entries
copy_path "$uki" esp/EFI/Linux/mercury.efi
copy_path /usr/lib/mercury/secure-boot/shimx64.efi esp/EFI/BOOT/BOOTX64.EFI
copy_path /usr/lib/mercury/secure-boot/mmx64.efi esp/EFI/BOOT/mmx64.efi
copy_path /usr/lib/systemd/boot/efi/systemd-bootx64.efi.signed esp/EFI/BOOT/grubx64.efi
copy_path /usr/lib/mercury/secure-boot/mercury-secure-boot.der mok.der
copy_path /usr/lib/bootc/kargs.d/20-lockdown.toml lockdown.toml
grep -Fxq 'kargs = ["lockdown=integrity"]' lockdown.toml

cmdline=$(python3 -I "$repo_root/scripts/uki_pe.py" esp/EFI/Linux/mercury.efi .cmdline --text)
[[ " $cmdline " == *" lockdown=integrity "* ]] || { echo "FAIL: UKI missing lockdown=integrity" >&2; exit 1; }
[[ " $cmdline " == *" composefs.digest=v1-sha512-12:"* ]] || { echo "FAIL: UKI missing composefs.digest=" >&2; exit 1; }
if command -v sbverify >/dev/null 2>&1; then
    openssl x509 -inform DER -in mok.der -out mok.pem
    sbverify --cert mok.pem esp/EFI/Linux/mercury.efi
fi

cat >esp/loader/loader.conf <<'CONF'
default mercury.conf
timeout 0
CONF
cat >esp/loader/entries/mercury.conf <<'ENTRY'
title Mercury
efi /EFI/Linux/mercury.efi
ENTRY

uki_kib=$(( ($(stat -c %s esp/EFI/Linux/mercury.efi) + 1023) / 1024 ))
esp_kib=$(( uki_kib + 65536 ))
mkfs.fat -C esp.img "$esp_kib"
mcopy -i esp.img -s esp/* ::/

for mode in untrusted modified; do
    args=()
    expected='Verification failed: (0x1A) Security Violation'
    if [[ $mode == modified ]]; then
        args=(--add-mok "$MOK_GUID" mok.der)
        expected='Error loading EFI binary \EFI\Linux\mercury.efi: Security violation'
        python3 - <<'PYTHON'
with open("esp/EFI/Linux/mercury.efi", "r+b") as uki_file:
    uki_file.seek(1024 * 1024)
    byte = uki_file.read(1)[0]
    uki_file.seek(-1, 1)
    uki_file.write(bytes([byte ^ 1]))
PYTHON
        mcopy -o -i esp.img esp/EFI/Linux/mercury.efi ::/EFI/Linux/mercury.efi
    fi
    echo "Testing Secure Boot rejection ($mode)"
    prepare_secboot_vars "$mode.fd" "${args[@]}"
    rm -f serial
    rc=0
    "${sudo_cmd[@]}" timeout 40 qemu-system-x86_64 -enable-kvm -machine q35,smm=on -cpu host -m 1024 \
        -global driver=cfi.pflash01,property=secure,value=on \
        -drive "if=pflash,format=raw,readonly=on,file=$code" \
        -drive "if=pflash,format=raw,file=$mode.fd" -drive format=raw,file=esp.img,if=virtio,snapshot=on \
        -net none -display none -serial stdio -no-reboot >serial 2>&1 || rc=$?
    if grep -Fo "$expected" serial; then
        continue
    fi
    echo "Secure Boot negative probe failed ($mode, QEMU exit $rc)" >&2
    tail -80 serial >&2
    exit 1
done
