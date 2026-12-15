# Mercury's package manifest: core tools and services layered over the
# freedesktop-sdk runtime. Desktop-session content lives in desktop/deps.bst
# and system overlays in system/deps.bst (see oci/layers/mercury-stack.bst).
kind: stack

depends:
  # ── boot ─────────────────────────────────────────────────────────────
  - boot/plymouth-mercury-theme.bst
  # efibootmgr and mokutil stay in every image: the Secure Boot tools in
  # the boot layer (oci/layers/boot-stack.bst) run them but cannot carry them.
  - boot/efibootmgr.bst
  - gnome-build-meta.bst:freedesktop-sdk-extra.bst:components/mokutil.bst
  - gnome-build-meta.bst:core-deps/systemd-ukify.bst

  # ── system ───────────────────────────────────────────────────────────
  # SDK 26.08 no longer includes coreutils in runtime-minimal.
  - freedesktop-sdk.bst:bootstrap/coreutils.bst
  - gnome-build-meta.bst:freedesktop-sdk-extra.bst:components/zram-generator.bst
  - system/xdg-terminal-exec.bst
  - system/tailscale.bst
  - gnome-build-meta.bst:freedesktop-sdk-extra.bst:components/fish.bst
  - freedesktop-sdk.bst:components/which.bst
  # sshd's privilege-separation user, /var/empty and sshd.service (preset
  # disabled). The openssh element ships sshd without them; without the
  # user, every sshd (including systemd-ssh-generator's) exits at once.
  - freedesktop-sdk.bst:components/openssh-systemd.bst
  - gnome-build-meta.bst:core-deps/fwupd.bst

  # ── auth ─────────────────────────────────────────────────────────────
  - auth/sudo-rs.bst
  - auth/pam.bst
  - auth/pam-u2f.bst

  # ── hardware ─────────────────────────────────────────────────────────
  - hardware/alsa-utils.bst
  - hardware/usbmuxd.bst
  - hardware/ifuse.bst
  - hardware/lm-sensors.bst
  - hardware/ddcutil.bst
  - hardware/intel-media-driver.bst

  # ── fonts ────────────────────────────────────────────────────────────
  - fonts/nerd-fonts-symbols.bst

  # ── virtualization and containers ────────────────────────────────────
  - virt/virtualization.bst
  - virt/distrobox.bst
  - virt/nspawn.bst
  - freedesktop-sdk.bst:components/podman.bst
  - freedesktop-sdk.bst:components/skopeo.bst
  - freedesktop-sdk.bst:components/containers-common.bst

  # ── apps and CLI tools ───────────────────────────────────────────────
  - apps/ghostty.bst
  - apps/ydotool.bst
  - apps/kanata.bst
  - gnome-build-meta.bst:freedesktop-sdk-extra.bst:components/just.bst
  - gnome-build-meta.bst:freedesktop-sdk-extra.bst:components/wl-clipboard.bst

  # ── developer tools ──────────────────────────────────────────────────
  - freedesktop-sdk.bst:components/git.bst
  - freedesktop-sdk.bst:components/git-lfs.bst

  # ── diagnostics ──────────────────────────────────────────────────────
  - diagnostics/powertop.bst
  - freedesktop-sdk.bst:components/bpf-maybe.bst
  - freedesktop-sdk.bst:components/dmidecode.bst
