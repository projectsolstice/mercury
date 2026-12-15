kind: junction

sources:
- kind: git_repo
  url: gnome:gnome-build-meta.git
  track: gnome-51
  ref: 51.2-1-gf9deeaf49d2f83b79768955456ca68ff86f93d05
- kind: patch_queue
  path: patches/gnome-build-meta

config:
  options:
    arch: '%{arch}'
    # No remote-execution service: call compilers directly instead of
    # routing every compile through recc into nested local sandboxes, which
    # exhausted the bst2 container's process limit (posix_spawn EAGAIN in
    # systemd-base). All recc variables are environment-nocache, so cache
    # keys, and therefore gbm.gnome.org artifact hits, are unchanged.
    recc: passthrough
    x86_64_v3: false

  overrides:
    # This along with the patches is required and has to match what gnome-build-meta is using
    freedesktop-sdk.bst: freedesktop-sdk.bst

    # Trim GNOME core apps to the native set kept on the image
    core/meta-gnome-core-apps.bst: overrides/meta-gnome-core-apps.bst

    # Override to track bootc ahead of gnome-build-meta upstream (gnome-51 is at v1.16.6)
    # and carry patches/bootc/blockdev-probe-missing-partition-types.patch.
    # Drop once upstream bootc or fdsdk's lsblk fixes partition-type probing and GBM catches up.
    gnomeos-deps/bootc.bst: overrides/bootc.bst

    # Install dnsmasq under %{prefix}; see the element for the exit condition
    freedesktop-sdk-extra.bst:components/dnsmasq.bst: overrides/dnsmasq.bst

    gnomeos-deps/plymouth-gnome-theme.bst: boot/plymouth-mercury-theme.bst

    # Replace the element so the OCI image generates Mercury's os-release file
    oci/integration/os-release.bst: oci/os-release.bst

    # Kernel modules: signed in publish builds, plain everywhere else
    gnomeos/initramfs/signed-modules.bst: kernel/unsigned-modules.bst
    (?):
    - secure_boot_signing == true:
        gnomeos/initramfs/signed-modules.bst: kernel/signed-modules.bst

    plugins/buildstream-plugins.bst: plugins/buildstream-plugins.bst
    plugins/buildstream-plugins-community.bst: plugins/buildstream-plugins-community.bst
