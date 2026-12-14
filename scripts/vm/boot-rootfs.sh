#!/usr/bin/env bash
# Boot an unpacked rootfs over virtiofs (used by PR CI; mutates the tree in place).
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
        for log in "$serial" "$logs/virtiofsd.log"; do
            [[ -s $log ]] && tail -n 150 "$log"
        done
    fi
    rm -rf "$work"
    exit "$status"
}
trap cleanup EXIT
shopt -s nullglob
ukis=()
for f in "$root"/boot/EFI/Linux/*.efi; do
    [[ -f $f && $f != *.addon.efi ]] && ukis+=("$f")
done
shopt -u nullglob
if [[ ${#ukis[@]} == 1 && -s ${ukis[0]} ]]; then
    kernel_path="$work/vmlinuz"
    python3 -I scripts/uki_pe.py "${ukis[0]}" .linux "$kernel_path"
    python3 -I scripts/uki_pe.py "${ukis[0]}" .initrd "$work/initrd"
else
    kernels=("$root"/usr/lib/modules/*/vmlinuz)
    [[ ${#kernels[@]} == 1 && -s ${kernels[0]} ]]
    kernel_path="${kernels[0]}"
    cp "${kernels[0]%/*}/initramfs.img" "$work/initrd"
fi

# Mount virtiofs on /sysroot in the initramfs (no root= arg, so systemd skips block-device discovery).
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

# Run the same guest checks as install-test, reporting over serial.
system="$root/etc/systemd/system"
mkdir -p "$system/graphical.target.wants" "$system/mercury-install-verify.service.d"
install -m755 scripts/vm/verify.sh "$root/etc/mercury-install-verify.sh"
install -m644 scripts/vm/verify.service "$system/mercury-install-verify.service"
cat >"$system/mercury-install-verify.service.d/ephemeral.conf" <<'DROPIN'
[Service]
ExecStart=
ExecStart=/bin/bash /etc/mercury-install-verify.sh --ephemeral
DROPIN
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
cpus=${vm_cpus:-4}
ram=${vm_ram:-4096}
# Request a VESA framebuffer for simpledrm (headless QEMU otherwise starts in
# VGA text mode with no DRM device for niri). Mask bootloader-update (no ESP)
# and journal-flush (unnecessary over ephemeral virtiofs).
qemu-system-x86_64 -vga std -enable-kvm -machine q35,memory-backend=mem -cpu host -smp "$cpus" -m "$ram" \
    -object "memory-backend-memfd,id=mem,size=${ram}M,share=on" \
    -chardev socket,id=fs,path="$work/fs.sock" -device vhost-user-fs-pci,chardev=fs,tag=mercury \
    -kernel "$kernel_path" -initrd "$work/initrd" \
    -append 'vga=791 console=tty0 console=ttyS0 rw selinux=0 mercury.oobe=0 systemd.show_status=true systemd.log_target=console systemd.mask=bootloader-update.service systemd.mask=systemd-journal-flush.service' \
    -nic none -display none -serial "file:$serial" -monitor none -no-reboot &
qemu_pid=$!
deadline=$((SECONDS + limit))
until grep -aqE 'MERCURY_INSTALL_VERIFY_(PASS|FAIL)' "$serial" 2>/dev/null; do
    if ! kill -0 "$qemu_pid" 2>/dev/null; then
        echo "FAIL: VM exited before verification completed" >&2
        exit 1
    fi
    (( SECONDS < deadline )) || { echo "VM verification timed out" >&2; exit 1; }
    sleep 1
done
sed -n '/MERCURY_INSTALL_VERIFY_START/,/MERCURY_INSTALL_VERIFY_\(PASS\|FAIL\)/p' "$serial"
grep -aq MERCURY_INSTALL_VERIFY_PASS "$serial"
