#!/usr/bin/env bash
set -euo pipefail

ELEMENT="oci/mercury.bst"
echo "==> Exporting OCI image ($ELEMENT → $image)..."
# CI consumes the layout read-only. Keep the temporary checkout on the
# same container mount as the CAS so BuildStream can hardlink large blobs.
squash=(--squash-all)
checkout=.build-out
if [[ ${BUILD_EXPORT_FOR_CHUNKAH:-0} == 1 ]]; then
    squash=()
    cache="$HOME/.cache/buildstream"
    scratch=$(mktemp -d "$cache/mercury-export.XXXXXXXX")
    trap 'rm -rf -- "$scratch"' EXIT
    checkout="$scratch/image"
    just bst artifact checkout "$ELEMENT" --hardlinks \
        --directory "/root/.cache/buildstream/${scratch##*/}/image"
else
    rm -rf "$checkout"
    just bst artifact checkout "$ELEMENT" --directory "/src/$checkout"
fi

MANIFEST="$checkout/.mercury/ownership.tsv"
[[ -f "$MANIFEST" && ! -L "$MANIFEST" ]] || { echo "ERROR: missing $MANIFEST" >&2; exit 1; }
mkdir -p .build-ownership
cp --no-dereference "$MANIFEST" .build-ownership/pending.tsv

echo "==> Loading OCI image..."
IMAGE_ID=$($SUDO_CMD podman pull -q "oci:$checkout")
IMAGE_ID=${IMAGE_ID#sha256:}
rm -rf "$checkout"

DATE_TAG="$(date -u +%Y%m%d)"
labels=(--label "org.opencontainers.image.version=${OCI_IMAGE_VERSION:-$DATE_TAG}")
[[ -n $OCI_IMAGE_CREATED ]] && labels+=(--label "org.opencontainers.image.created=$OCI_IMAGE_CREATED")
[[ -n $OCI_IMAGE_REVISION ]] && labels+=(--label "org.opencontainers.image.revision=$OCI_IMAGE_REVISION")

# Stamp VERSION_ID/IMAGE_VERSION and preserve /usr/lib mtimes for Chunkah layer reuse.
$SUDO_CMD podman build --pull=never --security-opt label=type:unconfined_t \
    "${squash[@]}" "${labels[@]}" --iidfile .build-ownership/final-image-id \
    -t "$image" -f - . <<EOF
FROM $IMAGE_ID
RUN OS_RELEASE_MTIME="\$(stat -c %y /usr/lib/os-release)" \\
    && USR_LIB_MTIME="\$(stat -c %y /usr/lib)" \\
    && sed -i -e 's/^VERSION_ID=.*/VERSION_ID="$DATE_TAG"/' \\
              -e 's/^IMAGE_VERSION=.*/IMAGE_VERSION="$DATE_TAG"/' /usr/lib/os-release \\
    && touch -d "\$OS_RELEASE_MTIME" /usr/lib/os-release \\
    && touch -d "\$USR_LIB_MTIME" /usr/lib
EOF
$SUDO_CMD podman rmi "$IMAGE_ID" || true

FINAL_ID=$(cat .build-ownership/final-image-id)
FINAL_ID=${FINAL_ID#sha256:}
mv -f .build-ownership/pending.tsv ".build-ownership/${FINAL_ID}.tsv"
rm -f .build-ownership/final-image-id

echo "==> Export complete. Image loaded as $image"
$SUDO_CMD podman images | grep -E "${image_name}|REPOSITORY" || true
