#!/usr/bin/env bash
set -euo pipefail

# CI checks out separately so it can delete the Secure Boot key before
# running any packaging tools. Local exports perform both steps here.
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
# A normal checkout is required. Hardlinked files would let chown, chmod
# and the version stamp modify BuildStream's cache.
date_tag=$(date -u +%Y%m%d)
echo "==> Preparing the checked-out filesystem for Chunkah..."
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

source scripts/pack-image.sh
if [[ ${1:-} == --checked-out ]]; then
    # The runner retains the OCI layout through testing and publication.
    pack_image "$bundle/rootfs" "$PWD/$scratch/output" --tag latest "${labels[@]}"
    trap - EXIT
    exit 0
fi
pack_image "$bundle/rootfs" "$PWD/$scratch/output" "${labels[@]}"
import_image "$PWD/$scratch/output"
mounted=$($SUDO_CMD podman image mount "$NEW_ID")
$SUDO_CMD python3 -I scripts/image_rootfs.py verify "$mounted" "$bundle/metadata.jsonl"
$SUDO_CMD podman image umount "$NEW_ID" >/dev/null
mounted=
$SUDO_CMD podman tag "$NEW_ID" "$image"
mkdir -p .build-ownership
$SUDO_CMD cat "$bundle/ownership.tsv" >".build-ownership/$NEW_ID.tsv"
