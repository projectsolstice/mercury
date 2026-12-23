# Tailscale mesh VPN daemon and CLI (static official release).
kind: manual

sources:
- kind: tar
  url: tailscale_pkgs:tailscale_1.106.6_amd64.tgz
  ref: c5913f5e0ffe507759df6bdc318c6668b808dd798dd48ccdb085403c3b702eb7
- kind: remote
  url: github-raw:tailscale/tailscale/v1.106.6/LICENSE
  ref: a7ca6186a7963a0a60740f6047760eecd7a0234e8c38bd7e1e0bbcb324bda45b
  filename: LICENSE

build-depends:
- build-tools/sandbox-tools.bst
- freedesktop-sdk.bst:public-stacks/runtime-minimal.bst
- freedesktop-sdk.bst:components/sed.bst

variables:
  strip-binaries: ""

config:
  install-commands:
  - |
    install -Dm755 -t "%{install-root}%{bindir}" tailscale tailscaled
  - |
    sed -e 's|/usr/sbin/tailscaled|/usr/bin/tailscaled|g' \
        -e '/^EnvironmentFile=/d' \
        systemd/tailscaled.service > tailscaled.service.patched
    sed -i '/^\[Service\]/a Environment=FLAGS=' tailscaled.service.patched
    sed -i '/^\[Service\]/a Environment=PORT=41641' tailscaled.service.patched
    install -Dm644 tailscaled.service.patched \
      "%{install-root}%{indep-libdir}/systemd/system/tailscaled.service"
  - |
    install -Dm644 /dev/null "%{install-root}%{indep-libdir}/systemd/system-preset/80-tailscale.preset"
    cat > "%{install-root}%{indep-libdir}/systemd/system-preset/80-tailscale.preset" <<'PRESET'
    enable tailscaled.service
    PRESET
  - |
    install -Dm644 LICENSE "%{install-root}%{datadir}/licenses/tailscale/LICENSE"
  - |
    %{install-extra}
