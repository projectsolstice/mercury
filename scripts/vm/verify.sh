#!/usr/bin/env bash
# Run directly by the installed VM, or sourced by boot-test with vm_ssh.
set -u

check() {
    local name=$1 command=$2
    if "$runner" "$command" >/dev/null 2>&1; then
        echo "  PASS $name"
        passed=$((passed + 1))
    else
        echo "  FAIL $name"
        failed=$((failed + 1))
        if [[ $name == triton-greeter ]]; then
            "$runner" 'journalctl -b -t triton-greeter -t mercury-oobe --no-pager' || true
        elif [[ $name == luks-tpm2-token ]]; then
            "$runner" "cryptsetup luksDump --dump-json-metadata '$(lsblk -nrpo PATH,FSTYPE | awk '$2=="crypto_LUKS"{print $1; exit}')' 2>&1 || true"
        fi
    fi
}

verify_guest() {
    local runner=$1 passed=0 failed=0
    check graphical.target 'systemctl is-active graphical.target'
    check greetd 'systemctl is-active greetd.service'
    check plymouth 'command -v plymouth plymouthd'
    check plymouth-theme 'test -r /usr/share/plymouth/themes/spinner/spinner.plymouth -a -r /usr/share/plymouth/themes/spinner/watermark.png'
    check core-apps 'command -v nautilus gnome-disks baobab gnome-text-editor'
    if [[ $runner == local_command && ${2:-} != --ephemeral ]]; then
        check boot-kargs 'grep -qw quiet /proc/cmdline && grep -qw splash /proc/cmdline && grep -qw loglevel=3 /proc/cmdline && grep -qw rd.udev.log_level=3 /proc/cmdline && grep -qw systemd.firstboot=no /proc/cmdline && grep -qw rd.luks.options=discard /proc/cmdline'
        check composefs-cmdline 'grep -qE "(^| )composefs(\.digest)?=" /proc/cmdline'
        check oobe-active 'test -f /run/mercury/oobe-active'
        check fs-verity-clean '! dmesg | grep -q "fs-verity.*FILE CORRUPTED"'
        if [[ -f /usr/lib/bootc/kargs.d/20-lockdown.toml ]]; then
            check lockdown-cmdline 'grep -qw lockdown=integrity /proc/cmdline'
            check lockdown-active 'grep -Fq "[integrity]" /sys/kernel/security/lockdown'
        fi
        if [[ -f /etc/mercury-expect-secure-boot ]]; then
            check secure-boot-active 'od -An -tx1 /sys/firmware/efi/efivars/SecureBoot-* | tr -d " \n" | grep -q "01$"'
        fi
        if [[ -f /etc/mercury-expect-luks ]]; then
            check luks-root-active 'test -b /dev/mapper/root'
        fi
        if [[ -f /etc/mercury-enroll-tpm2-test || -f /etc/mercury-expect-tpm2-unlock ]]; then
            local luks_dev
            luks_dev=$(lsblk -nrpo PATH,FSTYPE | awk '$2=="crypto_LUKS"{print $1; exit}')
            if [[ -f /etc/mercury-enroll-tpm2-test ]]; then
                check tpm2-device 'test -c /dev/tpmrm0'
                check tpm2-pcr-pubkey 'test -s /usr/lib/systemd/tpm2-pcr-public-key.pem'
                check tpm2-pcr-signature 'test -s /run/systemd/tpm2-pcr-signature.json'
                check tpm2-pcr11-enroll "test -b '$luks_dev' && PASSWORD=mercury-test-passphrase systemd-cryptenroll --tpm2-device=auto --tpm2-public-key=/usr/lib/systemd/tpm2-pcr-public-key.pem --tpm2-public-key-pcrs=11 --tpm2-pcrs=7 --tpm2-pcrlock= '$luks_dev' && rm -f /etc/mercury-enroll-tpm2-test && : >/etc/mercury-expect-tpm2-unlock && sync"
            else
                check tpm2-pcr-signature 'test -s /run/systemd/tpm2-pcr-signature.json'
                check luks-tpm2-token "test -b '$luks_dev' && cryptsetup luksDump --dump-json-metadata '$luks_dev' | jq -e '[.tokens[] | select(.type == \"systemd-tpm2\" and (.tpm2_pubkey // .[\"tpm2-pubkey\"]) != null and ((.[\"tpm2-pcrs\"] // []) | map(tostring) | index(\"7\")) != null and ((.tpm2_pubkey_pcrs // .[\"tpm2-pubkey-pcrs\"] // []) | map(tostring) | index(\"11\")) != null)] | length == 1'"
                check tpm2-userspace-unseal-blocked "test -b '$luks_dev' && ! cryptsetup open --test-passphrase --token-only '$luks_dev'"
            fi
        fi
    fi
    check bootc 'bootc status'
    check zram 'test -e /sys/block/zram0'
    check systemd-oomd 'systemctl is-active systemd-oomd.service'
    check systemd-homed 'systemctl is-active systemd-homed.service'
    check triton-greeter 'pgrep -u greeter -x triton'
    check triton-session 'systemctl --global is-enabled triton.service'
    check niri-defaults 'niri validate --config /etc/skel/.config/niri/config.kdl'
    check niri-greeter-config 'niri validate --config /etc/greetd/triton-niri.kdl'
    check niri-oobe-config 'niri validate --config /usr/share/mercury/greetd/triton-oobe-niri.kdl'
    check oobe-helpers 'test -x /usr/libexec/mercury/oobe-state -a -x /usr/libexec/mercury/mercury-oobe-finish -a -x /usr/bin/mercury-install'
    check pam-homed-greetd 'grep -Fq pam_systemd_home.so /etc/pam.d/greetd'
    check pam-oo7-greetd 'grep -Fq pam_oo7.so /etc/pam.d/greetd'
    check pam-homed-lock 'grep -Fq pam_systemd_home.so /etc/pam.d/triton-lock'
    check homed-config 'grep -Fq DefaultStorage=subvolume /usr/lib/systemd/homed.conf.d/10-mercury.conf'
    check triton-tools 'command -v pactl rfkill curl gsettings gapplication passwd ddcutil xdg-open pkill'
    check triton-theming 'test -r /usr/share/themes/adw-gtk3/gtk-3.0/gtk.css -a -r /usr/share/themes/adw-gtk3-dark/gtk-3.0/gtk.css'
    check script-tools 'command -v jq zstd'
    check mercury-install-json 'mercury-install list-disks --json | python3 -c "import json, sys; assert isinstance(json.load(sys.stdin)[\"disks\"], list)"'
    check homed-lifecycle 'NEWPASSWORD=mercury-smoke-pass homectl create --storage=directory --shell=/usr/bin/bash mercurytest &&
        id mercurytest && test -f /var/lib/systemd/home/mercurytest.identity && homectl remove mercurytest'

    echo "$passed passed, $failed failed"
    (( failed == 0 ))
}

local_command() { bash -o pipefail -c "$1"; }

if [[ ${BASH_SOURCE[0]} == "$0" ]]; then
    echo "=== MERCURY_INSTALL_VERIFY_START ==="
    for _ in {1..15}; do
        pgrep -u greeter -x triton >/dev/null && break
        sleep 1
    done
    if verify_guest local_command "${1:-}"; then
        sync
        echo MERCURY_INSTALL_VERIFY_PASS
    else
        sync
        echo MERCURY_INSTALL_VERIFY_FAIL
        exit 1
    fi
fi
