#!/usr/bin/env bash
# Shared by direct export and explicit rechunking of an existing image.
pack_image() {
    local rootfs=$1 output=$2
    shift 2
    CHUNKAH_REF="quay.io/coreos/chunkah:v0.6.0@sha256:ff8b8b466a942ec6000445d4001fc661e2fc5a952ad9ee29b4de9ab09d1d1708"
    $SUDO_CMD podman pull --retry 2 --retry-delay 10s "$CHUNKAH_REF"
    $SUDO_CMD podman run --rm --pull never --security-opt label=type:unconfined_t \
        -v "${rootfs}:/chunkah:ro" -v "${output}:/chunkah-output:rw" \
        -e "CHUNKAH_ROOTFS=/chunkah" \
        "$CHUNKAH_REF" build --max-layers 120 --prune /sysroot/ \
        "$@" --label ostree.commit- --label ostree.final-diffid- \
        --output oci:/chunkah-output/image
}

import_image() {
    local output=$1
    echo "==> Importing rechunked OCI image..."
    NEW_ID=$($SUDO_CMD podman pull --quiet "oci:${output}/image")
    NEW_ID=${NEW_ID#sha256:}
}
