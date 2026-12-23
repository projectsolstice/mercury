---
name: mercury-buildstream
description: BuildStream elements, native packaging (Rust, Go, Zig, C/Meson, binary releases), junctions, patches, and updates.toml in Mercury.
---

# Mercury BuildStream & Packaging

Mercury builds its bootc desktop image from source with BuildStream 2 (`mise run bst ...`). Never use `dnf`, `rpm-ostree`, COPRs, or Containerfile package installs.

## Process

1. **Inspect the graph**: `mise run bst -- show --deps all <element>` (or `oci/mercury.bst`).
2. **Reuse upstream first**: Before adding a custom `.bst`, check if `freedesktop-sdk.bst` or `gnome-build-meta.bst` already provides it. Check upstream cache hits with `mise run bst -- artifact show --deps none <element>`.
3. **Follow existing patterns**: Match the nearest element under `elements/{apps,auth,boot,desktop,hardware,kernel,overrides,system,virt}/`.
4. **Register network sources**: Every element with a network source must have an entry in `updates.toml` (`group`, `follows`, or `pinned`) — `mise run doctor` enforces this. Prefer `git_repo` with a tag glob or `anitya`; only use a `[release]` table when BST cannot track it directly.
5. **Validate**: Run `mise run validate` locally; build in CI.

## Invariants

- **Compose vs stack**: `kind: compose` produces filesystem output; `kind: stack` only aggregates dependencies and outputs nothing.
- **Sandbox shell**: `freedesktop-sdk` 26.08's `public-stacks/runtime-minimal.bst` ships no shell or coreutils. Any `manual` or `script` element without a `buildsystem-*` stack must build-depend on `build-tools/sandbox-tools.bst` at `/` (plus any tools it calls like `sed`, `findutils`, `kmod`).
- **Deterministic & offline**: No network calls, `$(date)`, `$(hostname)`, `whoami`, or mutable branch refs in elements. Run `mkdir -p` before writing or linking into target directories.
- **Junction patches**: Always use `kind: patch_queue` in `patches/` with an `Upstream-Status:` header and exit condition. Never edit `.bst/staged-junctions/`.
- **Single arch**: `x86_64` only. Keep base SDK/GBM on baseline `x86-64` so upstream caches hit.

## Language rules

- **Rust**: Generate `kind: cargo2` blocks with `python3 scripts/generate_cargo_sources.py <Cargo.lock>`. Build with `cargo --frozen --offline`.
- **Go**: Build offline with `-buildvcs=false -trimpath`.
- **Zig**: Pin exact toolchain version and target triple. Generate sources via `scripts/generate_ghostty_sources.py` (for Ghostty). Unpack each archive and run `zig fetch <dir>` (not `<tarball>`, which preserves the top-level dir and fails hash checks).
- **Binary releases**: Pin SHA256 checksums and install licenses under `%{install-root}%{datadir}/licenses/<package>/`.

## Removal hygiene

1. Check reverse deps: `mise run bst -- show --deps all oci/mercury.bst | grep <element>`.
2. Remove from `elements/deps.bst` (or `desktop/deps.bst` / `system/deps.bst`), `updates.toml`, static files in `files/`, and patches in `patches/`.
3. Run `mise run validate`.

## References

- [`docs/build.md`](../../../docs/build.md)
- [`project.conf`](../../../project.conf)
- [`updates.toml`](../../../updates.toml)
