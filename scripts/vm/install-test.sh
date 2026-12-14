#!/usr/bin/env bash
# The real install path: exercises mercury-install (GPT + ESP + btrfs +
# bootc install to-filesystem) for both unencrypted and LUKS2 installs,
# and boots BOTH disks under UEFI (with Secure Boot + enrolled MOK when the
# image is signed) to verify composefs, GPT-DPS LUKS2 unlock, lockdown,
# graphical.target, and first-boot OOBE activation. Needs qemu-system-x86_64,
# OVMF and KVM. INSTALL_TEST_TIMEOUT is in seconds.
set -euo pipefail
disk="${base_dir}/install-test.raw"
luks_disk="${base_dir}/install-test-luks.raw"
log="${base_dir}/install-test-serial.log"
luks_log="${base_dir}/install-test-luks-serial.log"
luks_tpm_log="${base_dir}/install-test-luks-tpm-serial.log"
vars="${base_dir}/install-test-vars.fd"
luks_vars="${base_dir}/install-test-luks-vars.fd"
mok_der="${base_dir}/install-test-mok.der"
tpm_dir="${base_dir}/.install-test-swtpm"
rm -f "$disk" "$luks_disk" "$log" "$luks_log" "$luks_tpm_log" "$vars" "$luks_vars" "$mok_der"
rm -rf "$tpm_dir"
source scripts/vm/firmware.sh
fallocate -l 30G "$disk"

lo=""
lo_luks=""
qpid=""
tpm_pid=""
cleanup_install_test() {
    [ -n "$qpid" ] && $SUDO_CMD kill "$qpid" 2>/dev/null || true
    [ -n "$tpm_pid" ] && $SUDO_CMD kill "$tpm_pid" 2>/dev/null || true
    [ -n "$lo" ] && $SUDO_CMD losetup -d "$lo" 2>/dev/null || true
    [ -n "$lo_luks" ] && $SUDO_CMD losetup -d "$lo_luks" 2>/dev/null || true
    rm -f "$luks_disk" "$luks_vars" "$mok_der"
    $SUDO_CMD rm -rf "$tpm_dir"
}
trap cleanup_install_test EXIT

target=("$image")
storage=(-v /var/lib/containers:/var/lib/containers)
source_ref="containers-storage:localhost/$image"
if [[ -n ${MERCURY_ROOTFS:-} ]]; then
    target=(--rootfs "$MERCURY_ROOTFS:O")
    storage=(-v "${MERCURY_OCI:?}:/run/mercury-oci:ro")
    source_ref=oci:/run/mercury-oci:latest
fi

# When testing a signed image and Secure Boot OVMF + virt-fw-vars are present,
# boot the installed disks under real Secure Boot with the image's MOK enrolled.
sb_active=0
sb_code=${OVMF_CODE:-/usr/share/OVMF/OVMF_CODE_4M.secboot.fd}
sb_template=${OVMF_VARS:-/usr/share/OVMF/OVMF_VARS_4M.fd}
mok_guid=605dab50-e046-4300-abb6-3dd810dd8b23
if command -v virt-fw-vars >/dev/null 2>&1 && [[ -r $sb_code && -r $sb_template ]]; then
    if $SUDO_CMD podman run --rm --entrypoint /bin/sh "${target[@]}" -ec \
        'test -s /usr/lib/bootc/kargs.d/20-lockdown.toml && cat /usr/lib/mercury/secure-boot/mercury-secure-boot.der' \
        >"$mok_der" 2>/dev/null && [[ -s $mok_der ]]; then
        sb_active=1
        OVMF_CODE=$sb_code
        virt-fw-vars -i "$sb_template" -o "$vars" --enroll-microsoft --sb --add-mok "$mok_guid" "$mok_der"
        cp "$vars" "$luks_vars"
    fi
fi
if (( ! sb_active )); then
    OVMF_CODE=$(prepare_firmware "$vars")
    cp "$vars" "$luks_vars"
fi

