---
name: local-ota
description: Tests bootc upgrades via a local zot registry (QEMU VM or physical hardware).
---

# Local & Hardware OTA Testing

## 1. Start Local Registry

```bash
sudo podman run -d --name egg-registry --replace \
  -p 5000:5000 -v egg-registry-data:/var/lib/registry \
  ghcr.io/project-zot/zot-minimal-linux-amd64:latest
```

## 2. Configure Insecure Registry on Test Target

Use `10.0.2.2:5000` inside QEMU user-mode networking, or `<build-host-ip>:5000` on physical hardware:

```bash
sudo tee /etc/containers/registries.conf.d/50-local-dev.conf <<'EOF'
[[registry]]
location = "10.0.2.2:5000"
insecure = true
EOF
```

## 3. Build, Push, Upgrade, Verify

```bash
just build
sudo podman push mercury:latest docker://localhost:5000/mercury:latest

# On target (first time):
sudo bootc switch 10.0.2.2:5000/mercury:latest
# Subsequent upgrades:
sudo bootc upgrade && sudo systemctl reboot
# Verify after reboot:
bootc status && systemctl --failed && journalctl -p err --since boot
# Revert to GHCR:
sudo bootc switch ghcr.io/projectsolstice/mercury:latest && sudo systemctl reboot
```

## Gotchas

- **Never use `--compression-format=zstd:chunked`** with local pushes — it breaks `bootc` composefs upgrades.
- **Same-content trap**: `bootc switch <tag>` is a no-op if the tag resolves to the booted digest; switch by `@sha256:...` digest if forcing a re-deploy.
