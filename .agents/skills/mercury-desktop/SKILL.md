---
name: mercury-desktop
description: Package and configure niri, Triton, greetd, portals, oo7, theming, and desktop session defaults in Mercury.
---

# Mercury Desktop

Mercury's desktop stack is **niri** + **Triton** + **greetd**, wired in `elements/desktop/deps.bst` (see [`docs/desktop-elements.md`](../../../docs/desktop-elements.md)).

## Invariants

- **Triton defaults**: Seed defaults with `triton init --root` during BuildStream install. Use Triton's shipped user unit and greeter wrapper.
- **Session & greeter**: Keep the greeter in its standalone niri compositor (`greetd` on VT1). Start the user shell via `niri.service` in `session.slice` so niri launches apps in their own systemd scopes for `systemd-oomd`.
- **Auth & secrets**: Preserve `oo7` (`oo7-daemon`, `oo7-pam`, `oo7-portal`) and `gcr` ssh-agent. Keep password (`triton-lock`) and fingerprint (`fingerprint-auth`) unlock in separate PAM services.
- **Theming**: Triton generates its palette and GTK 4 CSS (`$XDG_CONFIG_HOME/gtk-4.0`, exposed read-only to Flatpaks via `files/system/usr/share/mercury/flatpak-overrides/global`). Adw GTK3 handles native GTK 3 apps. Flatpak Qt apps theme through their own KDE/Qt Flatpak runtime + `xdg-desktop-portal`.
- **Updates & testing**: Track `niri`, `triton`, and `greetd` in the `core` group in `updates.toml`. Run `just validate` locally and build/boot-test in CI; exercise login and lock screen when changing startup or PAM.
