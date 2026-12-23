# Mercury

Personal bootc OCI desktop OS (**niri** + **Triton**), built from source with BuildStream 2 on top of `gnome-build-meta` + `freedesktop-sdk`. Single `x86_64` image, one rolling `:latest` stream.

Live roadmap and work tracking live on the **[Project Solstice](https://github.com/orgs/projectsolstice/projects/1)** GitHub Project and repository Issues.

## Stack boundaries (route changes to the right repo)

- **Mercury (this repo)** — immutable base OS: kernel, drivers, hardware support, boot/Secure Boot, systemd services, portals, and core desktop/container plumbing. Do not add standalone CLI tools or dev libraries here unless they require host system integration (udev rules, systemd units, PAM, D-Bus, polkit).
- **Jupiter (`projectsolstice/jupiter`)** — headless server sibling (pure `freedesktop-sdk`, rootless Podman + Quadlets, Tailscale).
- **`kuiper` (`../kuiper`)** — unprivileged user package layer backed by `nixpkgs-unstable` (`cache.nixos.org`). Owns daily CLI tools and C/Rust/gamedev libraries (`kpx add <pkg>`).
- **Triton (`projectsolstice/triton`)** — graphical desktop/UI layer: shell, panel, launcher, notifications, greeter, lock screen, settings, and system monitor. Keep UI work in Triton rather than shell-script glue in Mercury.

## Non-negotiable technical invariants

- **BuildStream only**: No `dnf`, `rpm-ostree`, COPRs, Containerfile overlays, or post-build package installs. All OS changes go through `.bst` elements.
- **Containerized `bst`**: Always run `mise run bst ...` (or `python3 -B -m tools.solstice_build bst ...`), never a host `bst` binary. Run `mise tasks` before inventing commands.
- **Layer element kinds**: Filesystem-producing OCI layers use `kind: compose`. `kind: stack` only aggregates dependencies and produces no files.
- **Deterministic builds**: No network access, timestamps, hostnames, user identity, or mutable branch refs in elements. Generate Rust crate blocks with `python3 scripts/generate_cargo_sources.py <Cargo.lock>`.
- **Junction patches**: Patch junctions via `patch_queue` in `patches/`; never edit staged junction contents.
- **Network sources**: Every `.bst` element with a network source must be registered in `updates.toml` (enforced by `mise run doctor`).
- **CI & security**: Pin third-party GitHub Actions to full 40-char commit SHAs with an exact release comment (e.g. `# v7.0.1`). Never expose secrets or weaken Secure Boot / cosign signing.

## Workflow

- Work on feature branches targeting `main`. Never push directly to `main`.
- **Issue tracking**: Track tasks and bugs as GitHub Issues in the repo where code changes (use `mercury` + the `cross-repo` label and GitHub sub-issues for cross-cutting work). Reference `Closes #<n>` in PRs so **[Project Solstice](https://github.com/orgs/projectsolstice/projects/1)** auto-updates. Do not duplicate live checklists in markdown.
- Run `mise run doctor` for script/workflow changes and `mise run validate` for BST/image changes. Run full builds and VM boot tests in CI (label a PR `build` to run `build.yml` on a PR).
- Report only checks actually run; never claim CI is green while runs are pending or failing.
- Commits use `<type>(<scope>): <description>` with an `Assisted-by:` trailer (never `Co-authored-by:`).
- Executable config (`.github/workflows/`, `elements/`, `image.toml`, `mise.toml`, `tools/`, tests) is the source of truth; fix prose when it disagrees.

## Skills

Load only the skill matching the task from `.agents/skills/`:

- `mercury-buildstream` — `.bst` elements, packaging (Rust/Go/Zig/C), junctions, patches, `updates.toml`
- `mercury-image` — OCI layer assembly, boot/Secure Boot boundary, Chunkah, VM boot tests, local OTA
- `mercury-desktop` — niri, Triton, greetd, portals, `oo7`, theming, session defaults
- `mercury-ci` — GitHub Actions workflows, GHCR artifact cache proxy, signing/publishing, `mercury` CLI
