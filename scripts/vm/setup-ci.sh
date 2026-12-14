#!/usr/bin/env bash
# Install VM and firmware tooling on hosted runners (runs in parallel with Chunkah packing).
set -euo pipefail
pkgs=(qemu-system-x86 ovmf python3-venv umoci busybox-static dosfstools mtools swtpm)
sudo apt-get -o Acquire::Retries=3 update
sudo apt-get -o Acquire::Retries=3 install -y "${pkgs[@]}"

venv="$RUNNER_TEMP/firmware"
python3 -m venv "$venv"
"$venv/bin/python" -m pip install "virt-firmware==${VIRT_FIRMWARE_VERSION:?}"
PATH="$venv/bin:$PATH" bash scripts/secure_boot_test.sh --check-tooling
