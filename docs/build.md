# Build Reference

## Requirements

`podman` (rootful + rootless), `just`, `qemu`, `virtiofsd`, `bcvk`, ~100 GB disk, ~16 GB RAM.

### CPU baseline

`project.conf` sets `x86_64_v3: false` because upstream caches (`gbm.gnome.org`, `cache.freedesktop-sdk.io`) only publish baseline `x86_64` artifacts. For a local v3 build, pass `BST_FLAGS="-o x86_64_v3 true"`. Keep `gnome-build-meta.bst` near the `gnome-51` tip (`just update-sources --group junctions`) to preserve upstream cache hits.

## Dev Loop

```bash
just validate        # tests + BST element graph check
just build           # bst build oci/mercury.bst + export to podman
just lint            # bootc, composefs, zram, and oomd checks
just boot-test       # headless bcvk smoke test
just boot-fast       # interactive ephemeral bcvk VM
just iso             # build offline UEFI live installer ISO
```

Rust crate blocks: `python3 scripts/generate_cargo_sources.py path/to/Cargo.lock`.

## Updating Source Pins

Every element with a network source must be registered in `updates.toml` (`group`, `follows`, or `pinned`; enforced by `just test`).

```bash
just update-sources --list
just update-sources --group routine
just update-sources --element system/kuiper.bst
```

- `routine`: apps, CLI tools, virt, input, diagnostics (auto-merges after 3-day cooldown on third-party updates).
- `core`: kernel, boot chain, auth, niri/Triton/greetd (manual merge).
- `junctions`: `gnome-build-meta` + derived `freedesktop-sdk`, `buildstream-plugins-community`, and `alsa-utils` (manual merge).

The updater rejects re-rolled tarballs, moved tags, and broken local patches, restoring failed elements automatically.

## Invariants

- No `dnf`, `rpm-ostree`, `pip install`, or post-build overlays — BuildStream `.bst` elements only.
- No network access, timestamps, or hostnames in `install-commands`.
- Patch junctions via `patch_queue` in `patches/`, never by editing staged junction files.
