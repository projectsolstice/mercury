# CI reference

Overview of Mercury's CI. Workflow YAML is the source of truth.

## Pipeline

| Workflow | Trigger | Purpose |
|---|---|---|
| `validate.yml` | PRs and pushes to `main`, merge queue | Script checks, patch drift, BST element graph, zizmor workflow lint |
| `build.yml` | Relevant pushes to `main`, `build`-labeled same-repo PRs, manual, self-dispatched continuations | Parallel BST slice builds (`slice`) → single `image` job (BST assemble → export → chunkify → lint → boot test; on `main` also read-only Secure-Boot sign, install-test, push `:sha`, keyless cosign sign+verify, tag `:latest` and `:VERSION.DATE`) → `sbom` attestation |
| `update-sources.yml` | Daily schedule, dispatch | Plans active groups from `updates.toml` and opens one PR per updated group (3-day cooldown on third-party `routine` updates) |
| `update-automerge.yml` | `Build Mercury` completes | Merges `automerge`-labeled update PRs after Validate, `zizmor`, bot authorship, and the boot-tested build pass on their head commit |
| `build-health.yml` | Daily schedule, manual | Opens an issue when main stops publishing; closes it once main builds again |
| `prune-bst-cache.yml` | Weekly schedule, manual (report only unless `delete`) | Deletes cache packs older than 30 days outside the image's closure |
| `validate-renovate.yml` | Changes to `renovate.json5` | Config validation |

## Updates

| What | Updated by | Lands |
|---|---|---|
| GitHub Actions pins, zizmor, renovate-config-validator | Renovate | Renovate merges once every check is green |
| bst2 image digest (`Justfile`), bcvk release (`build.yml`) | Renovate | Labeled `build`; a person merges after the full build is green |
| BuildStream sources, `routine` group | `update-sources.yml` | `auto/update-routine` PR; merges itself after the boot-tested build (third-party updates wait for 3-day cooldown; `triton`/`kuiper` apply immediately) |
| BuildStream sources, `core` and `junctions` groups | `update-sources.yml` | `auto/update-core`, `auto/update-junctions` PRs; a person merges |

Renovate covers versions outside BuildStream; it cannot re-pin source
checksums, regenerate cargo sources, or check patch queues, which
`bst source track` does. A workflow tool version pinned under a
`# renovate: datasource=... depName=...` comment is picked up automatically.

Source updates commit one update per commit on `auto/update-<group>` and
force-push it daily (`core` and `junctions` run Mon & Thu UTC on schedule;
the `plan` job avoids starting idle runners on other days). A branch carrying a
commit from anyone other than the bot is left alone, so a person can fix an
update in place. An update PR is labeled `build`; `routine` PRs are also
labeled `automerge` unless an update jumps a major version. `update-automerge.yml`
verifies `app/mercury-updates` PR authorship, bot-only commit emails, the `image`
job (boot test), `validate`, and `zizmor` on the PR's exact head commit, and
rebases so each update stays a separate commit on main. Manual runs can set
`ignore_cooldown: true` on `workflow_dispatch` to bypass the 3-day cooldown.

Both workflows require the org-level updates App token: pushes and merges made
with `GITHUB_TOKEN` start no workflows, so PRs would get no checks and merged
updates would never publish. `update-sources.yml` fails closed if the App is
unavailable.

| Setting | Kind | Purpose |
|---|---|---|
| `UPDATES_APP_CLIENT_ID` | org variable | Client ID of the updates App (Contents, Pull requests, Issues: write; Checks, Actions: read) |
| `UPDATES_APP_PRIVATE_KEY` | org secret | Private key of the updates App |
| `UPDATES_SKIP` | repo variable | Space-separated owners to hold back, e.g. while an upstream release is broken |

## Stream model

One image, one stream. Every successful `main` build publishes:

- `:<commit-sha>`: immutable, always
- `:latest`: rolling stream tag
- `:VERSION.DATE` (`YYYY.MM.DD`): dated tag for pinning/rollback

There is no `testing`/`next`/`stable` promotion, no stable release workflow,
and no rollback workflow: roll back by rebasing to a dated tag or reverting
the merge.

## BuildStream cache

Mercury runs its own artifact cache without a server. `just cache-proxy`
starts `scripts/bst_ghcr_cache.py` on the runner: a localhost BuildStream
remote (Remote Asset, CAS and ByteStream over gRPC) that stores one
zstd-compressed pack per artifact in the `mercury-bst-cache` ghcr package,
tagged by the SHA-256 of the artifact's Remote Asset URI.

- **Lazy pulls.** Nothing is restored up front. A pack is downloaded only
  when BuildStream asks for that artifact, so a run whose final image is
  already cached transfers one artifact.
