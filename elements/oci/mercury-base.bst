# The image without its boot layer. Nothing here depends on
# secure_boot_signing, so a signing pass can reuse this artifact from the cache.
kind: script

build-depends:
  - gnome-build-meta.bst:freedesktop-sdk.bst:components/fakecap.bst
  - gnome-build-meta.bst:freedesktop-sdk.bst:components/oci-builder.bst
  - freedesktop-sdk.bst:components/glib.bst
  - gnome-build-meta.bst:core-deps/dconf.bst
  - gnome-build-meta.bst:freedesktop-sdk.bst:vm/prepare-image.bst
  - oci/layers/mercury-init-scripts.bst
  - filename: oci/layers/mercury.bst
    config:
      location: /layer
  - filename: oci/chunkah/mercury.bst
    config:
      location: /ownership

environment:
  LD_PRELOAD: /usr/libexec/fakecap/fakecap.so
  FAKECAP_DB: /fakecap

variables:
  sysroot-seed: b57666f6-0fe5-4310-adff-f256936d164d
  image-repo: mercury

config:
  commands:
    - mkdir /fakecap
    - |
      prepare-image.sh \
         --sysroot /layer \
         --initscripts /initial_scripts \
         --seed "%{sysroot-seed}" \
         --noroot --noboot --nodepmod >/dev/null
    - systemd-sysusers --root /layer
    - glib-compile-schemas /layer/usr/share/glib-2.0/schemas
    - |
      if [ -d /layer/usr/etc ]; then
        mkdir -p /layer/etc
        cp -a /layer/usr/etc/. /layer/etc/
        rm -rf /layer/usr/etc
      fi
    - dconf update /layer/etc/dconf/db
    - ldconfig -r /layer -f /layer/etc/ld.so.conf
    - |
      for dir in /layer/usr/lib/modules /layer/usr/lib/depmod.d /layer/etc/depmod.d; do
        if [ -n "$(find "$dir" -mindepth 1 -print -quit 2>/dev/null)" ]; then
          echo "FATAL: $dir must be empty in the base image (kernel/depmod belongs in boot layer)" >&2
          exit 1
        fi
      done
    - |
      cd "%{install-root}"
      build-oci <<EOF
      mode: oci
      gzip: disabled
      images:
      - os: linux
        architecture: "%{go-arch}"
        layer: /layer
        comment: "Import Mercury layer"
        config:
          Labels:
            'com.github.containers.toolbox': 'true'
            'org.opencontainers.image.title': 'Mercury'
            'org.opencontainers.image.description': 'A personal bootc desktop image'
            'org.opencontainers.image.vendor': 'projectsolstice'
            'org.opencontainers.image.licenses': 'Apache-2.0'
            'org.opencontainers.image.url': 'https://github.com/projectsolstice/mercury'
            'org.opencontainers.image.source': 'https://github.com/projectsolstice/mercury'
            'containers.bootc': '1'
        index-annotations:
          'org.opencontainers.image.ref.name': 'ghcr.io/projectsolstice/%{image-repo}:latest'
      EOF
    - |
      mkdir -p "%{install-root}/.mercury"
      cp /ownership/ownership/manifest.tsv "%{install-root}/.mercury/ownership.tsv"
