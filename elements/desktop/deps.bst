# Desktop stack aggregate: niri + Triton + greetd + portals + secret service.
# kind: stack produces no filesystem output; the image layer composes from
# this element's dependency graph.
kind: stack

depends:
# Compositor and session
- desktop/niri.bst
# GNOME packages the same satellite release. Keep the Xwayland executable it
# launches as a separate runtime dependency.
- gnome-build-meta.bst:sdk/xwayland-satellite.bst
- freedesktop-sdk.bst:components/xwayland.bst
# The SPICE virtio port activates the daemon socket in supported guests.
- gnome-build-meta.bst:freedesktop-sdk-extra.bst:components/spice-vdagent.bst
- desktop/greetd.bst
- desktop/triton.bst
- freedesktop-sdk.bst:components/procps.bst
- gnome-build-meta.bst:gnomeos-deps/fprintd.bst
- desktop/adw-gtk3.bst
- gnome-build-meta.bst:sdk/adwaita-fonts.bst

# Portals (gnome + gtk) — element paths assumed from gnome-build-meta
# core-deps/; see docs/desktop-elements.md
- gnome-build-meta.bst:core-deps/xdg-desktop-portal.bst
- gnome-build-meta.bst:core-deps/xdg-desktop-portal-gnome.bst
- gnome-build-meta.bst:core-deps/xdg-desktop-portal-gtk.bst

# Secret service: oo7 (no gnome-keyring) + gcr's ssh-agent
- gnome-build-meta.bst:core-deps/oo7-daemon.bst
- gnome-build-meta.bst:core-deps/oo7-pam.bst
- gnome-build-meta.bst:core-deps/oo7-portal.bst
- gnome-build-meta.bst:gnomeos-deps/oo7-cli.bst
- gnome-build-meta.bst:sdk/gcr.bst

# GlobalShortcutsProvider for niri global shortcuts
- gnome-build-meta.bst:core/gnome-control-center.bst

# Core native desktop apps (Files/Nautilus + GVfs, Disks, Disk Usage Analyzer, Text Editor)
- overrides/meta-gnome-core-apps.bst
