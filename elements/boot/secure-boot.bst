# Secure Boot pieces that exist only in signed images. The boot layer
# (oci/layers/boot-stack.bst) pulls this in with `-o secure_boot_signing
# true`; the signed kernel image and modules replace the unsigned ones
# through the junction override in elements/gnome-build-meta.bst instead.
# Every dependency here must stage only its own files: the boot layer may
# not carry base content, so secure-boot-tools declares no runtime dependencies
# (the base image already provides them and oci/mercury.bst enforces them).
kind: stack

depends:
- boot/fedora-shim.bst
- boot/signed-efi.bst
- boot/secure-boot-tools.bst
- boot/lockdown-kargs.bst
