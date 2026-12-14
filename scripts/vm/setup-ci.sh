#!/usr/bin/env bash
# Install VM and firmware tooling on hosted runners (runs after the signing key is removed).
set -euo pipefail
pkgs=(qemu-system-x86 ovmf python3-venv umoci cpio)
case "$SIGN" in
    true) pkgs+=(busybox-static dosfstools mtools swtpm) ;;
    false) pkgs+=(virtiofsd) ;;
    *) echo "Unexpected SIGN value: $SIGN" >&2; exit 1 ;;
esac
sudo apt-get -o Acquire::Retries=3 update
sudo apt-get -o Acquire::Retries=3 install -y "${pkgs[@]}"

# Verify virt-fw-vars enrollment on PRs using the public module cert.
venv="$RUNNER_TEMP/firmware"
python3 -m venv "$venv"
"$venv/bin/python" -m pip install "virt-firmware==${VIRT_FIRMWARE_VERSION:?}"
PATH="$venv/bin:$PATH" bash scripts/secure_boot_test.sh --check-tooling
