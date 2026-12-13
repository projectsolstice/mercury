# CI Reference

Workflow YAML under `.github/workflows/` is the source of truth.

## Workflows

| Workflow | Trigger | Purpose |
|---|---|---|
| `validate.yml` | PRs, `main`, merge queue | `just validate`, `just test-cache-proxy`, submodule check, `zizmor` |
| `build.yml` | `main` pushes, `build`-labeled same-repo PRs, manual/continuation | Parallel `slice` builds → `image` (assemble, check out, pack, lint, boot-test; on `main`: read-only Secure Boot sign, Secure Boot probe, `install-test`, push `:sha`, cosign sign+verify, tag `:latest` + `:YYYY.MM.DD`, SBOM attest) |
| `update-sources.yml` | Daily schedule, dispatch | Runs `scripts/update_sources.py` + `scripts/update_pr.py` per group (`updates.toml`) |
| `update-automerge.yml` | `Build Mercury` completion | Auto-rebases `automerge`-labeled update PRs after Validate, `zizmor`, bot authorship, and `image` pass |
| `build-health.yml` | Daily schedule, manual | Opens/closes an issue when `main` stops publishing |
| `prune-bst-cache.yml` | Weekly schedule, manual | Deletes GHCR cache packs >30d old outside `oci/mercury.bst`'s closure |
| `validate-renovate.yml` | `renovate.json5` changes | Renovate config validation |

## BuildStream GHCR Cache

`just cache-proxy` runs `scripts/bst_ghcr_cache.py` on localhost: a Remote Asset / CAS / ByteStream gRPC server storing one zstd pack per artifact in `ghcr.io/projectsolstice/mercury-bst-cache` (tagged by SHA-256 of the Remote Asset URI).

- **Lazy pulls & incremental pushes**: packs download on demand and upload immediately after each build; `main` dispatches up to 3 continuations if a cold build hits the time budget.
- **Mercury-only, artifacts-only**: skips artifacts already served by `gbm.gnome.org` or `cache.freedesktop-sdk.io`, and refuses source pushes (so local checkout files / Secure Boot keys never leave the runner).
- **Parallel slices**: `kernel`, `desktop`, and `userland` push unsigned artifacts in parallel before `image` assembles `oci/mercury.bst`.

Desktop and userland select Mercury packages from the evaluated runtime graph and build them with `--deps none`. BuildStream still resolves build dependencies on cache misses. The kernel slice builds the complete unsigned boot layer. The image job pulls the full runtime closure once for assembly.

## Final image job

The image job uses a read-only cache. On signed builds, BuildStream resolves the EFI chain and signed modules as part of the final image graph after the unsigned base is ready. The key stays local through checkout.

BuildStream checks out a private copy of the prepared filesystem. The workflow removes the signing key before restoring metadata and running Chunkah. The checkout cannot share hardlinks with the cache because packaging changes file ownership, permissions and contents. Cache cleanup and VM tooling installation overlap packaging and must finish before VM testing.

CI keeps the final OCI layout and unpacks it with `umoci raw unpack`. It verifies the OCI labels and filesystem metadata before linting with Podman’s `--rootfs` mode. PRs boot this disposable tree over virtiofs with QEMU. The guest reports the runtime checks over serial. Local `just boot-test` still uses bcvk.

On main, the installer reads the same OCI layout that Skopeo publishes with zstd compression. The Secure Boot probe and install test run concurrently against the same image with separate disks and firmware. Both must pass before publishing.

Renovate tracks the `virt-firmware` PyPI version in the workflow. Build-labeled PRs use a disposable OVMF variable store and the public module certificate to check the enrollment command. Signed builds also boot the actual EFI chain.

## Secrets & Variables

| Name | Where | Purpose |
|---|---|---|
| `MERCURY_SECURE_BOOT_KEY` (secret) | `build.yml` | Secure Boot PEM private key (`main` only; removed in `if: always()`) |
| `CACHE_CLEANUP_TOKEN` (secret) | `prune-bst-cache.yml` | Classic PAT with package read/delete |
| `UPDATES_APP_CLIENT_ID` / `UPDATES_APP_PRIVATE_KEY` | `update-*.yml` | Org GitHub App for opening/merging update PRs |
| `UPDATES_SKIP` (repo var) | `update-sources.yml` | Space-separated elements to hold back |

All third-party GitHub Actions are pinned to full 40-char commit SHAs with exact release comments (`# vX.Y.Z`), audited by `zizmor`.
