#!/usr/bin/env bash
set -euo pipefail

ELEMENT="oci/mercury.bst"

echo "==> Exporting OCI image ($ELEMENT → $image)..."
rm -rf .build-out .build-ownership-source
just bst artifact checkout "$ELEMENT" --directory /src/.build-out
SIDECAR=.build-out/.mercury/ownership-final.json
if [ ! -f "$SIDECAR" ] || [ -L "$SIDECAR" ]; then
    echo "ERROR: $ELEMENT did not produce a regular ownership sidecar" >&2
    exit 1
fi
mkdir -p .build-ownership-source
cp --no-dereference "$SIDECAR" .build-ownership-source/ownership-final.json

# Load the two-layer OCI image (base + boot layer) and squash it; chunkify
# splits the squashed root into content-addressed layers afterwards.
echo "==> Loading and squashing OCI image..."
IMAGE_ID=$($SUDO_CMD podman pull -q oci:.build-out)
IMAGE_ID=${IMAGE_ID#sha256:}
if [[ ! "$IMAGE_ID" =~ ^[0-9a-f]{64}$ ]]; then
    echo "ERROR: Podman returned an invalid loaded image ID: $IMAGE_ID" >&2
    exit 1
fi
rm -rf .build-out

# One build date for both the version label and os-release, so
# `bootc status` and /usr/lib/os-release always agree.
DATE_TAG="$(date -u +%Y%m%d)"

labels=(--label "org.opencontainers.image.version=${OCI_IMAGE_VERSION:-$DATE_TAG}")
if [[ -n $OCI_IMAGE_CREATED ]]; then
    labels+=(--label "org.opencontainers.image.created=$OCI_IMAGE_CREATED")
fi
if [[ -n $OCI_IMAGE_REVISION ]]; then
    labels+=(--label "org.opencontainers.image.revision=$OCI_IMAGE_REVISION")
fi

# Squash, inject the build-date VERSION_ID, and apply dynamic labels.
# BST has no string option type, so os-release.bst sets VERSION_ID to "0"
# and export replaces it, after the BST cache key is fixed.
# Preserve the deterministic source mtimes. sed -i changes the parent
# directory mtime, which otherwise invalidates every Chunkah layer that
# carries /usr/lib metadata even when its component files are unchanged.
$SUDO_CMD podman build --pull=never --security-opt label=type:unconfined_t \
    --squash-all "${labels[@]}" --iidfile .build-ownership-source/final-image-id \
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

# Validate the actual squashed root once and bind its generated TSV to the
# immutable final image ID. Chunkify refuses any tag-only/stale manifest.
FINAL_IMAGE_ID=$(cat .build-ownership-source/final-image-id)
FINAL_IMAGE_ID=${FINAL_IMAGE_ID#sha256:}
if [[ ! "$FINAL_IMAGE_ID" =~ ^[0-9a-f]{64}$ ]]; then
    echo "ERROR: Podman returned an invalid final image ID: $FINAL_IMAGE_ID" >&2
    exit 1
fi
OWNERSHIP_DIR=".build-ownership/${FINAL_IMAGE_ID}"
rm -rf "$OWNERSHIP_DIR"
mkdir -p "$OWNERSHIP_DIR"
cp .build-ownership-source/ownership-final.json "$OWNERSHIP_DIR/ownership-source.json"
MOUNT=$($SUDO_CMD podman image mount "$FINAL_IMAGE_ID")
cleanup_ownership() { $SUDO_CMD podman image umount "$FINAL_IMAGE_ID" >/dev/null 2>&1 || true; }
trap cleanup_ownership EXIT
OWNERSHIP_ARCH=$($SUDO_CMD podman image inspect --format '{{.Architecture}}' "$FINAL_IMAGE_ID")
# The mounted root belongs to the same privileged store as Podman. Hashing
# root-only files must use that privilege too, not the invoking user's UID.
$SUDO_CMD python3 scripts/ownership_metadata.py rebind-exported \
    --root "$MOUNT" --sidecar "$OWNERSHIP_DIR/ownership-source.json" \
    --image-id "$FINAL_IMAGE_ID" --arch "$OWNERSHIP_ARCH" \
    --output "$OWNERSHIP_DIR/ownership-final.json" \
    --manifest "$OWNERSHIP_DIR/fakecap-manifest.tsv"
if [ -n "$SUDO_CMD" ]; then
    $SUDO_CMD chown --reference="$OWNERSHIP_DIR" \
        "$OWNERSHIP_DIR/ownership-final.json" "$OWNERSHIP_DIR/fakecap-manifest.tsv"
fi
printf '%s\n' "$FINAL_IMAGE_ID" > "$OWNERSHIP_DIR/image-id"
cleanup_ownership
trap - EXIT
rm -rf .build-ownership-source

echo "==> Export complete. Image loaded as $image"
$SUDO_CMD podman images | grep -E "${image_name}|REPOSITORY" || true
