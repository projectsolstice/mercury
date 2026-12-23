# Build Reference

## Requirements

`podman` (rootful + rootless), `mise` (or `python3`), `qemu`, ~100 GB disk, ~16 GB RAM.

### CPU baseline

Upstream caches (`gbm.gnome.org`, `cache.freedesktop-sdk.io`) publish baseline `x86_64` artifacts, so junctions pin `x86_64_v3: false`. Keep `gnome-build-meta.bst` near the `gnome-51` tip (`mise run update -- --group junctions`) to preserve upstream cache hits.

## Dev Loop

```bash
mise run doctor      # static hygiene checks + unit tests
mise run validate    # doctor + BST graph + base cache-key invariance
mise run build       # bst build oci/mercury.bst + export to podman
mise run lint        # bootc, composefs, zram, and oomd checks
mise run vm:test     # QEMU unencrypted + LUKS2 + Secure Boot + TPM2 test
mise run vm:boot     # boot ISO or disk with serial + SMBIOS root autologin
mise run iso         # build offline UEFI live installer ISO
```

Rust crate blocks: `python3 scripts/generate_cargo_sources.py path/to/Cargo.lock`.

## Updating Source Pins

Every element with a network source must be registered in `updates.toml` (`group`, `follows`, or `pinned`; enforced by `mise run doctor`).

```bash
mise run update -- --list
mise run update -- --group routine
mise run update -- --element system/kuiper.bst
```

- `solstice`: first-party `triton` and `kuiper` (daily, zero-cooldown auto-merge).
- `routine`: apps, CLI tools, virt, input, diagnostics (auto-merges after 3-day cooldown on third-party updates).
- `core`: kernel, boot chain, auth, niri/greetd (manual merge).
- `junctions`: `gnome-build-meta` + derived `freedesktop-sdk`, `buildstream-plugins-community`, and `alsa-utils` (manual merge).

The updater rejects re-rolled tarballs, moved tags, and broken local patches, restoring failed elements automatically.

## Invariants

- No `dnf`, `rpm-ostree`, `pip install`, or post-build overlays — BuildStream `.bst` elements only.
- No network access, timestamps, or hostnames in `install-commands`.
- Patch junctions via `patch_queue` in `patches/`, never by editing staged junction files.
