# OCI Assembly & Post-Install Invariants

The published image is a cached base (`elements/oci/mercury-base.bst`) plus one additive boot layer (`elements/oci/layers/boot.bst`), combined by `elements/oci/mercury.bst`.

## Base / boot layer boundary

The boot layer holds everything that changes with `secure_boot_signing`: kernel, modules, initramfs, `depmod` index, and (when signed) shim, signed EFI binaries, Secure Boot tools, and `lockdown=integrity`. The base never depends on `secure_boot_signing`, so the signing pass reuses it from cache.

Build-enforced invariants:

- **No kernel modules or `depmod.d` in the base.** `mercury-base.bst` fails on any file under `/usr/lib/modules`, `/usr/lib/depmod.d`, or `/etc/depmod.d`.
- **Signed boot layers verify signatures.** `include/boot-layer.yml` checks `vmlinuz` with `sbverify`, every module with `modinfo`, and requires `lockdown=integrity` iff signed.
- **Boot layer only adds allowed paths.** `scripts/oci_append_layer.py` appends the layer without whiteouts, enforces `--allow-prefix` and `--require-base-path`, and merges the base and boot ownership TSVs into `.mercury/ownership.tsv`.

## Chunkah component ownership

`plugins/chunkah-ownership.py` emits a `path\tcomponent\tinterval` TSV for `oci/layers/mercury.bst` and `oci/layers/boot.bst` without replaying composition.

1. `just export` checks out `oci/mercury.bst`, loads and squashes it (stamping `VERSION_ID`/`IMAGE_VERSION` while preserving `/usr/lib` mtimes), and saves `.mercury/ownership.tsv` as `.build-ownership/<image-id>.tsv`.
2. `just chunkify` mounts an overlay over the image, sets `user.component` and `user.update-interval` xattrs from `.build-ownership/<image-id>.tsv`, pins `/sys` mtime to `/usr`, runs Chunkah (`--max-layers 120 --output oci:...`), and retags the imported image.

## Required base post-install steps

In `elements/oci/mercury-base.bst` (order is load-bearing):

1. `prepare-image.sh` — sysroot initialization.
2. `systemd-sysusers --root /layer` — creates system accounts (e.g. `greeter`).
3. `glib-compile-schemas` + `dconf update` — compiles GSettings/dconf caches.
4. Merge `/layer/usr/etc` into `/layer/etc` — bootc images must ship only `/etc`.
5. **`ldconfig -r /layer -f /layer/etc/ld.so.conf`** — must run **last** (after any library install/move). Without a fresh `/etc/ld.so.cache`, SO version bumps (e.g. Mesa `libgallium`) break `dlopen()` after `bootc switch`.
