# The image without its boot layer. Nothing here depends on
# secure_boot_signing, so a signing pass can reuse this artifact from the cache.
kind: script

build-depends:
  - gnome-build-meta.bst:freedesktop-sdk.bst:components/fakecap.bst
  - freedesktop-sdk.bst:components/python3.bst
  - build-tools/sandbox-tools.bst
  - filename: oci/rootfs-tool.bst
    config:
      location: /tool
  - freedesktop-sdk.bst:components/glib.bst
  - gnome-build-meta.bst:core-deps/dconf.bst
  - gnome-build-meta.bst:freedesktop-sdk.bst:vm/prepare-image.bst
  - oci/layers/mercury-init-scripts.bst
  - filename: oci/layers/mercury.bst
    config:
      location: "%{rootfs}"
  - filename: oci/chunkah/mercury.bst
    config:
      location: /ownership

environment:
  LD_PRELOAD: /usr/libexec/fakecap/fakecap.so
  FAKECAP_DB: /fakecap

variables:
  sysroot-seed: b57666f6-0fe5-4310-adff-f256936d164d
  rootfs: "%{install-root}/rootfs"

config:
  commands:
    - mkdir /fakecap
    - |
      prepare-image.sh \
         --sysroot %{rootfs} \
         --initscripts /initial_scripts \
         --seed "%{sysroot-seed}" \
         --noroot --noboot --nodepmod >/dev/null
    # The initramfs switches into a read-only root. Provide mount targets
    # explicitly now that no intermediate Podman RUN creates them for us.
    - mkdir -p %{rootfs}/dev %{rootfs}/proc %{rootfs}/sys %{rootfs}/run
    - systemd-sysusers --root %{rootfs}
    - glib-compile-schemas %{rootfs}/usr/share/glib-2.0/schemas
    - |
      if [ -d %{rootfs}/usr/etc ]; then
        mkdir -p %{rootfs}/etc
        cp -a %{rootfs}/usr/etc/. %{rootfs}/etc/
        rm -rf %{rootfs}/usr/etc
      fi
    - dconf update %{rootfs}/etc/dconf/db
    - ldconfig -r %{rootfs} -f %{rootfs}/etc/ld.so.conf
    - |
      for dir in %{rootfs}/usr/lib/modules %{rootfs}/usr/lib/depmod.d %{rootfs}/etc/depmod.d; do
        if [ -n "$(find "$dir" -mindepth 1 -print -quit 2>/dev/null)" ]; then
          echo "FATAL: $dir must be empty in the base image (kernel/depmod belongs in boot layer)" >&2
          exit 1
        fi
      done
    # Record capabilities while fakecap still exposes them. BuildStream's
    # content store only retains file contents, symlinks and executable bits.
    - python3 /tool/image_rootfs.py capture "%{rootfs}" "%{install-root}/metadata.jsonl"
    - cp /ownership/ownership/manifest.tsv "%{install-root}/ownership.tsv"
