# Desktop stack

Mercury runs niri with [Triton](https://github.com/projectsolstice/triton),
greetd, GNOME and GTK portals, oo7 Secret Service, and the gcr SSH agent.
`desktop/deps.bst` groups the desktop packages for the image layer.

| Element | Role |
|---|---|
| `desktop/niri.bst` | Compositor, `niri-session`, systemd user units, and the Wayland session entry. Mercury patches the Secret portal to use oo7. |
| `desktop/triton.bst` | Shell, greeter frontend, settings, system monitor, and lock screen. Handles bootc update reminders. Built from a pinned release tag with Cargo dependencies staged by BuildStream. |
| `desktop/greetd.bst` | Login daemon, greeter account, PAM services, and graphical boot preset. |
| `gnome-build-meta.bst:sdk/xwayland-satellite.bst` | X11 compatibility for niri using Xwayland from `freedesktop-sdk`. |
| `gnome-build-meta.bst:freedesktop-sdk-extra.bst:components/spice-vdagent.bst` | SPICE guest integration. The virtio channel activates the daemon socket, and the graphical session starts the agent when the socket exists. The agent uses XRandR for resize requests and cannot set native niri output modes. |

## Defaults and session startup

[Triton's image setup](https://github.com/projectsolstice/triton#images-and-packages)
seeds the niri configuration under `/etc/skel/.config` during the BuildStream
install phase and enables `triton.service` alongside `niri.service`. Triton
launches apps through niri so each gets its own systemd scope.

On VT1, greetd starts Triton's greeter wrapper as the `greeter` user, launching
a standalone compositor with
[Triton's greeter config](https://github.com/projectsolstice/triton/blob/master/dist/greetd/niri.kdl).
If it fails, `agreety` falls back to a text login on the same VT. Successful
login starts the user's `niri-session` and its user services.

Mercury's `greetd` PAM service handles password login and unlocks oo7. The lock
screen uses the password-only `triton-lock` service and `fingerprint-auth` for
fingerprint unlock. Greeter logs are tagged `triton-greeter` in the journal.

## Runtime support

Triton generates its palette and GTK 4 styles; Mercury ships `adw-gtk3` for
native GTK 3 apps. Flatpak Qt apps theme through their KDE/Qt runtime and
`xdg-desktop-portal`.

GTK 4 and libadwaita are included in the image. Mercury's default Flatpak
override grants sandboxed apps read-only access to Triton's GTK CSS under
`$XDG_CONFIG_HOME/gtk-4.0`
([Flatpak desktop integration](https://docs.flatpak.org/en/latest/desktop-integration.html#theming)).

GeoClue and Orca are optional integrations for location-based time zones and
screen reading.

Mercury supplies PipeWire and its PulseAudio CLI tools, NetworkManager, BlueZ,
UPower, UDisks, GNOME and GTK portals, and `ddcutil`. Triton uses `procps` for
Ghostty theme reloads and Mercury's GIO launcher for opening links and files
([Triton runtime checks](https://github.com/projectsolstice/triton/blob/master/crates/triton/src/doctor.rs)).

## Verification

Run `just validate` locally and build affected desktop elements in CI. The
image boot test validates both niri configs, checks that greetd starts Triton,
and verifies the shell is enabled for users. Test login and lock on a running
system to verify authentication.
