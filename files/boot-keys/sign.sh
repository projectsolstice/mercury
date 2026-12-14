#!/usr/bin/env bash
# Sign kernel modules and EFI binaries with the Mercury Secure Boot key.
# Runs inside the signing elements, which stage files/boot-keys as their
# source, so the key and certificate paths are relative to the build root.
#
# Usage: sign.sh modules <modules-root>
#        sign.sh efi <input.efi> <output.efi>
set -euo pipefail

key=private/secure-boot.key
cert=modules/linux-module-cert.crt
[ -s private/secure-boot.crt ] && cert=private/secure-boot.crt

if [ ! -s "$key" ]; then
    echo "FATAL: no signing key at $key; CI writes it from MERCURY_SECURE_BOOT_KEY" >&2
    exit 1
fi
if [ ! -s "$cert" ]; then
    echo "FATAL: no certificate at $cert; generate one with just secure-boot-keygen" >&2
    exit 1
fi

# A key that does not match the certificate compiled into the kernel and
# enrolled as the MOK yields binaries that fail verification; fail the
# build instead.
if [ "$(openssl pkey -in "$key" -pubout)" != "$(openssl x509 -in "$cert" -pubkey -noout)" ]; then
    echo "FATAL: signing key does not match $cert" >&2
    exit 1
fi

sign_modules() {
    local root="$1" list count
    openssl x509 -in "$cert" -outform DER -out signing-cert.der
    list="$(mktemp)"
    trap 'rm -f "$list"' RETURN
    find "$root" -type f \( -name '*.ko' -o -name '*.ko.zst' \) -print0 > "$list"
    count="$(tr -cd '\0' < "$list" | wc -c)"
    if [ "$count" -eq 0 ]; then
        echo "FATAL: no kernel modules found under $root" >&2
        exit 1
    fi
    # Compressed modules are decompressed, signed, and recompressed the way
    # kbuild's modules_install compresses them.
    KEY="$key" xargs -0 -r -n 64 -P "$(nproc)" bash -euo pipefail -c '
        zst=()
        ko=()
        for mod do
            if [ "${mod%.zst}" != "$mod" ]; then
                zst+=("$mod")
                ko+=("${mod%.zst}")
            else
                ko+=("$mod")
            fi
        done
        if (( ${#zst[@]} > 0 )); then
            zstd -d -q -T1 --rm "${zst[@]}"
        fi
        for f in "${ko[@]}"; do
            sign-file sha512 "$KEY" signing-cert.der "$f"
        done
        if (( ${#zst[@]} > 0 )); then
            zstd -q -T1 --rm "${zst[@]%.zst}"
        fi
    ' _ < "$list"
    echo "Signed $count kernel modules"
}

# Authenticode signatures carry a signing time. sbsign always stamps the
# current time, so every CI run would produce a different vmlinuz and users
# would download the kernel modules layer on every update. systemd-sbsign
# takes the time from SOURCE_DATE_EPOCH instead. Pin it to the
# certificate's notBefore rather than BuildStream's 2011 epoch: the
# kernel's PKCS#7 verifier rejects signing times outside the certificate's
# validity window.
sign_efi() {
    local input="$1" output="$2" epoch
    epoch="$(date -u -d "$(openssl x509 -in "$cert" -noout -startdate | cut -d= -f2)" +%s)"
    SOURCE_DATE_EPOCH="$epoch" /usr/lib/systemd/systemd-sbsign sign \
        --private-key="$key" --certificate="$cert" --output="$output" "$input"
    sbverify --cert "$cert" "$output"
}

case "${1:-}" in
    modules) sign_modules "$2" ;;
    efi) sign_efi "$2" "$3" ;;
    *)
        echo "usage: sign.sh modules <root> | sign.sh efi <in> <out>" >&2
        exit 2
        ;;
esac