tpm_active=0
if (( sb_active )) && command -v swtpm >/dev/null 2>&1; then
    tpm_active=1
    mkdir -p "$tpm_dir"
fi

start_swtpm() {
    local sock="$tpm_dir/swtpm.sock"
    $SUDO_CMD rm -f "$sock"
    $SUDO_CMD swtpm socket --tpm2 --tpmstate "dir=$tpm_dir" \
        --ctrl "type=unixio,path=$sock" --log level=0 &
    tpm_pid=$!
    for _ in {1..50}; do
        [[ -S $sock ]] && return 0
        sleep 0.1
    done
    echo "FAIL: swtpm socket did not appear at $sock" >&2
    exit 1
}

stop_swtpm() {
    if [[ -n $tpm_pid ]]; then
        $SUDO_CMD kill "$tpm_pid" 2>/dev/null || true
        wait "$tpm_pid" 2>/dev/null || true
        tpm_pid=""
    fi
}

install_disk() {
    local device=$1
    shift
    $SUDO_CMD podman run -i --rm --privileged --pid=host --ipc=host \
        -v /dev:/dev "${storage[@]}" \
        --security-opt label=type:unconfined_t "${target[@]}" \
        /usr/libexec/mercury/mercury-install run \
        --disk "$device" --allow-loop --generic-image \
        --source-imgref "$source_ref" \
        --target-imgref ghcr.io/projectsolstice/mercury:latest \
        --no-wifi-handoff --json "$@"
}

stage_verify_unit() {
    local device=$1 encrypted=$2
    local luks_pass=${3:-}
    printf '%s' "$luks_pass" | $SUDO_CMD podman run -i --rm --privileged --pid=host --ipc=host \
        -v /dev:/dev \
        -v "${PWD}/scripts/vm/verify.sh:/run/mercury-install-verify.sh:ro" \
        -v "${PWD}/scripts/vm/verify.service:/run/mercury-install-verify.service:ro" \
        -e "EXPECT_SB=${sb_active}" \
        -e "EXPECT_LUKS=${encrypted}" \
        -e "EXPECT_TPM_ENROLL=$(( encrypted && tpm_active ))" \
        -e "DEV=${device}" \
        --security-opt label=type:unconfined_t \
        --entrypoint /bin/bash "${target[@]}" -euo pipefail -c '
            sysroot=/run/mercury-verify-sysroot
            deploy=/run/mercury-verify-deploy
            mapper=mercury-verify-luks
            root_block="${DEV}p2"
            mkdir -p "$sysroot" "$deploy"
            cleanup() {
                umount -R "$deploy" 2>/dev/null || true
                umount "$sysroot/boot/efi" 2>/dev/null || true
                umount "$sysroot" 2>/dev/null || true
                if [[ $EXPECT_LUKS == 1 ]]; then
                    cryptsetup close "$mapper" 2>/dev/null || true
                fi
                rmdir "$deploy" "$sysroot" 2>/dev/null || true
            }
            trap cleanup EXIT
            if [[ $EXPECT_LUKS == 1 ]]; then
                cryptsetup open --key-file - "${DEV}p2" "$mapper"
                root_block="/dev/mapper/$mapper"
            fi
            mount -t btrfs "$root_block" "$sysroot"
            mkdir -p "$sysroot/boot/efi"
            mount -t vfat "${DEV}p1" "$sysroot/boot/efi"
            bootc install mount --sysroot "$sysroot" --latest "$deploy"
            mkdir -p "$deploy/etc/systemd/system/graphical.target.wants"
            install -m 0755 /run/mercury-install-verify.sh "$deploy/etc/mercury-install-verify.sh"
            install -m 0644 /run/mercury-install-verify.service "$deploy/etc/systemd/system/mercury-install-verify.service"
            ln -sf ../mercury-install-verify.service "$deploy/etc/systemd/system/graphical.target.wants/mercury-install-verify.service"
            if [[ $EXPECT_SB == 1 ]]; then
                : >"$deploy/etc/mercury-expect-secure-boot"
                install -D -m 0644 /usr/lib/mercury/secure-boot/shimx64.efi "$sysroot/boot/efi/EFI/BOOT/BOOTX64.EFI"
                install -D -m 0644 /usr/lib/mercury/secure-boot/mmx64.efi "$sysroot/boot/efi/EFI/BOOT/mmx64.efi"
                install -D -m 0644 /usr/lib/systemd/boot/efi/systemd-bootx64.efi.signed "$sysroot/boot/efi/EFI/BOOT/grubx64.efi"
            fi
            [[ $EXPECT_LUKS == 1 ]] && : >"$deploy/etc/mercury-expect-luks"
            [[ $EXPECT_TPM_ENROLL == 1 ]] && : >"$deploy/etc/mercury-enroll-tpm2-test"
            # Keep agetty from hanging up or resetting the verifier tty at login.
            ln -sfn /dev/null "$deploy/etc/systemd/system/serial-getty@ttyS0.service"
            sync
        '
}

