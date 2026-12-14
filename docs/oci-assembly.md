# OCI Assembly & Post-Install Invariants

BuildStream assembles a filesystem bundle in `oci/mercury.bst`, and Chunkah packs it directly into the final OCI image for both local builds and CI.

## Base / boot layer boundary

The boot layer holds everything that changes with `secure_boot_signing`: kernel, modules, initramfs, `depmod` index, and (when signed) shim, signed EFI binaries, Secure Boot tools, and `lockdown=integrity`. The base never depends on `secure_boot_signing`, so the signing pass reuses it from cache.

Build-enforced invariants:

- **No kernel modules or `depmod.d` in the base.** `mercury-base.bst` fails on any file under `/usr/lib/modules`, `/usr/lib/depmod.d`, or `/etc/depmod.d`.
- **Signed boot layers verify signatures.** `include/boot-layer.yml` checks `vmlinuz` with `sbverify`, every module with `modinfo`, and requires `lockdown=integrity` iff signed.
- **Boot files are additive.** `scripts/image_rootfs.py` checks required base paths and allowed prefixes, rejects whiteouts, and refuses to overwrite base files or follow symlinks.

## Filesystem and component metadata

1. `mercury-base.bst` prepares `rootfs/` under `fakecap` and records file types, ownership, modes, hardlinks, and binary xattrs in `metadata.jsonl`. `mercury.bst` merges the boot tree and appends its `plugins/chunkah-ownership.py` manifest to `ownership.tsv`.
2. `just export` checks out a private copy (never hardlinked into BuildStream's cache), stamps `VERSION_ID` and `IMAGE_VERSION`, and restores ownership, modes, hardlinks, and capabilities (`image_rootfs.py restore`). Ownership is restored before modes and capabilities because `chown` clears both.
3. `scripts/export.sh` writes `user.component` / `user.update-interval` xattrs (`image_rootfs.py label`) **before** UKI generation so the embedded composefs digest matches the xattrs Chunkah preserves in the OCI tar layers. It then runs `bootc container split-kernel-and-rootfs` (resetting `/usr/lib/modules/<kver>`'s mtime to `SOURCE_DATE_EPOCH`) and `bootc container ukify` (on `main`, signing the PE with `MERCURY_SECURE_BOOT_KEY` via `systemd-sbsign --no-sign-kernel` and signing the `enter-initrd` PCR 11 policy with `MERCURY_PCR_SIGNING_KEY`; unsigned on PRs), installs the UKI at `/boot/EFI/Linux/<kver>.efi`, and runs `image_rootfs.py label --uki-only` to tag the UKI and restore `/boot`'s normalized mtime.
4. `scripts/export.sh` passes `rootfs/` read-only to Chunkah (capped at 120 layers). Local exports import the result into Podman; CI keeps the OCI layout for installation and publishing, unpacking it with `umoci` for verification. Both paths check the unpacked filesystem against `metadata.jsonl` (excluding `/`, pruned `/sysroot`, and the split `vmlinuz`/`initramfs.img`) and verify that `bootc container compute-composefs-digest` on the unpacked OCI image matches the `composefs.digest=` embedded in the UKI (plus `.pcrpkey` and `.pcrsig` on signed builds).

## Required base post-install steps

In `elements/oci/mercury-base.bst` (order is load-bearing):

1. `prepare-image.sh` — sysroot initialization.
2. `systemd-sysusers --root %{rootfs}` — creates system accounts (e.g. `greeter`).
3. `glib-compile-schemas` compiles the GSettings schemas.
4. Merge `usr/etc` into `etc` and run `dconf update`.
5. **`ldconfig -r %{rootfs} -f %{rootfs}/etc/ld.so.conf`** — must run **last** (after any library install/move). Without a fresh `/etc/ld.so.cache`, SO version bumps (e.g. Mesa `libgallium`) break `dlopen()` after `bootc switch`.
