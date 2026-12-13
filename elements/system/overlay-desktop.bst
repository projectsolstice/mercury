kind: manual

sources:
- kind: local
  path: files/system/desktop
  directory: overlay

build-depends:
- build-tools/sandbox-tools.bst
- freedesktop-sdk.bst:public-stacks/runtime-minimal.bst

variables:
  strip-binaries: ""

config:
  install-commands:
  - cp -rT overlay "%{install-root}"
  - |
    wallpaper="$(cat "%{install-root}/usr/share/mercury/triton/default-wallpaper")"
    test -f "%{install-root}${wallpaper}"
    install -Dm644 "%{install-root}/usr/share/mercury/triton/default-wallpaper" \
      "%{install-root}/etc/skel/.local/state/triton/wallpaper"
    printf '# Seed the Triton login screen fallback wallpaper once; `L` leaves existing files alone.\nL /var/lib/triton-greeter/wallpaper - - - - %s\n' "${wallpaper}" | \
      install -Dm644 /dev/stdin "%{install-root}%{indep-libdir}/tmpfiles.d/mercury-wallpaper.conf"
  - "%{install-extra}"