boot_and_verify() {
    local label=$1 img=$2 nvram=$3 serial_log=$4
    shift 4
    local qemu_args=(-enable-kvm -cpu host -m 4096 -smp 2)
    if (( sb_active )); then
        qemu_args+=(-machine q35,smm=on -global driver=cfi.pflash01,property=secure,value=on)
    else
        qemu_args+=(-machine q35)
    fi
    echo "==> Booting $label disk (Secure Boot=${sb_active}, serial log: $serial_log)..."
    $SUDO_CMD qemu-system-x86_64 "${qemu_args[@]}" \
        -drive if=pflash,format=raw,readonly=on,file="$OVMF_CODE" \
        -drive if=pflash,format=raw,file="$nvram" \
        -drive file="$img",format=raw,if=virtio \
        "$@" \
        -display none -serial file:"$serial_log" -monitor none &
    qpid=$!

    local deadline=$(( $(date +%s) + ${INSTALL_TEST_TIMEOUT:-600} ))
    # Match the same raw markers here and below. With pipefail, grep -q can
    # otherwise make a successful match look like a failure when sed gets SIGPIPE.
    while ! grep -Eaq 'MERCURY_INSTALL_VERIFY_(PASS|FAIL)' "$serial_log" 2>/dev/null; do
        if ! $SUDO_CMD kill -0 "$qpid" 2>/dev/null; then echo "FAIL: VM ($label) exited before verification completed" >&2; tail -80 "$serial_log" >&2; exit 1; fi
        if [ "$(date +%s)" -ge "$deadline" ]; then echo "FAIL: verification ($label) did not finish in time" >&2; tail -80 "$serial_log" >&2; exit 1; fi
        sleep 5
    done
    $SUDO_CMD kill "$qpid" 2>/dev/null || true
    wait "$qpid" 2>/dev/null || true
    qpid=""
    sed 's/\x1b\[[0-9;?]*[ -\/]*[@-~]//g' "$serial_log" | awk '/MERCURY_INSTALL_VERIFY_START/,/MERCURY_INSTALL_VERIFY_(PASS|FAIL)/'
    if grep -aq "MERCURY_INSTALL_VERIFY_FAIL" "$serial_log"; then
        echo "FAIL: runtime verification checks failed on $label installed image" >&2
        exit 1
    fi
}

lo=$($SUDO_CMD losetup -f --show -P "$disk")
echo "==> Installing $image (unencrypted) to $lo..."
install_disk "$lo" </dev/null
$SUDO_CMD losetup -d "$lo"; lo=""

fallocate -l 30G "$luks_disk"
lo_luks=$($SUDO_CMD losetup -f --show -P "$luks_disk")
echo "==> Installing $image (LUKS2) to $lo_luks..."
install_disk "$lo_luks" --encrypt --passphrase-fd 0 <<< 'mercury-test-passphrase'
$SUDO_CMD podman run --rm --privileged -v /dev:/dev "${target[@]}" cryptsetup isLuks "${lo_luks}p2"
part_type=$($SUDO_CMD blkid -p -s PART_ENTRY_TYPE -o value "${lo_luks}p2" | tr 'A-F' 'a-f')
if [[ $part_type != "4f68bce3-e8cd-4db1-96e7-fbcaf984b709" ]]; then
    echo "FAIL: LUKS2 root partition has unexpected GPT type GUID: $part_type" >&2
    exit 1
