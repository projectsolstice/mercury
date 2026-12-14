#!/usr/bin/env bash
# Shared OVMF firmware & Secure Boot NVRAM setup for VM tests.
MOK_GUID=605dab50-e046-4300-abb6-3dd810dd8b23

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

secboot_ovmf_code() {
    echo "${OVMF_CODE:-/usr/share/OVMF/OVMF_CODE_4M.secboot.fd}"
}

secboot_ovmf_vars() {
    echo "${OVMF_VARS:-/usr/share/OVMF/OVMF_VARS_4M.fd}"
}

prepare_secboot_vars() {
    local output=$1
    shift
    local template
    template=$(secboot_ovmf_vars)
    virt-fw-vars -i "$template" -o "$output" --enroll-microsoft --sb "$@"
    test -s "$output"
}
