kind: stack

depends:
  - desktop/deps.bst
  - system/deps.bst
  - deps.bst
  - oci/os-release.bst

  - freedesktop-sdk.bst:components/linux-firmware.bst
  # The kernel, modules and initramfs ship in the boot layer
  # (oci/layers/boot.bst), so this stack never depends on secure_boot_signing.

  - gnome-build-meta.bst:gnomeos-deps/bootc.bst
  - freedesktop-sdk.bst:components/shadow.bst
  - freedesktop-sdk.bst:vm/config/sudo.bst

public:
  bst:
    integration-commands:
      # freedesktop-sdk's platform.bst pulls in components/libgamemode.bst,
      # but Mercury ships no gamemoded daemon, so the client is dead weight
      # and `gamemoderun` fails on D-Bus activation. Flatpak apps use their
      # own runtime copy.
      - rm -fv %{bindir}/gamemoderun %{libdir}/libgamemode.so* %{libdir}/libgamemodeauto.so*
      - rm -rfv %{datadir}/licenses/freedesktop-sdk/gamemode

      # Drop gnomeos-deps/zswap-generator.bst. Its default swap file lives on
      # the read-only root at /swap; Mercury uses upstream zram-generator.
      - rm -rf /usr/lib/systemd/system-generators/zswap-generator /usr/lib/zswap-generator /usr/lib/sysctl.d/50-zswap.conf

      - rm -rfv /boot /run
      - mkdir -p /tmp && rm -rfv /tmp/* /tmp/.[!.]* /tmp/..?*

      # Required for bootc to create the image
      - mkdir /boot
      - mkdir /run
      - chmod 1777 /tmp
      - mkdir /sysroot

      # Remove link paths first: ln -s nests inside an existing directory.
      - rm -rfv /home /root /nix /opt /mnt /srv /var /ostree /usr/lib/ostree/prepare-root.conf /usr/local
      # Mount points for bind mounts
      - mkdir /home /root /nix
      - mkdir -p /var/home /var/roothome /var/nix/store /var/opt /var/mnt /var/srv /var/tmp
      # Relative targets: bootc container lint rejects absolute ones.
      - ln -sT var/opt /opt
      - ln -sT var/mnt /mnt
      - ln -sT var/srv /srv
      - ln -sT ../var/usrlocal /usr/local

      - touch /etc/machine-id
      - |
        for sh in /usr/bin/sh /usr/bin/bash /usr/bin/fish; do
          grep -Fxq "$sh" /etc/shells || echo "$sh" >> /etc/shells
        done