fi
esp_mnt=$(mktemp -d)
$SUDO_CMD mount -o ro "${lo_luks}p1" "$esp_mnt"
esp_uki=$($SUDO_CMD find "$esp_mnt/EFI/Linux" -maxdepth 2 -type f -name '*.efi' ! -name '*.addon.efi' 2>/dev/null | head -n1 || true)
if [[ -z $esp_uki ]]; then
    echo "FAIL: LUKS2 install did not install a UKI under ESP/EFI/Linux" >&2
    $SUDO_CMD find "$esp_mnt" -maxdepth 4 >&2 || true
    $SUDO_CMD umount "$esp_mnt"; rmdir "$esp_mnt"
    exit 1
fi
$SUDO_CMD umount "$esp_mnt"; rmdir "$esp_mnt"
echo "==> Staging runtime verification unit on LUKS2 disk..."
stage_verify_unit "$lo_luks" 1 'mercury-test-passphrase'
$SUDO_CMD losetup -d "$lo_luks"; lo_luks=""

# Read every composefs object on the host before booting: fs-verity
# turns a corrupted block into EIO, which separates install-time damage
# from damage the installed system does at runtime.
echo "==> Verifying composefs objects on the installed disk..."
lo=$($SUDO_CMD losetup -f --show -P -r "$disk")
mnt=$(mktemp -d)
if $SUDO_CMD mount -o ro "${lo}p2" "$mnt"; then
    total=$($SUDO_CMD find "$mnt" -path '*/composefs/objects/*' -type f | wc -l)
    bad=$($SUDO_CMD find "$mnt" -path '*/composefs/objects/*' -type f -print0 \
        | $SUDO_CMD xargs -0 -r -n 256 cat 2>&1 >/dev/null | grep -c 'Input/output error' || true)
    echo "    ${total} objects, ${bad} unreadable"
    $SUDO_CMD umount "$mnt"
else
    echo "    could not mount ${lo}p2" >&2
fi
rmdir "$mnt"
$SUDO_CMD losetup -d "$lo"; lo=""

echo "==> Staging runtime verification unit on unencrypted disk..."
lo=$($SUDO_CMD losetup -f --show -P "$disk")
stage_verify_unit "$lo" 0
$SUDO_CMD losetup -d "$lo"; lo=""

boot_and_verify "unencrypted" "$disk" "$vars" "$log"
if (( tpm_active )); then
    tpm_qemu_args=(
        -chardev "socket,id=chrtpm,path=$tpm_dir/swtpm.sock"
        -tpmdev emulator,id=tpm0,chardev=chrtpm
        -device tpm-tis,tpmdev=tpm0
    )
    start_swtpm
    boot_and_verify "LUKS2 (passphrase + TPM2 enroll)" "$luks_disk" "$luks_vars" "$luks_log" \
        "${tpm_qemu_args[@]}" \
        -smbios "type=11,value=io.systemd.credential:cryptsetup.passphrase=mercury-test-passphrase"
    stop_swtpm
    start_swtpm
    boot_and_verify "LUKS2 (TPM2 PCR 11+7 auto-unlock)" "$luks_disk" "$luks_vars" "$luks_tpm_log" \
        "${tpm_qemu_args[@]}"
    stop_swtpm
else
    boot_and_verify "LUKS2" "$luks_disk" "$luks_vars" "$luks_log" \
        -smbios "type=11,value=io.systemd.credential:cryptsetup.passphrase=mercury-test-passphrase"
fi
rm -f "$luks_disk"
echo "PASS: unencrypted and LUKS2 UKI installs boot to graphical.target + OOBE on composefs and pass all runtime checks"
