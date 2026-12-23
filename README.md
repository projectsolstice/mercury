<p align="center"><picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/logo/mercury-wordmark-on-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="assets/logo/mercury-wordmark-on-light.svg">
  <img src="assets/logo/mercury-wordmark.svg" alt="mercury" width="480">
</picture></p>

# Mercury

A personal bootc OCI desktop: **niri** + **Triton**, built from source with
[BuildStream 2](https://buildstream.build/) on top of `gnome-build-meta` and
`freedesktop-sdk`.

Mercury started as a fork of
[projectbluefin/dakota](https://github.com/projectbluefin/dakota) (descended
from [neptuno](https://github.com/projectbluefin/neptuno)). Credit for the
build machinery, element layout, and patch discipline goes to the dakota
maintainers.

## What it is

- niri scrollable-tiling Wayland compositor with the
  [Triton](https://github.com/projectsolstice/triton) desktop shell
- System libraries and toolchain from `freedesktop-sdk`, desktop stack from
  `gnome-build-meta` (no RPMs, no Containerfile, no `dnf`)
- Baseline `x86-64` SDK builds reuse GNOME OS and `freedesktop-sdk` caches.
  Niri and Triton use ThinLTO and require `x86-64-v3` on desktop and build hosts.
- `systemd-boot`, Secure Boot signed, on bootc's composefs backend
- Atomic image updates via `bootc`, pinned or rolled back by tag

## Install and update

Mercury uses bootc's composefs backend rather than ostree
([ADR 0001](docs/adr/0001-sealed-uki-boot.md)). Because bootc cannot migrate
an ostree install to composefs, `bootc switch` from another image will not
work. Install fresh onto a btrfs root.

```bash
# Install to a disk from any machine with podman (wipes the disk):
sudo podman run --rm --privileged --pid=host \
    -v /dev:/dev -v /var/lib/containers:/var/lib/containers \
    --security-opt label=type:unconfined_t \
    ghcr.io/projectsolstice/mercury:latest \
    bootc install to-disk --wipe /dev/sdX

# On the installed system:
bootc upgrade
```

Each build publishes `:latest`, an immutable `:VERSION.DATE` tag, and a
`:<commit-sha>` tag. To roll back, switch to an earlier dated tag; the
composefs backend does not roll back automatically yet.

## Secure Boot

CI signs the kernel, kernel modules, `systemd-boot`, and `fwupd`'s EFI loader
with Mercury's Secure Boot key, booting through Fedora's shim. Enroll the key
on an installed system with:

```bash
sudo /usr/libexec/mercury-secure-boot enroll
```

On a machine that does not yet trust Mercury, boot the installer with Secure
Boot off. Keep your disk recovery passphrase available. If enrollment was
queued during setup, skip the command above. Reboot, confirm **Enroll MOK**
in MokManager with the password `mercury`, then enable Secure Boot in firmware.
Check the running installation with `sudo /usr/libexec/mercury-secure-boot status`.
Look for Secure Boot enabled, the Mercury key enrolled, and `[integrity]` in
the lockdown line. A pending key still needs confirmation at the console.

## Verify

Images are signed keylessly with cosign. See [SECURITY.md](SECURITY.md) for
verification commands.

## Building

```bash
mise run validate   # Static hygiene checks, unit tests, and full BST graph
mise run build      # Build oci/mercury.bst and export to Podman
mise run vm:test    # QEMU unencrypted + LUKS2 + Secure Boot + TPM2 test
mise run vm:boot    # Boot an ISO or disk with serial console + SMBIOS root autologin
```

Requires `podman`, `mise` (or `python3 -B -m tools.solstice_build`), and ~100 GB of disk space. See [AGENTS.md](AGENTS.md)
for the workflow and [docs/build.md](docs/build.md) for details.

## Scope

Single-maintainer personal OS. No `aarch64`, no NVIDIA variant, no gaming
spin, no stable/next streams: one rolling `:latest`.

## Known gaps

See [open issues](https://github.com/projectsolstice/mercury/issues).
