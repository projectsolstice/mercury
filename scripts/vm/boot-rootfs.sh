#!/usr/bin/env bash
# Boot a disposable umoci extraction. Only the PR runner uses this tree.
set -euo pipefail
root=${1:?rootfs}
logs=${2:?log directory}
limit=${3:?timeout}
work=$(mktemp -d)
serial="$logs/console.txt"
qemu_pid=
fs_pid=
cleanup() {
    local status=$?
    set +e
    for pid in "$qemu_pid" "$fs_pid"; do
        [[ -n $pid ]] || continue
        kill "$pid" 2>/dev/null
        wait "$pid" 2>/dev/null
    done
    if (( status )); then
        tail -n 150 "$serial" "$logs/virtiofsd.log"
    fi
    rm -rf "$work"
    exit "$status"
}
trap cleanup EXIT
kernels=("$root"/usr/lib/modules/*/vmlinuz)
[[ ${#kernels[@]} == 1 && -s ${kernels[0]} ]]
cp "${kernels[0]%/*}/initramfs.img" "$work/initrd"

# Attach a single systemd mount to initrd-root-fs.target. With no root=
# argument, the initramfs doesn't try to discover a second block-device root.
units="$work/extra/usr/lib/systemd/system"
mkdir -p "$units/initrd-root-fs.target.requires"
cat >"$units/sysroot.mount" <<'UNIT'
[Unit]
DefaultDependencies=no
Before=initrd-root-fs.target
ConditionPathExists=/etc/initrd-release

[Mount]
What=mercury
Where=/sysroot
Type=virtiofs
Options=rw
UNIT
ln -s ../sysroot.mount "$units/initrd-root-fs.target.requires/sysroot.mount"
size=$(stat -c %s "$work/initrd")
truncate -s "$(( (size + 3) / 4 * 4 ))" "$work/initrd"
(cd "$work/extra" && find usr -print0 | cpio --null -o -H newc) >>"$work/initrd"

# Use the same guest checks as the installed VM, without a network or SSH.
system="$root/etc/systemd/system"
mkdir -p "$system/graphical.target.wants"
install -m755 scripts/vm/verify.sh "$root/etc/mercury-install-verify.sh"
install -m644 scripts/vm/verify.service "$system/mercury-install-verify.service"
sed -i '/^ExecStart=/s/$/ --ephemeral/' "$system/mercury-install-verify.service"
ln -sf ../mercury-install-verify.service "$system/graphical.target.wants/"
ln -sf /dev/null "$system/serial-getty@ttyS0.service"

daemon=$(command -v virtiofsd || find /usr/lib /usr/libexec -name virtiofsd -executable -print -quit)
[[ -x $daemon ]]
"$daemon" --shared-dir "$root" --socket-path "$work/fs.sock" --xattr >"$logs/virtiofsd.log" 2>&1 &
fs_pid=$!
for _ in {1..100}; do
    [[ -S "$work/fs.sock" ]] && break
    kill -0 "$fs_pid"
    sleep .1
done
[[ -S "$work/fs.sock" ]]
# As in the local bcvk test, request a VESA framebuffer for simpledrm.
# Headless QEMU otherwise starts in VGA text mode with no DRM device for niri.
qemu-system-x86_64 -vga std -enable-kvm -machine q35,memory-backend=mem -cpu host -smp 4 -m 4096 \
    -object memory-backend-memfd,id=mem,size=4096M,share=on \
    -chardev socket,id=fs,path="$work/fs.sock" -device vhost-user-fs-pci,chardev=fs,tag=mercury \
    -kernel "${kernels[0]}" -initrd "$work/initrd" \
    -append 'vga=791 console=tty0 console=ttyS0 rw selinux=0 mercury.oobe=0 systemd.show_status=true systemd.log_target=console systemd.mask=bootloader-update.service systemd.mask=systemd-journal-flush.service' \
    -nic none -display none -serial "file:$serial" -monitor none -no-reboot &
qemu_pid=$!
deadline=$((SECONDS + limit))
until grep -aqE 'MERCURY_INSTALL_VERIFY_(PASS|FAIL)' "$serial" 2>/dev/null; do
    kill -0 "$qemu_pid"
    (( SECONDS < deadline )) || { echo "VM verification timed out" >&2; exit 1; }
    sleep 1
done
sed -n '/MERCURY_INSTALL_VERIFY_START/,/MERCURY_INSTALL_VERIFY_\(PASS\|FAIL\)/p' "$serial"
grep -aq MERCURY_INSTALL_VERIFY_PASS "$serial"
