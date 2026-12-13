#!/usr/bin/env bash
# Prepare hosted runners after the signing key has been removed.
set -euo pipefail
pkgs=(qemu-system-x86 ovmf python3-venv)
case "$SIGN" in
    true) pkgs+=(busybox-static cpio dosfstools mtools) ;;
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

[[ $SIGN == false ]] || exit 0
tarball="${RUNNER_TEMP}/bcvk.tar.gz"
curl -fsSL --retry 3 -o "$tarball" \
  "https://github.com/bootc-dev/bcvk/releases/download/${BCVK_VERSION}/bcvk-x86_64-unknown-linux-gnu.tar.gz"
echo "${BCVK_SHA256}  ${tarball}" | sha256sum -c -
tar -xzf "$tarball" -C "${RUNNER_TEMP}"
sudo install -m755 "${RUNNER_TEMP}/bcvk-x86_64-unknown-linux-gnu" /usr/local/bin/bcvk
bcvk --version
# bcvk entrypoint bind-mounts /run inside its container. Ubuntu
# confines podman containers with AppArmor containers-default
# profile, whose silent `deny mount` makes that fail with EACCES.
sudo mkdir -p /etc/containers/containers.conf.d
printf "[containers]\napparmor_profile = \"unconfined\"\n" \
  | sudo tee /etc/containers/containers.conf.d/50-bcvk-apparmor.conf
