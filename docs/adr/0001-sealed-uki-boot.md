# 0001: Sealed UKI boot on the composefs backend

Status: accepted (steps 1–3 implemented)

## Context

Mercury boots shim → Mercury-signed systemd-boot → Mercury-signed kernel,
with an ostree-backend deployment (gnome-build-meta's `prepare-root.conf`,
composefs enabled) and a separate, unsigned initramfs. The installer seals
the LUKS key to PCR 7, and `mercury-secure-boot reseal` manages the move to
Secure Boot. PCR 7 does not cover the kernel, so unlock already survives
updates, but nothing authenticates the initramfs, the kernel command line or
the root filesystem: anyone with the disk can swap the initramfs and still
get TPM unlock.

bootc 1.17 (Mercury's pin) supports *sealed* images on its composefs backend
([bootc-composefs(7)], [sealed images]): one UKI per deployment holds the
kernel, initramfs and command line, with the root filesystem's composefs
digest in the command line, signed for Secure Boot. Firmware authenticates
the UKI, the UKI authenticates the digest, fs-verity authenticates every
file. systemd-stub measures the UKI into PCR 11, and `ukify
--pcr-private-key` signs the expected PCR 11 values, so
`systemd-cryptenroll --tpm2-public-key` binds unlock to "any UKI Mercury
signed" instead of one set of values ([systemd-cryptenroll(1)], [ukify(1)]).
systemd-boot validates through shim (`src/boot/shim.c`), so the MOK chain
keeps working. gnome-build-meta's `gnomeos/signed-boot.bst` already builds
signed UKIs with signed PCR policies for GNOME OS; it is the template.

## Decision

Move Mercury to sealed UKIs on the composefs backend, in three steps, each
boot-tested before the next:

1. **composefs backend, traditional boot.** Ship
   `/usr/lib/composefs/setup-root-conf.toml` (`system/overlay-shared.bst`)
   and drop the ostree `prepare-root.conf`, so the image itself selects the
   backend. gnome-build-meta's initramfs `50-bootc` module already carries
   `bootc-root-setup.service`; it does not copy `setup-root-conf.toml`,
   which is fine while every option stays at its default. Root filesystem
   moves to btrfs. `just install-test` (in CI) installs with the image's
   defaults and boots the disk.
2. **Signed UKI.** In the signing pass, `bootc container
   split-kernel-and-rootfs`, then `bootc container ukify` with the Mercury
   Secure Boot key; the UKI goes to `/boot/EFI/Linux/`. PR builds produce an
   unsigned UKI.
3. **Signed PCR policy.** Add a PCR signing key pair, pass
   `--pcr-private-key`/`--pcr-public-key`/`--pcrpkey` to ukify as
   `signed-boot.bst` does, and move `mercury-secure-boot` from PCR 7 value
   binding to `--tpm2-public-key` (PCR 11) plus PCR 7.

## Consequences

- **Reinstall.** bootc has no in-place ostree → composefs transition yet;
  existing installs must reinstall to get any of this.
- **Root filesystem: btrfs.** Sealed images require fs-verity, which XFS
  lacks. btrfs has it plus compression and snapshots; bootc calls it
  "expected to work, not tested" (ext4 is the tested fallback), so
  `just install-test` covers it in Mercury's CI.
- **No automatic rollback.** The composefs backend has no boot counting or
  `bootc-boot-complete.service`; a bad update needs a manual rollback.
- **Fixed command line.** kargs come from `/usr/lib/bootc/kargs.d` at build
  time and are signed into the UKI; per-machine kargs need UKI addons, which
  are experimental.
- **New secret.** The PCR signing private key joins
  `MERCURY_SECURE_BOOT_KEY` as a CI secret.
- **Digest must be final.** The composefs digest is of the exact final
  tree. Anything that changes file content or metadata after `ukify`
  (chunkah rechunking, the fakecap xattr restore) breaks boot. Step 2 must
  prove the digest of the published image equals the one in the UKI.

## Resolved design choices

- **Chunkah & composefs digest:** Chunkah preserves `user.component` and
  `user.update-interval` xattrs in OCI layers, so `image_rootfs.py label`
  runs before `bootc container ukify` and `label --uki-only` runs after
  installing the UKI. `export.sh --verify-uki` proves the unpacked OCI
  image digest matches the UKI `.cmdline`.
- **PCR 11 + PCR 7 policy:** Signed builds ship the RSA-2048 public key at
  `/usr/lib/systemd/tpm2-pcr-public-key.pem` (private key in CI secret
  `MERCURY_PCR_SIGNING_KEY`, generated via `just pcr-keygen`) and sign
  `--phases enter-initrd` only (matching GNOME OS's rootfs key). Both
  `mercury-oobe-finish` and `mercury-secure-boot` enroll LUKS2 volumes with
  `--tpm2-public-key=/usr/lib/systemd/tpm2-pcr-public-key.pem
  --tpm2-public-key-pcrs=11 --tpm2-pcrs=7 --tpm2-pcrlock=`.
- **Policy-change recovery:** When PCR 7 changes (Secure Boot toggle, MOK
  change, firmware update) or the PCR signing key rotates, initrd falls back
  to the LUKS passphrase or recovery key; once booted,
  `sudo /usr/libexec/mercury-secure-boot reseal` re-enrolls the TPM2 slot.

[bootc-composefs(7)]: https://github.com/bootc-dev/bootc/blob/v1.17.3/docs/src/bootc-composefs.7.md
[sealed images]: https://github.com/bootc-dev/bootc/blob/v1.17.3/docs/src/building/bootc-sealed-images.7.md
[systemd-cryptenroll(1)]: https://www.freedesktop.org/software/systemd/man/latest/systemd-cryptenroll.html
[ukify(1)]: https://www.freedesktop.org/software/systemd/man/latest/ukify.html
