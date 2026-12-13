#!/usr/bin/env bash
set -euo pipefail

echo "==> Chunkifying ${image_ref}..."

# Resolve the mutable tag only once; config, metadata and mount use that ID.
IMAGE_ID=$($SUDO_CMD podman image inspect --format '{{.Id}}' "${image_ref}")
IMAGE_ID=${IMAGE_ID#sha256:}
if [[ ! "$IMAGE_ID" =~ ^[0-9a-f]{64}$ ]]; then
    echo "ERROR: invalid image ID: $IMAGE_ID" >&2
    exit 1
fi
CONFIG=$($SUDO_CMD podman inspect "$IMAGE_ID")
EXPORT_MANIFEST=".build-ownership/${IMAGE_ID}/fakecap-manifest.tsv"
if [ ! -f "$EXPORT_MANIFEST" ] || [ -L "$EXPORT_MANIFEST" ] || [ "$(cat ".build-ownership/${IMAGE_ID}/image-id" 2>/dev/null || true)" != "$IMAGE_ID" ]; then
    echo "ERROR: no validated ownership manifest bound to immutable image ID $IMAGE_ID" >&2
    exit 1
fi

# Rebuild the helper when its source changes. Publish it atomically.
FAKECAP_RESTORE="$PWD/files/fakecap/fakecap-restore"
if [[ ! -x $FAKECAP_RESTORE || $FAKECAP_RESTORE.c -nt $FAKECAP_RESTORE ]]; then
    helper=$(mktemp "$FAKECAP_RESTORE.XXXXXX")
    trap 'rm -f "$helper"' EXIT
    gcc -O2 -o "$helper" "$FAKECAP_RESTORE.c"
    mv -f "$helper" "$FAKECAP_RESTORE"
    trap - EXIT
fi

# Keep the overlay and uncompressed OCI output together on disk, off tmpfs.
parent=/var/tmp
if [[ -d /var/lib/containers ]] && (( $(df --output=avail /var/lib/containers | tail -1) > $(df --output=avail /var/tmp | tail -1) )); then
    parent=/var/lib/containers
fi
scratch=$($SUDO_CMD mktemp -d -p "$parent")
MERGED="$scratch/merged"
OUTPUT_DIR="$scratch/output"
MANIFEST="$scratch/manifest.tsv"
LOWER=""
cleanup() {
    local status=$?
    set +e
    if $SUDO_CMD mountpoint -q "$MERGED" && ! $SUDO_CMD umount "$MERGED"; then
        echo "ERROR: preserving overlay and lower mount at $scratch" >&2
        $SUDO_CMD rm -rf -- "$OUTPUT_DIR" "$MANIFEST"
        (( status )) || status=1
        exit "$status"
    fi
    $SUDO_CMD rm -rf --one-file-system -- "$scratch" || { (( status )) || status=1; }
    if [[ -n $LOWER ]]; then
        $SUDO_CMD podman image umount "$IMAGE_ID" >/dev/null || { (( status )) || status=1; }
    fi
    exit "$status"
}
trap cleanup EXIT

# Validate and freeze the TSV before mounting the image.
$SUDO_CMD python3 scripts/ownership_metadata.py prepare-chunkify \
    --sidecar ".build-ownership/${IMAGE_ID}/ownership-final.json" \
    --image-id "$IMAGE_ID" --manifest "$EXPORT_MANIFEST" --output "$MANIFEST"

# Chunkah's raw xattr syscalls require a physical writable overlay.
LOWER=$($SUDO_CMD podman image mount "$IMAGE_ID")

$SUDO_CMD mkdir -m 755 "$scratch/upper" "$scratch/work" "$MERGED" "$OUTPUT_DIR"
$SUDO_CMD mount -t overlay overlay \
    -o "lowerdir=$LOWER,upperdir=$scratch/upper,workdir=$scratch/work" "$MERGED"

echo "==> Applying user.component xattrs via fakecap-restore..."
$SUDO_CMD "$FAKECAP_RESTORE" "$MANIFEST" "$MERGED"

# Podman's squash RUN creates /sys with the build time as its mtime, which
# would change the unclaimed layer on every export. Pin it to /usr's
# deterministic BuildStream mtime; the write lands in the overlay upper.
if [ -d "$MERGED/sys" ]; then
    $SUDO_CMD touch -r "$MERGED/usr" "$MERGED/sys"
fi

CHUNKAH_REF="quay.io/coreos/chunkah:v0.6.0@sha256:ff8b8b466a942ec6000445d4001fc661e2fc5a952ad9ee29b4de9ab09d1d1708"
$SUDO_CMD podman pull --retry 2 --retry-delay 10s "$CHUNKAH_REF"
# Write the existing layer blobs directly, rather than wrapping them in
# an archive and streaming it through podman load (coreos/chunkah#137).
$SUDO_CMD podman run --rm \
    --pull never \
    --security-opt label=type:unconfined_t \
    -v "${MERGED}:/chunkah:ro" \
    -v "${OUTPUT_DIR}:/chunkah-output:rw" \
    -e "CHUNKAH_ROOTFS=/chunkah" \
    -e "CHUNKAH_CONFIG_STR=$CONFIG" \
    "$CHUNKAH_REF" build --max-layers 120 --prune /sysroot/ \
    --label ostree.commit- --label ostree.final-diffid- \
    --output oci:/chunkah-output/image

NEW_ID=$($SUDO_CMD podman pull --quiet "oci:${OUTPUT_DIR}/image")
NEW_ID=${NEW_ID#sha256:}
if [[ ! "$NEW_ID" =~ ^[0-9a-f]{64}$ ]]; then
    echo "ERROR: invalid imported Chunkah image ID: $NEW_ID" >&2
    exit 1
fi
echo "==> Retagging chunked image to ${image_ref}..."
$SUDO_CMD podman tag "$NEW_ID" "${image_ref}"

# Lint, audits and publication already use the rootful store. Local users
# can explicitly request a second copy for rootless tools that need it.
if [ "${BUILD_CHUNKIFY_COPY_TO_USER:-0}" = "1" ] && [ -n "$SUDO_CMD" ]; then
    $SUDO_CMD podman save "$NEW_ID" | podman load
    podman tag "$NEW_ID" "${image_ref}"
fi
