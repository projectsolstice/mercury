# Build reference

## Requirements

| Tool | Why | Install |
|---|---|---|
| `podman` (rootful + rootless) | BST container + export/boot | Host package manager |
| `just` | All build/test commands | `brew install just` or package manager |
| `qemu` | VM boot | `brew install qemu` / package manager |
| `virtiofsd` | `just boot-fast` and `just boot-test` | Host package manager |
| `bcvk` | Ephemeral VM from container (`boot-fast`, `boot-test`) | [Release binary](https://github.com/bootc-dev/bcvk/releases) or package manager |
| ~100 GB disk, ~16 GB RAM | BST cache + parallel builds | - |

### CPU baseline

The `x86_64` image targets **baseline x86-64**. `project.conf` sets
`x86_64_v3: false` for both local and CI builds.

This is a cache constraint: `gnome-build-meta` and `freedesktop-sdk` only
publish baseline `x86_64` artifacts to `gbm.gnome.org` and
`cache.freedesktop-sdk.io`. Because `x86_64_v3` is forwarded to both junctions,
enabling it invalidates every cache key and forces a full bootstrap rebuild
(LLVM alone takes hours), which won't fit in hosted CI without a private remote
cache.

Upstream caches also expire old artifacts and only serve the current
`gnome-51` branch tip. If `gnome-build-meta.bst` falls a few weeks behind,
nearly every GNOME element misses cache. Keep it on the branch tip with
`just update-sources --group junctions`. If a junction patch stops applying,
fix or drop the patch rather than holding the pin back.

For a local v3 build, pass `BST_FLAGS="-o x86_64_v3 true"` to `just build` and
subsequent export/checkout commands.

See [BuildStream project options](https://docs.buildstream.build/master/format_project.html#options).

## Repo layout

| Path | Purpose |
|---|---|
| `elements/freedesktop-sdk.bst` | fdsdk junction, pinned to a release tag |
| `elements/gnome-build-meta.bst` | GBM junction, tracks a `gnome-*` branch |
| `elements/deps.bst` | Top-level package stack, sectioned by directory |
| `elements/overrides/` | Replacements wired into the junctions' `overrides:` |
| `elements/kernel/`, `boot/` | Kernel, modules, Secure Boot chain, boot config |
| `elements/system/`, `auth/` | System services, swap, network, PAM/sudo |
| `elements/hardware/`, `virt/`, `diagnostics/` | Device support, VMs/containers, tracing tools |
| `elements/apps/`, `input/`, `fonts/` | User-facing tools, input methods, fonts |
| `elements/desktop/` | niri + Triton session stack |
| `elements/build-tools/` | Build-only helper stacks (`sandbox-tools`) |
| `elements/oci/` | OCI image assembly (layers + final image) |
| `patches/linux/` | Kernel patches (via fdsdk linux element) |
| `files/` | Static files installed by elements |
| `files/system/shared/`, `files/system/desktop/` | Mirror image paths here. Git tracks executable bits and service symlinks. |
| `.agents/skills/` | Agent skills, discovered and loaded on demand |
| `Justfile` | Local commands and build settings (`just --list`) |
| `scripts/` | Image export, chunking, source updates and cache tools |
| `scripts/vm/` | VM tests and firmware selection. Add shared guest checks to `verify.sh`. |
| `tests/` | `just test` discovers `test_*.py`. Container fixtures use `integration_*.py`. |

## Dev loop

```bash
just validate                  # graph check, always run first (~5 min, no build)

just build                     # build+export the image (warm: minutes; cold: hours)

just lint                      # bootc, composefs, swap and oomd checks

just boot-test                 # automated smoke test (exits 0 on success)
just boot-fast                 # interactive ephemeral VM via virtiofs (requires virtiofsd)

just build generate-bootable-image boot-vm  # build, export, install and boot
```

First run is slow (cold BST cache). Subsequent runs are fast because BST caches by content hash.

## Useful BST commands

```bash
just validate                                        # check element graph
just bst build apps/some-element.bst              # build one element
just bst shell --build apps/some-element.bst      # sandbox shell
just bst show --deps all oci/mercury.bst             # full dependency graph
```

For a Rust element, `python3 scripts/generate_cargo_sources.py path/to/Cargo.lock`
prints the `cargo2` entry to place in its `sources` list. It includes pinned Git
dependencies and crates.io checksums. Keep package-specific build flags in the element.

## Updating source pins

`updates.toml` lists every element with a network source and says how it
moves: an owner in a `group`, a follower (`follows`) moved by its owner's
updater, or `pinned` with the decision that blocks it. The updater tests fail
on any network-sourced element missing from it. CI runs the same updater; run
it locally from a feature branch with a clean working tree:

```bash
just update-sources --list                    # owners per group, no network or writes
just update-sources --group routine           # one group
just update-sources --element system/kuiper.bst    # one owner and its followers
just update-sources --group core --skip "kernel/linux-fdsdk.bst"

git diff
just validate
```

The updater needs Python 3, `just`, Podman, `gh` (authenticated, for release
lookups), and `curl` (junction and patch sync). BuildStream runs in the usual
container. It edits local files only: no commits, pushes or PRs.

| Group | Contents | Merged by |
|---|---|---|
| `routine` | apps, CLI tools, virt, input, diagnostics, leaf desktop libraries | itself, after Validate and the boot-tested build |
| `core` | kernel, boot chain, auth, compositor and shell stack, Qt | a person |
| `junctions` | gnome-build-meta, then freedesktop-sdk, plugins-community and alsa-utils derived from it | a person |

Prefer a source kind BuildStream tracks by itself: `git_repo` with a tag glob
(exclude pre-release tags such as `*-*`), or `anitya` for a release tarball
listed on release-monitoring.org. Use a `[release]` table for multiple
versioned URLs, an external release feed or a dependency generator. The
updater rewrites the owner's and followers' URLs and tracks their checksums.

All plain owners of a group are tracked in one BuildStream session; anything
BuildStream reports as failed is retried alone. Each owner is then checked:

- a tarball, zip or anitya source whose URL is unchanged must keep its checksum
  (a re-rolled release is rejected);
- a tag must not move to a different commit, and a commit must not move to an
  older tag;
- a change that only reformats refs (cargo2 re-quoting) is dropped;
- an element with local patches is staged to prove they still apply;
- a major version jump is reported so the PR waits for a person.

A failed check restores that owner's files and the run carries on; the exit
status is nonzero. The `junctions` group derives the freedesktop-sdk pin from
gnome-build-meta. Keep the two junctions in lockstep.

Source tracking is not compilation or hardware validation. For kernel updates,
review the source changes and downstream patches, build
`kernel/linux-fdsdk.bst`, and boot-test before merging. When the SDK junction
moves, compare its kernel recipe, `patches/linux/`, `files/linux/config-utils.sh`
and `files/linux/fdsdk-config.sh` with the vendored copies.

## What NOT to do

| Don't | Why |
|---|---|
| `rpm-ostree`, `pip install`, `apt-get` in elements | BST-only build; all deps from junctions |
| `$(date)`, `$(hostname)`, `$(curl ...)` in `install-commands` | Breaks reproducibility and BST caching |
| Patch junction files directly | Use `patch_queue` source in the junction `.bst` |
| Open a PR without running `just validate` | Catches broken element graphs before CI |
