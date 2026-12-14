---
name: mercury-ci
description: GitHub Actions workflows, GHCR BuildStream artifact cache proxy, Secure Boot/cosign signing, publishing, and on-system mercury CLI recipes.
---

# Mercury CI, Release & CLI

Workflow YAML in `.github/workflows/` is authoritative (mapped in [`docs/ci.md`](../../../docs/ci.md)).

## CI & caching invariants

- **Pinned third-party actions**: Pin every third-party GitHub Action to a full 40-char commit SHA with an exact release comment (e.g. `# v7.0.1`, never a floating major tag like `# v7`, which fails zizmor).
- **GHCR artifact cache proxy**: `just cache-proxy` runs `scripts/bst_ghcr_cache.py` on localhost (Remote Asset + CAS over gRPC), storing one zstd pack per artifact in `ghcr.io/projectsolstice/mercury-bst-cache`. It pulls lazily, skips artifacts served by `gbm.gnome.org` / `cache.freedesktop-sdk.io`, and refuses all source pushes. Never push while `MERCURY_SECURE_BOOT_KEY` is staged.
- **Upstream pin freshness**: `gbm.gnome.org` only retains recent `gnome-51` artifacts. Keep `gnome-build-meta.bst` near branch tip so upstream hits stay high.
- **PR gates**: Same-repo PRs labeled `build` run `build.yml` with throw-away ephemeral signing keys on a read-only cache (never access production secrets, never push/publish). Fork PRs never enter `build.yml`.
- **Auto-updates**: `update-sources.yml` uses the updates GitHub App token (`UPDATES_APP_CLIENT_ID` / `UPDATES_APP_PRIVATE_KEY`) so opened PRs trigger workflows and `automerge = true` PRs enable native GitHub auto-merge (`gh pr merge --auto --rebase`).

## Release & signing invariants

- **Single stream**: `main` pushes `:<sha>`, tags `:latest` and `:YYYY.MM.DD`, signs keyless with cosign, and attests an SPDX SBOM. Roll back on-device via `bootc switch` to a dated tag or revert on `main`.
- **Anchored cosign identity**: Always anchor `--certificate-identity` / `--certificate-identity-regexp` (`^...$`) to `.github/workflows/build.yml@refs/heads/main`.
- **Secure Boot key hygiene**: `MERCURY_SECURE_BOOT_KEY` is main-only, written with `umask 077`, and removed in an `if: always()` step.

## On-system `mercury` CLI

- Source: `files/system/usr/share/mercury/justfile` (wrapped by `files/system/usr/bin/mercury`).
- Always wrap recipe arguments in `{{ quote(arg) }}` and validate in bash.
- Fail closed (`[ -t 0 ]`) for interactive/destructive recipes; use `sudo -n` for non-interactive status checks.
- Test parsing with `just --justfile files/system/usr/share/mercury/justfile --list`.

## Verification

- `just test` (and `just test-cache-proxy` when touching `scripts/bst_ghcr_cache.py`)
- `just validate` for BST/image changes

## References

- [`.github/workflows/`](../../../.github/workflows/)
- [`docs/ci.md`](../../../docs/ci.md)
- [`scripts/bst_ghcr_cache.py`](../../../scripts/bst_ghcr_cache.py)
- [`SECURITY.md`](../../../SECURITY.md)
