#!/usr/bin/env bash
# Prepare hosted runners after the signing key has been removed.
set -euo pipefail
pkgs=(qemu-system-x86 ovmf python3-venv umoci cpio)
case "$SIGN" in
    true) pkgs+=(busybox-static dosfstools mtools) ;;
    false) pkgs+=(virtiofsd) ;;
    *) echo "Unexpected SIGN value: $SIGN" >&2; exit 1 ;;
esac
sudo apt-get -o Acquire::Retries=3 update
sudo apt-get -o Acquire::Retries=3 install -y "${pkgs[@]}"

# Test the same enrollment command on PRs without access to the signing key.
venv="$RUNNER_TEMP/firmware"
python3 -m venv "$venv"
"$venv/bin/python" -m pip install "virt-firmware==${VIRT_FIRMWARE_VERSION:?}"
PATH="$venv/bin:$PATH" bash scripts/secure_boot_test.sh --check-tooling
