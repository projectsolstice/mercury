#!/usr/bin/env bash
# Boot the published EFI chain with and without the public MOK. All firmware
# writes go to a temporary varstore. No host ESP or signing key is needed.
set -euo pipefail
image=${1:?supply a signed Podman image or unpacked rootfs path}
code=${OVMF_CODE:-/usr/share/OVMF/OVMF_CODE_4M.secboot.fd}
template=${OVMF_VARS:-/usr/share/OVMF/OVMF_VARS_4M.fd}
prepare_vars() {
    local output=$1
    shift
    virt-fw-vars -i "$template" -o "$output" --enroll-microsoft --sb "$@"
    test -s "$output"
}
mok_guid=605dab50-e046-4300-abb6-3dd810dd8b23
if [[ $image == --check-tooling ]]; then
    [[ -r $code && -r $template ]] || { echo "Missing OVMF pair: $code / $template" >&2; exit 1; }
    tmp=$(mktemp -d)
    trap 'rm -rf "$tmp"' EXIT
    openssl x509 -in files/boot-keys/modules/linux-module-cert.crt -outform DER -out "$tmp/test.der"
    prepare_vars "$tmp/test.fd" --add-mok "$mok_guid" "$tmp/test.der"
    exit 0
fi
sudo_cmd=()
if [[ ${ROOTFUL:-0} == 1 ]]; then
    sudo_cmd=(sudo)
fi
podman=("${sudo_cmd[@]}" podman)
qemu=("${sudo_cmd[@]}" timeout 40 qemu-system-x86_64)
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
copy() {
    if [[ -n $cid ]]; then
        "${podman[@]}" cp "$cid:/usr/lib/$1" - | tar -xOf - >"$2"
    else
        "${sudo_cmd[@]}" cat "$image/usr/lib/$1" >"$2"
    fi
    test -s "$2"
}
# shellcheck disable=SC2016
if [[ -n $cid ]]; then
    kernel=$("${podman[@]}" run --rm --pull=never --network=none --entrypoint /bin/sh "$image" \
        -ec 'set -- /usr/lib/modules/*/vmlinuz; test "$#" = 1; echo "${1#/usr/lib/}"')
else
    kernel=$("${sudo_cmd[@]}" sh -ec \
        'root=$1; set -- "$root"/usr/lib/modules/*/vmlinuz; test "$#" = 1 && test -s "$1"; echo "${1#"$root"/usr/lib/}"' \
        _ "$image")
fi
mkdir -p esp/EFI/BOOT esp/loader/entries root/sys
copy "$kernel" esp/vmlinuz
copy mercury/secure-boot/shimx64.efi esp/EFI/BOOT/BOOTX64.EFI
copy mercury/secure-boot/mmx64.efi esp/EFI/BOOT/mmx64.efi
copy systemd/boot/efi/systemd-bootx64.efi.signed esp/EFI/BOOT/grubx64.efi
copy mercury/secure-boot/mercury-secure-boot.der mok.der
copy bootc/kargs.d/20-lockdown.toml lockdown.toml
grep -Fxq 'kargs = ["lockdown=integrity"]' lockdown.toml
cat >esp/loader/entries/mercury.conf <<'ENTRY'
title Mercury
linux /vmlinuz
initrd /probe.img
options console=ttyS0 lockdown=integrity panic=1
ENTRY
cp "$(command -v busybox)" root/busybox
cat >root/init <<'INIT'
#!/busybox sh
set -e
/busybox mount -t sysfs sysfs /sys
/busybox mount -t securityfs securityfs /sys/kernel/security
/busybox grep -F '[integrity]' /sys/kernel/security/lockdown
echo MERCURY_LOCKDOWN_OK
/busybox poweroff -f
INIT
chmod +x root/init
(cd root && find . | cpio -o -H newc) >esp/probe.img

mkfs.fat -C esp.img 65536
mcopy -i esp.img -s esp/* ::/
for mode in enrolled untrusted modified; do
    args=()
    if [[ $mode != untrusted ]]; then
        args=(--add-mok "$mok_guid" mok.der)
    fi
    if [[ $mode == modified ]]; then
        # Change one byte in the signed payload, leaving the PE headers intact.
        python3 - <<'PYTHON'
with open("esp/vmlinuz", "r+b") as kernel:
    kernel.seek(1024 * 1024)
    byte = kernel.read(1)[0]
    kernel.seek(-1, 1)
    kernel.write(bytes([byte ^ 1]))
PYTHON
        mcopy -o -i esp.img esp/vmlinuz ::/vmlinuz
    fi
    echo "Testing Secure Boot ($mode)"
    prepare_vars "$mode.fd" "${args[@]}"
    rc=0
    "${qemu[@]}" -enable-kvm -machine q35,smm=on -cpu host -m 1024 \
        -global driver=cfi.pflash01,property=secure,value=on \
        -drive "if=pflash,format=raw,readonly=on,file=$code" \
        -drive "if=pflash,format=raw,file=$mode.fd" -drive format=raw,file=esp.img,if=virtio,snapshot=on \
        -net none -display none -serial stdio -no-reboot >serial 2>&1 || rc=$?
    if [[ $mode == enrolled ]]; then
        if [[ $rc == 0 ]] && grep -F 'Secure boot enabled' serial && grep -F MERCURY_LOCKDOWN_OK serial; then
            continue
        fi
    elif ! grep -Eq 'Linux version|MERCURY_LOCKDOWN_OK' serial; then
        if [[ $mode == untrusted ]]; then
            expected='Verification failed: (0x1A) Security Violation'
        else
            expected='Error loading EFI binary \vmlinuz: Security violation'
        fi
        if grep -Fo "$expected" serial; then
            continue
        fi
    fi
    echo "Secure Boot probe failed ($mode, QEMU exit $rc)" >&2
    tail -80 serial >&2
    exit 1
done
