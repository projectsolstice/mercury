---
name: mercury-image
description: OCI layer assembly, boot layer and Secure Boot boundary, Chunkah ownership, VM boot testing, and local OTA verification for Mercury.
---

# Mercury Image Assembly & Boot Testing

Use when changing OCI layers (`elements/oci/`), post-install integration, the Secure Boot boundary, or VM/OTA testing.

## Core invariants

- **Layer element kind**: Filesystem-producing layers (`oci/layers/mercury.bst`, `oci/layers/boot.bst`) must be `kind: compose` (or script/filter writing files). `kind: stack` produces no files.
- **Post-install order in `oci/mercury-base.bst`**:
  1. `systemd-sysusers --root %{rootfs}`
  2. `glib-compile-schemas %{rootfs}/usr/share/glib-2.0/schemas`
  3. `dconf update %{rootfs}/etc/dconf/db`
  4. `ldconfig -r %{rootfs}` — **must run LAST** before metadata capture. Any step modifying `/usr/lib` must precede `ldconfig` or `bootc switch` boots with a stale `/etc/ld.so.cache`.
- **Base vs boot layer boundary**:
  - `oci/mercury.bst` merges `oci/layers/boot.bst` into `oci/mercury-base.bst` via `scripts/image_rootfs.py`.
  - Everything gated by `secure_boot_signing` (kernel, modules, initramfs, `depmod`, shim, signed EFI binaries, `lockdown=integrity` karg) lives in the boot layer.
  - `oci/mercury-base.bst` must have the **exact same cache key** with and without `-o secure_boot_signing true`.
  - Base elements fail on any file under `/usr/lib/modules`, `/usr/lib/depmod.d`, or `/etc/depmod.d`.
  - `image_rootfs.py` rejects whiteouts, paths outside `--allow-prefix`, and mutations to base paths, and merges base + boot ownership TSVs into `ownership.tsv`. Nothing needing sysusers, `ldconfig`, schemas, or presets may live in the boot layer.

## Verification ladder

1. `mise run validate` — doctor + unit tests + full BST graph + base cache-key invariance
2. `mise run lint` — `bootc container lint` on exported image
3. `mise run vm:test` — QEMU unencrypted + LUKS2 + Secure Boot + TPM2 verification
4. `mise run vm:boot` — interactive QEMU boot with serial console + SMBIOS root autologin
5. Local OTA test — see [`references/local-ota.md`](references/local-ota.md)

## References

- [`docs/oci-assembly.md`](../../../docs/oci-assembly.md)
- [`references/local-ota.md`](references/local-ota.md)
- [`elements/oci/`](../../../elements/oci/)
