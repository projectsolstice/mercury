#!/usr/bin/env bash
# Code and writable NVRAM must come from the same firmware build.
prepare_firmware() {
    local vars=$1 code template
    for code in \
        /usr/share/edk2/ovmf/OVMF_CODE.fd \
        /usr/share/OVMF/OVMF_CODE_4M.fd \
        /usr/share/OVMF/OVMF_CODE.fd \
        /usr/share/edk2/x64/OVMF_CODE.4m.fd \
        /usr/share/qemu/OVMF_CODE.fd \
        "$HOME/.nix-profile/share/qemu/edk2-x86_64-code.fd"; do
        template=${code/OVMF_CODE/OVMF_VARS}
        template=${template/edk2-x86_64-code/edk2-i386-vars}
        [[ -f $code && -f $template ]] || continue
        if [[ -e $vars ]]; then
            [[ $(stat -Lc %s "$vars") == "$(stat -Lc %s "$template")" ]] || continue
        else
            cp "$template" "$vars" || return 1
        fi
        echo "$code"
        return 0
    done
    echo "ERROR: no matching OVMF firmware and variable store for $vars" >&2
    return 1
}
