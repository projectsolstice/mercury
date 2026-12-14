# Keep the prepared base in the output tree and add only validated boot files.
kind: script

build-depends:
  - build-tools/sandbox-tools.bst
  - freedesktop-sdk.bst:components/python3.bst
  - filename: oci/mercury-base.bst
    config:
      location: "%{install-root}"
  - filename: oci/layers/boot.bst
    config:
      location: "%{install-root}/boot-layer"
  - filename: oci/chunkah/boot.bst
    config:
      location: /ownership
  - filename: oci/rootfs-tool.bst
    config:
      location: /tool

variables:
  efi-arch: x64

config:
  commands:
    - |
      python3 /tool/image_rootfs.py merge "%{install-root}" \
        /ownership/ownership/manifest.tsv \
        --allow-prefix /usr/lib/modules \
        --allow-prefix /usr/lib/mercury/secure-boot \
        --allow-prefix "%{indep-libdir}/systemd/tpm2-pcr-public-key.pem" \
        --allow-prefix "%{indep-libdir}/systemd/boot/efi/systemd-boot%{efi-arch}.efi.signed" \
        --allow-prefix "%{libexecdir}/fwupd/efi/fwupd%{efi-arch}.efi.signed" \
        --allow-prefix /usr/lib/bootc/kargs.d/20-lockdown.toml \
        --allow-prefix /usr/libexec/mercury-secure-boot \
        --allow-prefix /usr/lib/systemd/system/mercury-secure-boot-update.service \
        --allow-prefix /usr/lib/systemd/system/multi-user.target.wants/mercury-secure-boot-update.service \
        --require-base-path /usr/bin/mokutil \
        --require-base-path /usr/bin/openssl \
        --require-base-path /usr/bin/efibootmgr \
        --require-base-path /usr/bin/bootctl \
        --require-base-path /usr/bin/systemd-cryptenroll \
        --require-base-path /usr/bin/od
