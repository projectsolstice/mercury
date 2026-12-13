# OCI Assembly & Post-Install Invariants

BuildStream assembles a filesystem bundle in `oci/mercury.bst`. Chunkah packs that bundle directly into the final OCI image. The same export path serves local builds and GitHub Actions.

## Base / boot layer boundary

The boot layer holds everything that changes with `secure_boot_signing`: kernel, modules, initramfs, `depmod` index, and (when signed) shim, signed EFI binaries, Secure Boot tools, and `lockdown=integrity`. The base never depends on `secure_boot_signing`, so the signing pass reuses it from cache.

Build-enforced invariants:

- **No kernel modules or `depmod.d` in the base.** `mercury-base.bst` fails on any file under `/usr/lib/modules`, `/usr/lib/depmod.d`, or `/etc/depmod.d`.
- **Signed boot layers verify signatures.** `include/boot-layer.yml` checks `vmlinuz` with `sbverify`, every module with `modinfo`, and requires `lockdown=integrity` iff signed.
- **Boot files are additive.** `scripts/image_rootfs.py` checks required base paths, rejects whiteouts, checks directory and file prefixes and refuses to overwrite base files or descend through symlinks.

## Filesystem and component metadata

1. The base element prepares `rootfs/` in the artifact. While fakecap is active, it records file types, ownership, modes, hardlinks and binary extended attributes in `metadata.jsonl`. The final element adds the boot tree and combines the component manifests from `plugins/chunkah-ownership.py` in `ownership.tsv`.
2. `just export` checks out a disposable copy. Never use a hardlinked checkout for this step. The exporter stamps `VERSION_ID` and `IMAGE_VERSION`, restores metadata inside a chroot, and applies component and update-interval attributes. It restores ownership before permission bits and capabilities because chown can clear both.
3. `scripts/pack-image.sh` passes the filesystem read-only to Chunkah with the 120-layer limit. Local exports load the layout into Podman. CI unpacks the final layers with umoci and retains the layout for installation and publication. Both paths check the resulting filesystem against the original metadata, excluding the root and pruned sysroot contents.
4. `just chunkify` remains available to repack an existing local image using the saved `.build-ownership/<image-id>.tsv`. Normal builds already produce a chunked image.

## Required base post-install steps

In `elements/oci/mercury-base.bst` (order is load-bearing):

1. `prepare-image.sh` — sysroot initialization.
2. `systemd-sysusers --root %{rootfs}` — creates system accounts (e.g. `greeter`).
3. `glib-compile-schemas` compiles the GSettings schemas.
4. Merge `usr/etc` into `etc` and run `dconf update`.
5. **`ldconfig -r %{rootfs} -f %{rootfs}/etc/ld.so.conf`** — must run **last** (after any library install/move). Without a fresh `/etc/ld.so.cache`, SO version bumps (e.g. Mesa `libgallium`) break `dlopen()` after `bootc switch`.
