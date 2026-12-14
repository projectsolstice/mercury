#!/usr/bin/env bash
set -euo pipefail

VM_NAME="mercury-boot-test-$$"
TIMEOUT="${BOOT_TEST_TIMEOUT:-120}"
LOG_DIR="$(realpath -m "${BOOT_TEST_LOG_DIR:-logs/boot-test}")"
STATUS=1
mkdir -p "$LOG_DIR"

# On failure, show why: the end of the serial console and the errors the
# journal logged. Full logs stay in LOG_DIR.
report() {
    [ "$STATUS" -eq 0 ] && return
    $SUDO_CMD chmod -R a+rX "$LOG_DIR" 2>/dev/null || true
    # The VM runs inside a podman container; if that dies before QEMU
    # starts (bcvk's entrypoint runs in the image's userspace), only its
    # own log says why.
    echo "==> VM container state:"
    $SUDO_CMD podman ps -a --filter "name=${VM_NAME}" --format '{{.Names}} {{.Status}}' || true
    echo "==> VM container log (last 100 lines):"
    $SUDO_CMD podman logs "$VM_NAME" 2>&1 | tail -n 100 | tee "$LOG_DIR/container.log" || true
    if [ -s "$LOG_DIR/console.txt" ]; then
        echo "==> Last 150 lines of the VM console:"
        tail -n 150 "$LOG_DIR/console.txt"
    fi
    if [ -s "$LOG_DIR/journal.json" ]; then
        echo "==> Journal errors (priority <= 3):"
        jq -r 'select((.PRIORITY // "6" | tonumber) <= 3) | "\(.SYSLOG_IDENTIFIER // ._COMM // "?"): \(.MESSAGE)"' \
            "$LOG_DIR/journal.json" 2>/dev/null | tail -n 80 || true
    fi
    echo "==> Full logs: $LOG_DIR"
}
cleanup() {
    report
    echo "==> Tearing down VM ${VM_NAME}..."
    $SUDO_CMD bcvk ephemeral rm -f "$VM_NAME" 2>/dev/null || true
}
trap cleanup EXIT

echo "==> boot-test: launching ephemeral VM (timeout: ${TIMEOUT}s)..."
# No --rm: cleanup removes the container after report has read its log.
$SUDO_CMD bcvk ephemeral run -d -K \
    --memory "${vm_ram}M" \
    --vcpus "${vm_cpus}" \
    --name "$VM_NAME" \
    --log-dir "journal,console=${LOG_DIR}/" \
    --karg console=tty0 \
    --karg console=ttyS0 \
    --karg systemd.show_status=true \
    --karg systemd.log_target=console \
    --karg systemd.ssh_listen=22 \
    --karg mercury.oobe=0 \
    --karg vga=791 \
    --systemd-units "$(realpath files/boot-test)" \
    "localhost/${image}"
# Test VM only, never the image: Mercury enables no network sshd and
# ships no host keys. systemd.ssh_listen=22 makes systemd-ssh-generator
# listen on TCP 22 (bcvk's port; by default it uses only AF_VSOCK and
# AF_UNIX), and files/boot-test injects a unit that runs ssh-keygen -A.

# Wait for SSH to become available. Each attempt gets its own time limit:
# an attempt against a half-up guest can otherwise block forever.
vm_ssh() { $SUDO_CMD timeout 30 bcvk ephemeral ssh "$VM_NAME" -- "$@"; }
# SSH starts before the boot transaction finishes. Ignore connection errors,
# pty carriage returns and SSH warnings until systemd reports a final state.
START=$SECONDS
while :; do
    STATE=$(vm_ssh systemctl is-system-running 2>/dev/null | tail -n1 | tr -d '[:space:]' || true)
    case "$STATE" in running|degraded|maintenance) break ;; esac
    if (( SECONDS - START >= TIMEOUT )); then
        echo "FAIL: boot timed out after ${TIMEOUT}s (last state: ${STATE:-SSH unavailable})" >&2
        vm_ssh systemctl list-jobs --no-pager || true
        exit 1
    fi
    sleep 5
done
echo "==> Boot finished after ~$((SECONDS - START))s: ${STATE}"
vm_ssh systemctl --failed --no-pager --no-legend || true
# greetd's greeter writes its pre-compositor errors to tty1, which the
# logs never see; dump that screen from the VT's text buffer.
if vm_ssh systemctl is-failed --quiet greetd.service; then
    echo "==> greetd failed; tty1 shows:"
    vm_ssh 'cols=$(stty -F /dev/tty1 size | cut -d" " -f2); fold -w "$cols" /dev/vcs1 | sed "s/ *$//" | grep -v "^$"' || true
fi

echo "==> Checking critical services..."
if vm_ssh python3 - --ephemeral < scripts/vm/verify.py; then
    STATUS=0
fi
exit "$STATUS"
