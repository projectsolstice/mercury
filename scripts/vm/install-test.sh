#!/usr/bin/env bash
# Install a Mercury image onto unencrypted and LUKS2 virtual disks, verify
# composefs objects on the host, and boot both under QEMU (with Secure Boot
# + swtpm PCR 11+7 auto-unlock when the image is signed).
set -euo pipefail
source scripts/vm/firmware.sh

disk="${disk:-${base_dir:-.}/install-test.raw}"
image="${image:-mercury}"
SUDO_CMD=${SUDO_CMD:-}
vars="${disk}.vars.fd"
luks_disk="${disk%.raw}-luks.raw"
luks_vars="${luks_disk}.vars.fd"
log="${disk%.raw}-serial.log"
luks_log="${disk%.raw}-luks-serial.log"
luks_tpm_log="${disk%.raw}-luks-tpm-serial.log"
lo=""
lo_luks=""
tpm_dir=""
tpm_pid=""

stop_swtpm() {
    if [[ -n $tpm_pid ]]; then
        $SUDO_CMD kill "$tpm_pid" 2>/dev/null || true
        wait "$tpm_pid" 2>/dev/null || true
        tpm_pid=""
    fi
}

cleanup() {
    stop_swtpm
    [ -n "$tpm_dir" ] && $SUDO_CMD rm -rf "$tpm_dir" 2>/dev/null || true
    [ -n "$lo" ] && $SUDO_CMD losetup -d "$lo" 2>/dev/null || true
    [ -n "$lo_luks" ] && $SUDO_CMD losetup -d "$lo_luks" 2>/dev/null || true
    rm -f "$vars" "$luks_vars" "$luks_disk" "${mok_der:-}"
}
trap cleanup EXIT

rm -f "$disk" "$vars" "$luks_disk" "$luks_vars" "$log" "$luks_log" "$luks_tpm_log"
fallocate -l 30G "$disk"

oci_dir="${MERCURY_OCI:-}"
rootfs_dir="${MERCURY_ROOTFS:-}"
if [ -n "$oci_dir" ]; then
    oci_dir="$($SUDO_CMD realpath "$oci_dir")"
    rootfs_dir="$($SUDO_CMD realpath "$rootfs_dir")"
    storage=(-v "${oci_dir}:/run/source-oci:ro")
    target=(--rootfs "${rootfs_dir}:O")
    source_ref="oci:/run/source-oci:latest"
else
    storage=(-v /var/lib/containers:/var/lib/containers:ro)
    target=("localhost/${image}")
    source_ref="containers-storage:localhost/${image}"
fi

sb_active=0
tpm_active=0
sb_code=$(secboot_ovmf_code)
sb_template=$(secboot_ovmf_vars)
mok_der=""
if [[ -n $rootfs_dir ]] && $SUDO_CMD test -s "$rootfs_dir/usr/lib/mercury/secure-boot/mercury-secure-boot.der"; then
    mok_der=$(mktemp)
    $SUDO_CMD cat "$rootfs_dir/usr/lib/mercury/secure-boot/mercury-secure-boot.der" >"$mok_der"
fi

if [[ -n $mok_der ]]; then
    if [[ -r $sb_code && -r $sb_template ]] && command -v virt-fw-vars >/dev/null 2>&1; then
        prepare_secboot_vars "$vars" --add-mok "$MOK_GUID" "$mok_der"
        cp "$vars" "$luks_vars"
        OVMF_CODE="$sb_code"
        sb_active=1
        if command -v swtpm >/dev/null 2>&1 && $SUDO_CMD test -s "$rootfs_dir/usr/lib/systemd/tpm2-pcr-public-key.pem"; then
            tpm_active=1
            tpm_dir=$(mktemp -d)
        elif [[ ${REQUIRE_SECURE_BOOT:-0} == 1 ]]; then
            echo "FAIL: REQUIRE_SECURE_BOOT=1 requires swtpm and /usr/lib/systemd/tpm2-pcr-public-key.pem" >&2
            exit 1
        fi
    elif [[ ${REQUIRE_SECURE_BOOT:-0} == 1 ]]; then
        echo "FAIL: REQUIRE_SECURE_BOOT=1 but OVMF/virt-fw-vars unavailable" >&2
        exit 1
    fi
fi
if (( ! sb_active )); then
    if [[ ${REQUIRE_SECURE_BOOT:-0} == 1 ]]; then
        echo "FAIL: REQUIRE_SECURE_BOOT=1 but Secure Boot could not be enabled" >&2
        exit 1
    fi
    OVMF_CODE=$(prepare_firmware "$vars")
    cp "$vars" "$luks_vars"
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
        -v "${PWD}/scripts/vm/verify.py:/run/mercury-install-verify.py:ro" \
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
            install -m 0755 /run/mercury-install-verify.py "$deploy/etc/mercury-install-verify.py"
            install -m 0644 /run/mercury-install-verify.service "$deploy/etc/systemd/system/mercury-install-verify.service"
            ln -sf ../mercury-install-verify.service "$deploy/etc/systemd/system/graphical.target.wants/mercury-install-verify.service"
            [[ $EXPECT_SB == 1 ]] && : >"$deploy/etc/mercury-expect-secure-boot"
            [[ $EXPECT_LUKS == 1 ]] && : >"$deploy/etc/mercury-expect-luks"
            [[ $EXPECT_TPM_ENROLL == 1 ]] && : >"$deploy/etc/mercury-enroll-tpm2-test"
            ln -sfn /dev/null "$deploy/etc/systemd/system/serial-getty@ttyS0.service"
            sync
        '
}

boot_and_verify() {
    local label=$1 img=$2 nvram=$3 serial_log=$4
    shift 4
    local qemu_args=(-enable-kvm -cpu host -m 4096 -smp 2 -no-reboot)
    if (( sb_active )); then
        qemu_args+=(-machine q35,smm=on -global driver=cfi.pflash01,property=secure,value=on)
    else
        qemu_args+=(-machine q35)
    fi
    echo "==> Booting $label disk (Secure Boot=${sb_active}, serial log: $serial_log)..."
    local rc=0
    $SUDO_CMD timeout "${INSTALL_TEST_TIMEOUT:-600}" qemu-system-x86_64 "${qemu_args[@]}" \
        -drive if=pflash,format=raw,readonly=on,file="$OVMF_CODE" \
        -drive if=pflash,format=raw,file="$nvram" \
        -drive file="$img",format=raw,if=virtio \
        "$@" \
        -display none -serial file:"$serial_log" -monitor none || rc=$?

    if [[ $rc -eq 124 ]]; then
        echo "FAIL: verification ($label) timed out" >&2
        tail -80 "$serial_log" >&2 || true
        exit 1
    fi
    if ! grep -Eaq 'MERCURY_INSTALL_VERIFY_(PASS|FAIL)' "$serial_log" 2>/dev/null; then
        echo "FAIL: VM ($label) exited ($rc) before verification completed" >&2
        tail -80 "$serial_log" >&2 || true
        exit 1
    fi
    sed 's/\x1b\[[0-9;?]*[ -\/]*[@-~]//g' "$serial_log" \
        | awk '/MERCURY_INSTALL_VERIFY_START/,/MERCURY_INSTALL_VERIFY_(PASS|FAIL)/'
    if ! grep -aq "MERCURY_INSTALL_VERIFY_PASS" "$serial_log"; then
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

# Read every composefs object on the host before booting: fs-verity turns a
# corrupted block into EIO, separating install-time damage from runtime damage.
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
