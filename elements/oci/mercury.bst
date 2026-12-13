# Cached base (oci/mercury-base.bst) + boot layer (oci/layers/boot.bst) as one additive top layer.
kind: script

build-depends:
  - build-tools/sandbox-tools.bst
  - gnome-build-meta.bst:freedesktop-sdk.bst:components/oci-builder.bst
  - filename: oci/mercury-base.bst
    config:
      location: /base
  - filename: oci/layers/boot.bst
    config:
      location: /boot-layer
  - filename: oci/chunkah/boot.bst
    config:
      location: /ownership
  - filename: oci/oci-append-layer-tool.bst
    config:
      location: /append-tool

variables:
  efi-arch: x64

config:
  commands:
    - |
      python3 /append-tool/oci-append-tool/oci_append_layer.py \
        --base /base --upper /boot-layer --output "%{install-root}" \
        --comment "Import Mercury boot layer" \
        --base-manifest /base/.mercury/ownership.tsv \
        --upper-manifest /ownership/ownership/manifest.tsv \
        --manifest-out "%{install-root}/.mercury/ownership.tsv" \
        --allow-prefix /usr/lib/modules \
        --allow-prefix /usr/lib/mercury/secure-boot \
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
