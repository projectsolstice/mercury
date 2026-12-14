#!/usr/bin/env bash
set -euo pipefail

verify_uki_digest() {
    local unpacked=$1
    local uki
    # $unpacked may live under a root-only (0700) scratch directory.
    # shellcheck disable=SC2016
    uki=$($SUDO_CMD bash -euo pipefail -c '
        shopt -s nullglob
        filtered=()
        for f in "$1"/boot/EFI/Linux/*.efi; do
            [[ -f $f && $f != *.addon.efi ]] && filtered+=("$f")
        done
        if [[ ${#filtered[@]} -ne 1 ]]; then
            echo "FAIL: expected exactly one UKI under $1/boot/EFI/Linux, found ${#filtered[@]}" >&2
            exit 1
        fi
        printf "%s\n" "${filtered[0]}"
    ' _ "$unpacked")
    local cmdline actual expected
    cmdline=$($SUDO_CMD python3 -I scripts/uki_pe.py "$uki" .cmdline --text)
    actual=$($SUDO_CMD podman run --rm --privileged --security-opt label=type:unconfined_t \
        -v "$unpacked:/target:ro" --rootfs "$unpacked:O" \
        bootc container compute-composefs-digest /target | tr -d '[:space:]')
    expected="composefs.digest=v1-sha512-12:${actual}"
    if [[ " $cmdline " != *" $expected "* ]]; then
        echo "FAIL: UKI composefs digest does not match unpacked OCI image" >&2
        echo "  expected: $expected" >&2
        echo "  cmdline:  $cmdline" >&2
        local pre_dump="$(dirname "$unpacked")/pre-chunkah.dump"
        if $SUDO_CMD test -s "$pre_dump"; then
            local post_dump="$(dirname "$unpacked")/post-unpack.dump"
            $SUDO_CMD podman run --rm --privileged --security-opt label=type:unconfined_t \
                -v "$(dirname "$unpacked"):/dump:rw" \
                -v "$unpacked:/target:ro" --rootfs "$unpacked:O" \
                bootc container compute-composefs-digest --write-dumpfile-to /dump/post-unpack.dump /target >/dev/null || true
            echo "--- diff pre-chunkah.dump vs post-unpack.dump (first 60 lines) ---" >&2
            $SUDO_CMD diff -u "$pre_dump" "$post_dump" | head -n 60 >&2 || true
        fi
        exit 1
    fi
    if [[ ${secure_boot_signing:-false} == true ]]; then
        if [[ " $cmdline " != *" lockdown=integrity "* ]]; then
            echo "FAIL: signed UKI is missing lockdown=integrity in .cmdline" >&2
            exit 1
        fi
        local pcrpkey expected_pcrpkey pcrsig pcr_pub_path="$PWD/files/boot-keys/pcr/tpm2-pcr-public-key.pem"
        [[ -s "$PWD/files/boot-keys/private/tpm2-pcr-public-key.pem" ]] && pcr_pub_path="$PWD/files/boot-keys/private/tpm2-pcr-public-key.pem"
        expected_pcrpkey=$(< "$pcr_pub_path")
        pcrpkey=$($SUDO_CMD python3 -I scripts/uki_pe.py "$uki" .pcrpkey --text)
        if [[ ${pcrpkey//$'\r'/} != "${expected_pcrpkey//$'\r'/}" ]]; then
            echo "FAIL: signed UKI .pcrpkey does not match $pcr_pub_path" >&2
            exit 1
        fi
        if ! $SUDO_CMD cmp -s "$pcr_pub_path" "$unpacked/usr/lib/systemd/tpm2-pcr-public-key.pem"; then
            echo "FAIL: /usr/lib/systemd/tpm2-pcr-public-key.pem in image does not match $pcr_pub_path" >&2
            exit 1
        fi
        pcrsig=$($SUDO_CMD python3 -I scripts/uki_pe.py "$uki" .pcrsig --text)
        if ! python3 -I -c '
import json, sys
data = json.loads(sys.argv[1])
sha256 = data.get("sha256")
if not isinstance(sha256, list) or not sha256:
    raise SystemExit("missing sha256 PCR signatures")
if not any(isinstance(e, dict) and 11 in e.get("pcrs", []) and e.get("sig") and e.get("pkfp") and e.get("pol") for e in sha256):
    raise SystemExit("no valid PCR 11 signature entry in sha256 bank")
' "$pcrsig"; then
            echo "FAIL: signed UKI .pcrsig is invalid" >&2
            exit 1
        fi
    else
        if [[ " $cmdline " == *" lockdown=integrity "* ]]; then
            echo "FAIL: unsigned UKI carries lockdown=integrity in .cmdline" >&2
            exit 1
        fi
        if $SUDO_CMD python3 -I scripts/uki_pe.py "$uki" .pcrsig --text >/dev/null 2>&1; then
            echo "FAIL: unsigned UKI carries a .pcrsig section" >&2
            exit 1
        fi
    fi
    echo "Verified UKI composefs digest (${actual:0:16}...)"
}

if [[ ${1:-} == --verify-uki ]]; then
    verify_uki_digest "${2:?supply unpacked rootfs path}"
    exit 0
fi

# CI checks out separately so it can delete the Secure Boot key right after UKI signing.
if [[ ${1:-} == --checked-out ]]; then
    scratch=$2
    [[ $scratch =~ ^\.build-out\.[a-zA-Z0-9]+$ && -d $scratch && ! -L $scratch ]] || exit 1
else
    scratch=$(mktemp -d .build-out.XXXXXXXX)
fi
mounted=
cleanup() {
    if [[ -n $mounted ]]; then
        $SUDO_CMD podman image umount "$NEW_ID" >/dev/null
    fi
    $SUDO_CMD rm -rf --one-file-system -- "$scratch"
}
trap cleanup EXIT
if [[ ${1:-} != --checked-out ]]; then
    just bst artifact checkout oci/mercury.bst --directory "/src/$scratch/bundle"
fi
# Keep restored setuid files inaccessible outside the packing process.
mkdir "$scratch/output" "$scratch/kernel" "$scratch/uki-out"
$SUDO_CMD chown root:root "$scratch"
$SUDO_CMD chmod 0700 "$scratch"
bundle="$PWD/$scratch/bundle"
# Must be a non-hardlinked checkout so chown, chmod, and os-release edits don't touch BST's cache.
date_tag=$(date -u +%Y%m%d)
echo "==> Restoring rootfs metadata..."
$SUDO_CMD python3 -I scripts/image_rootfs.py restore "$bundle" "$date_tag"
echo "==> Labeling rootfs components for Chunkah..."
# Chunkah preserves user.component / user.update-interval xattrs in the OCI
# layers, so they must be present before ukify computes the composefs digest.
$SUDO_CMD python3 -I scripts/image_rootfs.py label "$bundle"

build_uki() {
    local work=$1
    local rootfs="$work/bundle/rootfs"
    local kernel_dir="$work/kernel"
    local uki_out="$work/uki-out"
    local signing=${secure_boot_signing:-false}
    local key="$PWD/files/boot-keys/private/secure-boot.key"
    local cert="$PWD/files/boot-keys/modules/linux-module-cert.crt"
    [[ -s "$PWD/files/boot-keys/private/secure-boot.crt" ]] && cert="$PWD/files/boot-keys/private/secure-boot.crt"
    local pcr_key="$PWD/files/boot-keys/private/tpm2-pcr-private-key.pem"
    local pcr_pub="$PWD/files/boot-keys/pcr/tpm2-pcr-public-key.pem"
    [[ -s "$PWD/files/boot-keys/private/tpm2-pcr-public-key.pem" ]] && pcr_pub="$PWD/files/boot-keys/private/tpm2-pcr-public-key.pem"
    local secret_mounts=()
    if [[ $signing == true ]]; then
        if [[ ! -s $key || ! -s $cert || ! -s $pcr_key || ! -s $pcr_pub ]]; then
            echo "FATAL: secure_boot_signing=true requires $key, $cert, $pcr_key, and $pcr_pub" >&2
            exit 1
        fi
        secret_mounts=(
            -v "${key}:/run/secrets/secure-boot.key:ro"
            -v "${cert}:/run/secrets/secure-boot.crt:ro"
            -v "${pcr_key}:/run/secrets/tpm2-pcr-private-key.pem:ro"
            -v "${pcr_pub}:/run/secrets/tpm2-pcr-public-key.pem:ro"
        )
    fi
    echo "==> Building UKI (signed=${signing})..."
    # Single /work bind mount so bootc split-kernel-and-rootfs can rename() across dirs.
    $SUDO_CMD podman run --rm --privileged --security-opt label=type:unconfined_t \
        -v "${work}:/work:rw" \
        "${secret_mounts[@]}" \
        -e "SIGN_UKI=${signing}" \
        -e "IMAGE_EPOCH=${SOURCE_DATE_EPOCH:-1320937200}" \
        --rootfs "${rootfs}:O" \
        bash -euo pipefail -c '
            bootc container split-kernel-and-rootfs --rootfs /work/bundle/rootfs --output /work/kernel
            kvers=(/work/kernel/*)
            [[ ${#kvers[@]} -eq 1 && -d ${kvers[0]} ]] || { echo "FATAL: expected one kernel dir in /work/kernel" >&2; exit 1; }
            kver=$(basename "${kvers[0]}")
            touch -d "@${IMAGE_EPOCH}" "/work/bundle/rootfs/usr/lib/modules/${kver}"
            bootc container compute-composefs-digest --write-dumpfile-to /work/pre-chunkah.dump /work/bundle/rootfs >/dev/null
            ukify_args=(--output "/work/uki-out/${kver}.efi")
            if [[ $SIGN_UKI == true ]]; then
                if [[ "$(openssl pkey -in /run/secrets/tpm2-pcr-private-key.pem -pubout)" != "$(openssl pkey -pubin -in /run/secrets/tpm2-pcr-public-key.pem -pubout)" ]]; then
                    echo "FATAL: PCR signing key does not match public key" >&2
                    exit 1
                fi
                epoch=$(date -u -d "$(openssl x509 -in /run/secrets/secure-boot.crt -noout -startdate | cut -d= -f2)" +%s)
                export SOURCE_DATE_EPOCH="$epoch"
                ukify_args+=(
                    --signtool systemd-sbsign
                    --no-sign-kernel
                    --secureboot-private-key /run/secrets/secure-boot.key
                    --secureboot-certificate /run/secrets/secure-boot.crt
                    --pcr-private-key /run/secrets/tpm2-pcr-private-key.pem
                    --pcr-public-key /run/secrets/tpm2-pcr-public-key.pem
                    --pcrpkey /run/secrets/tpm2-pcr-public-key.pem
                    --phases enter-initrd
                )
            fi
            bootc container ukify \
                --rootfs /work/bundle/rootfs \
                --kernel-dir "/work/kernel/${kver}" \
                -- "${ukify_args[@]}"
            [[ -s "/work/uki-out/${kver}.efi" ]] || { echo "FATAL: ukify did not produce a UKI" >&2; exit 1; }
            mkdir -p /work/bundle/rootfs/boot/EFI/Linux
            mv "/work/uki-out/${kver}.efi" "/work/bundle/rootfs/boot/EFI/Linux/${kver}.efi"
            rm -rf /work/kernel /work/uki-out
        '
}

build_uki "$PWD/$scratch"
$SUDO_CMD python3 -I scripts/image_rootfs.py label --uki-only "$bundle"

labels=(
    --label com.github.containers.toolbox=true
    --label org.opencontainers.image.title=Mercury
    --label "org.opencontainers.image.description=A personal bootc desktop image"
    --label org.opencontainers.image.vendor=projectsolstice
    --label org.opencontainers.image.licenses=Apache-2.0
    --label org.opencontainers.image.url=https://github.com/projectsolstice/mercury
    --label org.opencontainers.image.source=https://github.com/projectsolstice/mercury
    --label containers.bootc=1
    --label "org.opencontainers.image.version=${OCI_IMAGE_VERSION:-$date_tag}"
)
[[ -n $OCI_IMAGE_CREATED ]] && labels+=(--label "org.opencontainers.image.created=$OCI_IMAGE_CREATED")
[[ -n $OCI_IMAGE_REVISION ]] && labels+=(--label "org.opencontainers.image.revision=$OCI_IMAGE_REVISION")

pack_image() {
    local rootfs=$1 output=$2
    shift 2
    if ! $SUDO_CMD podman image exists "${chunkah_image:?}"; then
        $SUDO_CMD podman pull --retry 2 --retry-delay 10s "$chunkah_image"
    fi
    $SUDO_CMD podman run --rm --pull never --security-opt label=type:unconfined_t \
        -v "${rootfs}:/chunkah:ro" -v "${output}:/chunkah-output:rw" \
        -e "CHUNKAH_ROOTFS=/chunkah" \
        "$chunkah_image" build --max-layers "${CHUNKAH_MAX_LAYERS:-120}" --prune /sysroot/ \
        "$@" --label ostree.commit- --label ostree.final-diffid- \
        --output oci:/chunkah-output/image
}

if [[ ${1:-} == --checked-out ]]; then
    # The runner retains the OCI layout through testing and publication.
    pack_image "$bundle/rootfs" "$PWD/$scratch/output" --tag latest "${labels[@]}"
    trap - EXIT
    exit 0
fi
pack_image "$bundle/rootfs" "$PWD/$scratch/output" "${labels[@]}"
echo "==> Importing OCI image..."
NEW_ID=$($SUDO_CMD podman pull --quiet "oci:$PWD/$scratch/output/image")
NEW_ID=${NEW_ID#sha256:}
mounted=$($SUDO_CMD podman image mount "$NEW_ID")
$SUDO_CMD python3 -I scripts/image_rootfs.py verify "$mounted" "$bundle/metadata.jsonl"
verify_uki_digest "$mounted"
$SUDO_CMD podman image umount "$NEW_ID" >/dev/null
mounted=
$SUDO_CMD podman tag "$NEW_ID" "$image"
