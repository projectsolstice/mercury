#!/usr/bin/env bash
# The real install path: exercises mercury-install (GPT + ESP + btrfs +
# bootc install to-filesystem) for both unencrypted and LUKS2 installs,
# and boots the unencrypted disk under UEFI to verify composefs,
# graphical.target, and first-boot OOBE activation. Needs
# qemu-system-x86_64, OVMF and KVM. INSTALL_TEST_TIMEOUT is in seconds.
set -euo pipefail
disk="${base_dir}/install-test.raw"
luks_disk="${base_dir}/install-test-luks.raw"
log="${base_dir}/install-test-serial.log"
vars="${base_dir}/install-test-vars.fd"
rm -f "$disk" "$luks_disk" "$log" "$vars"
source scripts/vm/firmware.sh
OVMF_CODE=$(prepare_firmware "$vars")
fallocate -l 30G "$disk"

lo=""
lo_luks=""
qpid=""
cleanup_install_test() {
    [ -n "$qpid" ] && $SUDO_CMD kill "$qpid" 2>/dev/null || true
    [ -n "$lo" ] && $SUDO_CMD losetup -d "$lo" 2>/dev/null || true
    [ -n "$lo_luks" ] && $SUDO_CMD losetup -d "$lo_luks" 2>/dev/null || true
    rm -f "$luks_disk"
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

lo=$($SUDO_CMD losetup -f --show -P "$disk")
echo "==> Installing $image (unencrypted) to $lo..."
install_disk "$lo" --extra-karg console=ttyS0 --extra-karg ignore_loglevel \
    --extra-karg systemd.show_status=true --extra-karg systemd.log_target=console </dev/null
$SUDO_CMD losetup -d "$lo"; lo=""

fallocate -l 30G "$luks_disk"
lo_luks=$($SUDO_CMD losetup -f --show -P "$luks_disk")
echo "==> Installing $image (LUKS2) to $lo_luks..."
install_disk "$lo_luks" --encrypt --passphrase-fd 0 <<< 'mercury-test-passphrase'
$SUDO_CMD podman run --rm --privileged -v /dev:/dev "${target[@]}" cryptsetup isLuks "${lo_luks}p2"
esp_mnt=$(mktemp -d)
$SUDO_CMD mount -o ro "${lo_luks}p1" "$esp_mnt"
if ! $SUDO_CMD grep -rqs "rd.luks.name=" "$esp_mnt/loader/entries"; then
    $SUDO_CMD umount "$esp_mnt"; rmdir "$esp_mnt"
    echo "FAIL: LUKS2 install did not write rd.luks.name= to ESP loader entries" >&2
    exit 1
fi
$SUDO_CMD umount "$esp_mnt"; rmdir "$esp_mnt"
echo "PASS: mercury-install LUKS2 volume and rd.luks.name= BLS entry verified"
$SUDO_CMD losetup -d "$lo_luks"; lo_luks=""
rm -f "$luks_disk"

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

# Inject a temporary oneshot verification unit into the throwaway installed
# disk's writable /etc via `bootc install mount` (composefs-native has no
# /ostree/deploy) so a single UEFI boot exercises both the real install
# (composefs + OOBE) and all runtime service/config/homed assertions.
echo "==> Staging runtime verification unit on installed disk..."
lo=$($SUDO_CMD losetup -f --show -P "$disk")
$SUDO_CMD podman run --rm --privileged --pid=host --ipc=host \
    -v /dev:/dev \
    -v "${PWD}/scripts/vm/verify.sh:/run/mercury-install-verify.sh:ro" \
    -v "${PWD}/scripts/vm/verify.service:/run/mercury-install-verify.service:ro" \
    --security-opt label=type:unconfined_t \
    --entrypoint /bin/bash "${target[@]}" -euo pipefail -c '
        sysroot=/run/mercury-verify-sysroot
        deploy=/run/mercury-verify-deploy
        mkdir -p "$sysroot" "$deploy"
        cleanup() {
            umount -R "$deploy" 2>/dev/null || true
            umount "$sysroot/boot/efi" 2>/dev/null || true
            umount "$sysroot" 2>/dev/null || true
            rmdir "$deploy" "$sysroot" 2>/dev/null || true
        }
        trap cleanup EXIT
        mount -t btrfs "'"${lo}p2"'" "$sysroot"
        mkdir -p "$sysroot/boot/efi"
        mount -t vfat "'"${lo}p1"'" "$sysroot/boot/efi"
        bootc install mount --sysroot "$sysroot" --latest "$deploy"
        mkdir -p "$deploy/etc/systemd/system/graphical.target.wants"
        install -m 0755 /run/mercury-install-verify.sh "$deploy/etc/mercury-install-verify.sh"
        install -m 0644 /run/mercury-install-verify.service "$deploy/etc/systemd/system/mercury-install-verify.service"
        ln -sf ../mercury-install-verify.service "$deploy/etc/systemd/system/graphical.target.wants/mercury-install-verify.service"
        # Keep agetty from hanging up or resetting the verifier tty at login.
        ln -sfn /dev/null "$deploy/etc/systemd/system/serial-getty@ttyS0.service"
        sync
    '
$SUDO_CMD losetup -d "$lo"; lo=""

echo "==> Booting the installed disk (serial log: $log)..."
$SUDO_CMD qemu-system-x86_64 -enable-kvm -machine q35 -cpu host -m 4096 -smp 2 \
    -drive if=pflash,format=raw,readonly=on,file="$OVMF_CODE" \
    -drive if=pflash,format=raw,file="$vars" \
    -drive file="$disk",format=raw,if=virtio \
    -display none -serial file:"$log" -monitor none &
qpid=$!

deadline=$(( $(date +%s) + ${INSTALL_TEST_TIMEOUT:-600} ))
# Match the same raw markers here and below. With pipefail, grep -q can
# otherwise make a successful match look like a failure when sed gets SIGPIPE.
while ! grep -Eaq 'MERCURY_INSTALL_VERIFY_(PASS|FAIL)' "$log" 2>/dev/null; do
    if ! $SUDO_CMD kill -0 "$qpid" 2>/dev/null; then echo "FAIL: VM exited before verification completed" >&2; tail -80 "$log" >&2; exit 1; fi
    if [ "$(date +%s)" -ge "$deadline" ]; then echo "FAIL: verification did not finish in time" >&2; tail -80 "$log" >&2; exit 1; fi
    sleep 5
done
sed 's/\x1b\[[0-9;?]*[ -\/]*[@-~]//g' "$log" | awk '/MERCURY_INSTALL_VERIFY_START/,/MERCURY_INSTALL_VERIFY_(PASS|FAIL)/'
if grep -aq "MERCURY_INSTALL_VERIFY_FAIL" "$log"; then
    echo "FAIL: runtime verification checks failed on installed image" >&2
    exit 1
fi
if ! grep -aq "Queued start job for default target graphical.target" "$log"; then
    echo "FAIL: the default target is not graphical.target" >&2
    exit 1
fi
if ! grep -m1 "Kernel command line:" "$log" | grep -q "composefs"; then
    echo "FAIL: booted without a composefs= digest; not the composefs backend" >&2
    grep -m1 "Kernel command line:" "$log" >&2 || true
    exit 1
fi
if ! grep -aq "mercury-oobe-state: mode=oobe" "$log"; then
    echo "FAIL: fresh install did not activate OOBE mode" >&2
    tail -50 "$log" >&2
    exit 1
fi
if grep -a "fs-verity.*FILE CORRUPTED" "$log" >&2; then
    echo "FAIL: composefs objects failed fs-verity checks" >&2
    exit 1
fi
echo "PASS: installed image boots to graphical.target + OOBE on composefs and passes all runtime checks"
