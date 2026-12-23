kind: manual

sources:
- kind: local
  path: files/system
  directory: overlay

build-depends:
- build-tools/sandbox-tools.bst
- freedesktop-sdk.bst:public-stacks/runtime-minimal.bst

variables:
  strip-binaries: ""

config:
  install-commands:
  - cp -rT overlay "%{install-root}"
  - find "%{install-root}" -type d -name __pycache__ -exec rm -rf {} +
  - find "%{install-root}" -name '*.pyc' -delete
  # Git stores executable bits and symlinks. Only sudoers needs a custom mode.
  - chmod 0440 "%{install-root}/etc/sudoers.d/mercury-bootc"
  - |
    wallpaper="$(cat "%{install-root}/usr/share/triton/default-wallpaper")"
    test -f "%{install-root}${wallpaper}"
    printf '# Seed the Triton login screen fallback wallpaper once; `L` leaves existing files alone.\nL /var/lib/triton-greeter/wallpaper - - - - %s\n' "${wallpaper}" | \
      install -Dm644 /dev/stdin "%{install-root}%{indep-libdir}/tmpfiles.d/mercury-wallpaper.conf"
  - "%{install-extra}"
