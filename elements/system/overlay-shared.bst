kind: manual

sources:
- kind: local
  path: files/system/shared
  directory: overlay

build-depends:
- build-tools/sandbox-tools.bst
- freedesktop-sdk.bst:public-stacks/runtime-minimal.bst

variables:
  strip-binaries: ""

config:
  install-commands:
  - cp -rT overlay "%{install-root}"
  # Git stores executable bits and symlinks. Only sudoers needs a custom mode.
  - chmod 0440 "%{install-root}/etc/sudoers.d/mercury-bootc"
  - "%{install-extra}"
