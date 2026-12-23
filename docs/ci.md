# CI Reference

Workflow YAML under `.github/workflows/` is the source of truth.

## Workflows

| Workflow | Trigger | Purpose |
|---|---|---|
| `validate.yml` | PRs, `main`, merge queue | `solstice_build validate`, `solstice_build test-cache-proxy`, submodule check, `zizmor` |
| `build.yml` | `main` pushes, `build`-labeled same-repo PRs, manual | Parallel `slice` builds → `image` (assemble `oci/mercury-base.bst`, sign with production keys on `main` or ephemeral test keys on PRs, pack, verify UKI, lint, negative Secure Boot probe + full `install-test` with Secure Boot & `swtpm` TPM2 PCR 11+7 auto-unlock; on `main`: push `:sha`, cosign sign+verify, tag `:latest` + `:YYYY.MM.DD`, SBOM attest) |
| `update-sources.yml` | Daily schedule, dispatch | Runs `scripts/update_sources.py` + `scripts/update_pr.py` per group (`updates.toml`); enables native GitHub auto-merge (`gh pr merge --auto --rebase`) for `automerge = true` groups |
| `build-health.yml` | Daily schedule, manual | Opens/closes an issue when `main` stops publishing |
| `prune-bst-cache.yml` | Weekly schedule, manual | Deletes GHCR cache packs >30d old outside `oci/mercury.bst`'s closure |
| `validate-renovate.yml` | `renovate.json5` changes | Renovate config validation |

## BuildStream GHCR Cache

`python3 -B -m tools.solstice_build cache-proxy start` runs `scripts/bst_ghcr_cache.py` on localhost: a Remote Asset / CAS / ByteStream gRPC server storing one zstd pack per artifact in `ghcr.io/projectsolstice/mercury-bst-cache` (tagged by SHA-256 of the Remote Asset URI).

- **Lazy pulls & incremental pushes**: packs download on demand and upload immediately after each build; re-running a timed-out job resumes from cache.
- **Mercury-only slices, runtime upstream mirror**: slice builds skip artifacts already served by `gbm.gnome.org` or `cache.freedesktop-sdk.io` (avoiding build-only deps like LLVM/Rust) and refuse all source pushes. After `Build image` (before any signing key is staged), `image` mirrors `oci/layers/mercury-stack.bst`'s runtime closure into GHCR so subsequent runs pull from GHCR instead of `gbm.gnome.org`.
- **Parallel slices**: `kernel`, `desktop`, and `userland` push unsigned artifacts in parallel before `image` assembles `oci/mercury.bst`. The `desktop` and `userland` slices extract Mercury packages from the evaluated runtime graph and build them with `--deps none` (BuildStream still resolves build dependencies on misses); `kernel` builds the full unsigned boot layer. The `image` job pulls the complete runtime closure once for assembly.

## Final image job

The `image` job uses a read-only cache for the signed build. On `main`, BuildStream stages the production Secure Boot and PCR 11 signing keys (`MERCURY_SECURE_BOOT_KEY` / `MERCURY_PCR_SIGNING_KEY`); on `build`-labeled PRs, CI generates throw-away ephemeral test keys with `openssl` under `files/boot-keys/private/` (leaving `files/boot-keys/modules/linux-module-cert.crt` untouched so `linux.bst` stays cached) so PRs exercise the exact same signed UKI, Secure Boot, LUKS2, and TPM2 pipeline without accessing production secrets. Cache cleanup and VM tooling setup run in the background while Chunkah packs the image, and both finish before VM tests start.

CI keeps the resulting OCI layout, verifies its config labels, unpacks it with `umoci raw unpack`, checks the restored filesystem metadata, runs `solstice_build verify-uki` and `solstice_build lint` via Podman's `--rootfs` mode, and runs the negative Secure Boot probe (`untrusted` + `modified`) concurrently with `solstice_build vm-test` (unencrypted + LUKS2 + `swtpm` PCR 11+7 auto-unlock). On `main`, CI then publishes with `skopeo copy` (zstd-compressed) once both pass.

Renovate tracks `virt-firmware` in `build.yml`, `bst2`/`chunkah` in `image.toml`, and `cosign` in `files/system/usr/bin/mercury`.

## Secrets & Variables

| Name | Where | Purpose |
|---|---|---|
| `MERCURY_SECURE_BOOT_KEY` (secret) | `build.yml` | Secure Boot PEM private key (`main` only; removed in `if: always()`) |
| `MERCURY_PCR_SIGNING_KEY` (secret) | `build.yml` | TPM2 PCR 11 RSA-2048 PEM private key (`main` only, staged only for `ukify`; removed in `if: always()`) |
| `CACHE_CLEANUP_TOKEN` (secret) | `prune-bst-cache.yml` | Classic PAT with package read/delete |
| `UPDATES_APP_CLIENT_ID` / `UPDATES_APP_PRIVATE_KEY` | `update-*.yml` | Org GitHub App for opening/merging update PRs |
| `UPDATES_SKIP` (repo var) | `update-sources.yml` | Space-separated elements to hold back |

All third-party GitHub Actions are pinned to full 40-char commit SHAs with exact release comments (`# vX.Y.Z`), audited by `zizmor`.
