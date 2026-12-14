#!/usr/bin/env bash
set -euo pipefail

# CI checks out separately so it can delete the Secure Boot key before packing.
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
mkdir "$scratch/output"
$SUDO_CMD chown root:root "$scratch"
$SUDO_CMD chmod 0700 "$scratch"
bundle="$PWD/$scratch/bundle"
# Must be a non-hardlinked checkout so chown, chmod, and os-release edits don't touch BST's cache.
date_tag=$(date -u +%Y%m%d)
echo "==> Restoring rootfs metadata..."
$SUDO_CMD python3 -I scripts/image_rootfs.py restore "$bundle" "$date_tag"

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
$SUDO_CMD podman image umount "$NEW_ID" >/dev/null
mounted=
$SUDO_CMD podman tag "$NEW_ID" "$image"
