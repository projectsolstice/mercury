#!/usr/bin/env bash
set -euo pipefail

echo "==> Chunkifying ${image_ref}..."
IMAGE_ID=$($SUDO_CMD podman image inspect --format '{{.Id}}' "${image_ref}")
IMAGE_ID=${IMAGE_ID#sha256:}
CONFIG=$($SUDO_CMD podman inspect "$IMAGE_ID")
MANIFEST=".build-ownership/${IMAGE_ID}.tsv"
[[ -f "$MANIFEST" && ! -L "$MANIFEST" ]] || { echo "ERROR: missing $MANIFEST for $IMAGE_ID" >&2; exit 1; }

parent=/var/tmp
if [[ -d /var/lib/containers ]] && (( $(df --output=avail /var/lib/containers | tail -1) > $(df --output=avail /var/tmp | tail -1) )); then
    parent=/var/lib/containers
fi
scratch=$($SUDO_CMD mktemp -d -p "$parent")
MERGED="$scratch/merged"
OUTPUT_DIR="$scratch/output"
LOWER=""
cleanup() {
    local status=$?
    set +e
    if $SUDO_CMD mountpoint -q "$MERGED" && ! $SUDO_CMD umount "$MERGED"; then
        echo "ERROR: preserving busy mount at $scratch" >&2
        exit "${status:-1}"
    fi
    $SUDO_CMD rm -rf --one-file-system -- "$scratch" || status=${status:-1}
    [[ -n $LOWER ]] && { $SUDO_CMD podman image umount "$IMAGE_ID" >/dev/null || status=${status:-1}; }
    exit "$status"
}
trap cleanup EXIT

LOWER=$($SUDO_CMD podman image mount "$IMAGE_ID")
$SUDO_CMD mkdir -m 755 "$scratch/upper" "$scratch/work" "$MERGED" "$OUTPUT_DIR"
# Only opt in for a freshly built CI image and private scratch directories.
# Metadata writes can then leave the file contents in the lower layer.
opts="lowerdir=$LOWER,upperdir=$scratch/upper,workdir=$scratch/work"
if [[ ${BUILD_CHUNKIFY_METACOPY:-0} == 1 ]] &&
    $SUDO_CMD mount -t overlay overlay -o "$opts,metacopy=on" "$MERGED"; then
    echo "==> Using metadata-only copy-up"
else
    echo "==> Using standard overlay copy-up"
    $SUDO_CMD mount -t overlay overlay -o "$opts" "$MERGED"
fi

echo "==> Applying Chunkah component xattrs..."
$SUDO_CMD python3 - "$MANIFEST" "$MERGED" <<'PY'
import errno, os, sys
manifest, root = sys.argv[1], sys.argv[2]
ok_err = {errno.ENOENT, errno.EPERM, errno.ENOTSUP, getattr(errno, "EOPNOTSUPP", errno.ENOTSUP)}
n_set = n_skip = 0
with open(manifest, encoding="utf-8") as fh:
    for line in fh:
        if not line or line.startswith("#"):
            continue
        rel, comp, interval = line.rstrip("\n").split("\t", 2)
        target = root + rel
        try:
            os.setxattr(target, "user.component", comp.encode(), follow_symlinks=False)
            os.setxattr(target, "user.update-interval", interval.encode(), follow_symlinks=False)
            n_set += 1
        except OSError as e:
            if e.errno in ok_err:
                n_skip += 1
            else:
                raise
print(f"xattrs: {n_set} set, {n_skip} skipped", file=sys.stderr)
PY

# Pin /sys mtime (created by podman build) to /usr's deterministic BST mtime.
[[ -d "$MERGED/sys" ]] && $SUDO_CMD touch -r "$MERGED/usr" "$MERGED/sys"

CHUNKAH_REF="quay.io/coreos/chunkah:v0.6.0@sha256:ff8b8b466a942ec6000445d4001fc661e2fc5a952ad9ee29b4de9ab09d1d1708"
$SUDO_CMD podman pull --retry 2 --retry-delay 10s "$CHUNKAH_REF"
$SUDO_CMD podman run --rm --pull never --security-opt label=type:unconfined_t \
    -v "${MERGED}:/chunkah:ro" -v "${OUTPUT_DIR}:/chunkah-output:rw" \
    -e "CHUNKAH_ROOTFS=/chunkah" -e "CHUNKAH_CONFIG_STR=$CONFIG" \
    "$CHUNKAH_REF" build --max-layers 120 --prune /sysroot/ \
    --label ostree.commit- --label ostree.final-diffid- \
    --output oci:/chunkah-output/image

echo "==> Importing rechunked OCI image..."
NEW_ID=$($SUDO_CMD podman pull --quiet "oci:${OUTPUT_DIR}/image")
NEW_ID=${NEW_ID#sha256:}
echo "==> Retagging chunked image to ${image_ref}..."
$SUDO_CMD podman tag "$NEW_ID" "${image_ref}"

if [[ "${BUILD_CHUNKIFY_COPY_TO_USER:-0}" == "1" && -n "$SUDO_CMD" ]]; then
    $SUDO_CMD podman save "$NEW_ID" | podman load
    podman tag "$NEW_ID" "${image_ref}"
fi