- **Incremental pushes.** On `main` and same-repo `build`-labeled PRs, each
  unsigned artifact is uploaded as soon as it is built. A run that hits its
  time budget keeps everything it finished, and `build.yml` dispatches up to
  three continuation runs on `main` that resume from the cache, so a cold
  build completes without anyone pressing re-run.
- **Only what Mercury builds.** Before uploading, the proxy asks
  `gbm.gnome.org` and `cache.freedesktop-sdk.io` whether they serve the
  artifact and skips it if they do. It reads blobs straight from casd's
  object store, so a push copies nothing through gRPC.
- **Artifacts only.** Source pushes are refused: a source, including the
  combined element-sources entry, can carry files staged from the checkout,
  and the signing pass stages the Secure Boot private key. The signing pass
  inside `image` switches the proxy to read-only before staging that key;
  fork PRs are blocked from `build.yml` entirely.

## Parallel slices

`build.yml` first builds the image's slices on separate runners (the `slice`
matrix): `kernel` (`oci/layers/boot.bst`), `desktop` (`desktop/deps.bst`),
and `userland` (`deps.bst`, `system/deps.bst`). Their Mercury-built elements
are disjoint, so each slice pushes its own unsigned artifacts and none repeats
another's work; a slice with nothing to rebuild only pulls. The `image` job
then assembles, exports, chunkifies, lints, and boot-tests `oci/mercury.bst`
on one runner (avoiding intermediate OCI pack transfers and duplicate PR
builds). On `main`, `image` switches the cache proxy to read-only before
staging the Secure Boot key. After export and key removal, the rechunked
image must pass the Secure Boot probe and `install-test` before publication.

Run `bash scripts/secure_boot_test.sh IMAGE` against a signed local Podman
image. Set `ROOTFUL=1` for the rootful store. The probe needs KVM, QEMU,
Secure Boot OVMF, virt-fw-vars, mtools, dosfstools, cpio and static BusyBox.
Override `OVMF_CODE` and `OVMF_VARS` with absolute paths to a matching secure
firmware and blank variable template outside Ubuntu.

The probe uses disposable firmware variables and an isolated FAT image.
It checks the Microsoft-trusted shim, Mercury-signed systemd-boot and kernel,
and integrity lockdown in a minimal test initramfs. Without the Mercury MOK,
shim must report a security violation. With the MOK restored and a byte
changed in the signed kernel, systemd-boot must reject the kernel. A timeout
alone never counts as a pass.
The separate install test covers the production initramfs and installed OS.
Neither test drives interactive MokManager enrollment on physical firmware.

Slices run on `main`, `workflow_dispatch`, and same-repo `build`-labeled PRs
(fork PRs are blocked). Because BuildStream artifacts are content-addressed by
strict cache key, caching unsigned PR builds speeds up PR iteration and lets
the post-merge `main` build reuse them directly. When an element is added
outside the three slice targets it is still built by `image`, just not in
parallel.

The proxy is the first artifact remote in `buildstream-ci.conf`, ahead of
the public caches: a miss there is a localhost round trip, while a miss on
a public cache costs minutes of retries.

To check a package's artifact key against the public caches locally, run
`just bst artifact show --deps none <element>` (see
[BuildStream artifact show](https://docs.buildstream.build/master/using_commands.html#bst-artifact-show)).
`available` means an upstream cache hit. Use the default upstream remotes for
local checks, because the Mercury CI proxy fetches an artifact pack when its index is
queried.

`just test-cache-proxy` runs the proxy against an in-process fake registry
inside the bst2 container; `validate.yml` runs it on every PR.

`prune-bst-cache.yml` keeps every artifact in the current
`oci/mercury.bst` closure (both values of `secure_boot_signing`), not just
those a recent run touched, because a run that finds the final image cached
never touches its inputs. It deletes versions older than 30 days with no
live tag, using `CACHE_CLEANUP_TOKEN`, and refuses to run when the closure
looks incomplete or more than half the cache would go.

## Secrets and variables

| Name | Where | Purpose |
|---|---|---|
| `MERCURY_SECURE_BOOT_KEY` (secret) | `build.yml` | PEM private key for Secure Boot chain signing, main only |
| `CACHE_CLEANUP_TOKEN` (secret) | `prune-bst-cache.yml` | Classic PAT with package read/delete for weekly cache pruning (`build.yml` uses `GITHUB_TOKEN`) |

PR jobs never receive `MERCURY_SECURE_BOOT_KEY` and never push; fork PRs are
blocked from the `build` label gate entirely. The Secure Boot key is written
to a file for the signing pass and removed in an `if: always()` step.

## Third-party actions

Every action is pinned to a full commit SHA with a version comment;
the `no-floating-action-tags` pre-commit hook enforces it. The comment names
the exact release (`# v2.90.11`, not `# v2`): zizmor's online audit fails
Validate as soon as a floating major tag moves past the pinned commit.
