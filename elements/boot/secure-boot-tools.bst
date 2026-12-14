# /usr/libexec/mercury-secure-boot (enroll, update, status, check, reseal) and the boot
# service that keeps the ESP copies of the shim chain in step with the
# image, since bootc upgrades never touch the ESP. Signed images only; see
# boot/secure-boot.bst.
kind: manual

build-depends:
- build-tools/sandbox-tools.bst

# No runtime depends: this element is staged directly into the boot layer,
# which may not carry base content. deps.bst puts runtime-minimal, efibootmgr,
# and mokutil in the base, and oci/mercury.bst fails if they are missing.

variables:
  strip-binaries: ''

config:
  install-commands:
  - install -Dm755 mercury-secure-boot "%{install-root}/usr/libexec/mercury-secure-boot"
  - install -Dm644 mercury-secure-boot-update.service "%{install-root}/usr/lib/systemd/system/mercury-secure-boot-update.service"
  - mkdir -p "%{install-root}/usr/lib/systemd/system/multi-user.target.wants"
  - ln -s ../mercury-secure-boot-update.service "%{install-root}/usr/lib/systemd/system/multi-user.target.wants/mercury-secure-boot-update.service"

sources:
- kind: local
  path: files/secure-boot
