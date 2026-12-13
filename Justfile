# List available commands
[group('info')]
[doc('List available recipes')]
default:
    @just --list

export image_name := env("BUILD_IMAGE_NAME", "mercury")
export image_tag := env("BUILD_IMAGE_TAG", "latest")
export image := image_name + ":" + image_tag

# Secure Boot signing, with the key in files/boot-keys/private/.
export secure_boot_signing := env("BUILD_SECURE_BOOT_SIGNING", "false")
export base_dir := env("BUILD_BASE_DIR", ".")
export filesystem := env("BUILD_FILESYSTEM", "btrfs")

# BuildStream container image used by local runs and CI, pinned by digest.
# Renovate proposes bumps (.github/renovate.json5); a new BuildStream can
# change cache keys, so a bump runs the full build before it lands.
export bst2_image := env("BST2_IMAGE", "registry.gitlab.com/freedesktop-sdk/infrastructure/freedesktop-sdk-docker-images/bst2:latest@sha256:1fd500d753dc87d74bfd53c10d6bd45be1ecfe078952db6c576f5534a44185db")

# Rootful podman storage needs sudo for any user other than root.
export SUDO_CMD := if `id -u` == "0" { "" } else { "sudo" }

# VM settings
export vm_ram := env("VM_RAM", "8192")
export vm_cpus := env("VM_CPUS", "4")

# OCI metadata (dynamic labels)
export OCI_IMAGE_CREATED := env("OCI_IMAGE_CREATED", "")
export OCI_IMAGE_REVISION := env("OCI_IMAGE_REVISION", "")
# Empty means the export date, the same value written to os-release.
export OCI_IMAGE_VERSION := env("OCI_IMAGE_VERSION", "")

# BST_FLAGS adds options. BST_FLAGS_OVERRIDE replaces the defaults.
# BST_RUNNER lets isolated tests substitute a checkout adapter.
[group('build')]
[doc('Run bst inside the pinned bst2 container')]
[positional-arguments]
bst *ARGS:
    #!/usr/bin/env bash
    set -euo pipefail

    if [[ -n ${BST_RUNNER:-} ]]; then
        exec "$BST_RUNNER" "$@"
    fi

    # Environment flags are whitespace-separated. Arrays keep glob characters literal.
    read -ra flags <<< "${BST_FLAGS_OVERRIDE:-${BST_FLAGS:-}}"
    if [[ -z ${BST_FLAGS_OVERRIDE:-} ]]; then
        [[ " ${flags[*]} " == *" --no-interactive "* ]] || flags+=(--no-interactive)
        if [[ ! " ${flags[*]} " =~ [[:space:]](-o|--option)[[:space:]]secure_boot_signing[[:space:]](true|false)[[:space:]] ]]; then
            flags+=(-o secure_boot_signing "$secure_boot_signing")
        fi
    fi

    # Podman's default PID cap counts threads. Parallel builders plus casd exceed it.
    mkdir -p "$HOME/.cache/buildstream"
    exec podman run --rm --privileged --pids-limit=-1 --device /dev/fuse --network=host \
        -v "$PWD:/src:rw" -w /src \
        -v "$HOME/.cache/buildstream:/root/.cache/buildstream:rw" \
        "$bst2_image" bash -c 'exec bst --colors "$@"' -- "${flags[@]}" "$@"

# The GHCR proxy uses the same cache directory as bst. See docs/ci.md.
[group('build')]
[doc('Start or stop the GHCR BuildStream cache proxy')]
cache-proxy $action="start":
    #!/usr/bin/env bash
    set -euo pipefail
    name=bst-cache-proxy
    running() { [ -n "$(podman ps -q --filter "name=^${name}$" --filter status=running)" ]; }
    case "${action}" in
        start) ;;
        stop)
            if [ -n "${CACHE_PROXY_LOG:-}" ]; then podman logs "$name" > "$CACHE_PROXY_LOG" 2>&1 || true; fi
            podman rm -f "$name" >/dev/null 2>&1 || true
            exit 0 ;;
        *) echo "usage: just cache-proxy [start|stop]" >&2; exit 2 ;;
    esac
    store="${CACHE_PROXY_STORE:-${HOME}/.cache/mercury-bst-cache-proxy}"
    mkdir -p "$store" "${HOME}/.cache/buildstream"
    podman rm -f "$name" >/dev/null 2>&1 || true
    # label=disable: the proxy reads casd's object store from the bind mount.
    podman run -d --name "$name" --security-opt label=disable --network=host \
        -v "${HOME}/.cache/buildstream:/bstcache:ro" \
        -v "${store}:/store" \
        -v "${PWD}/scripts:/scripts:ro" \
        -e CACHE_REPO="${CACHE_REPO:-ghcr.io/projectsolstice/mercury-bst-cache}" \
        -e CACHE_PUSH="${CACHE_PUSH:-0}" \
        -e REGISTRY_USER -e REGISTRY_TOKEN -e CACHE_SOURCE \
        -e UPSTREAMS="https://gbm.gnome.org:11003,https://cache.freedesktop-sdk.io:11001" \
        -e USED_LOG=/store/used.log \
        "${bst2_image}" python3 /scripts/bst_ghcr_cache.py >/dev/null
    for _ in $(seq 120); do
        if podman logs "$name" 2>&1 | grep -q "serving on"; then podman logs "$name"; exit 0; fi
        running || { podman logs "$name" >&2; echo "cache proxy exited" >&2; exit 1; }
        sleep 1
    done
    podman logs "$name" >&2
    echo "cache proxy did not start within 120 s" >&2
    exit 1

# Runs in the bst2 container, which has grpcio and BuildStream's protos.
[group('check')]
[doc('Test the artifact cache proxy against a fake registry')]
test-cache-proxy:
    podman run --rm --security-opt label=disable --network=none \
        -v "$PWD/scripts:/scripts:ro" -v "$PWD/tests:/tests:ro" \
        -e PYTHONPATH=/scripts \
        -e PYTHONDONTWRITEBYTECODE=1 \
        "{{bst2_image}}" python3 -m unittest /tests/integration_bst_ghcr_cache.py

[group('maintain')]
[doc('Generate a Secure Boot key pair (release or test)')]
secure-boot-keygen $kind="release":
    #!/usr/bin/env bash
    set -euo pipefail
    key=files/boot-keys/private/secure-boot.key
    cert=files/boot-keys/modules/linux-module-cert.crt
    if [ -e "$key" ] || [ -e "$cert" ]; then
        echo "Refusing to overwrite $key or $cert; move them aside first." >&2
        exit 1
    fi
    case "${kind}" in
        release) cn="Mercury Secure Boot Signing Key" ;;
        test) cn="TEST Mercury Secure Boot Signing Key - do not ship" ;;
        *) echo "kind must be release or test" >&2; exit 1 ;;
    esac
    conf="$(mktemp)"
    trap 'rm -f "$conf"' EXIT
    cat > "$conf" <<EOF
    [req]
    distinguished_name = dn
    prompt = no
    x509_extensions = ext
    [dn]
    O = Project Solstice
    OU = Mercury
    CN = $cn
    [ext]
    basicConstraints = critical,CA:FALSE
    keyUsage = digitalSignature
    extendedKeyUsage = codeSigning
    subjectKeyIdentifier = hash
    authorityKeyIdentifier = keyid
    EOF
    (umask 077 && openssl req -x509 -new -quiet -config "$conf" -newkey rsa:4096 \
        -sha256 -nodes -days 36500 -keyout "$key" -out "$cert")
    chmod 644 "$cert"
    openssl x509 -in "$cert" -noout -subject -enddate -fingerprint -sha256
    echo "Private key: $key (never commit; store it as the MERCURY_SECURE_BOOT_KEY secret)"

# Update CI-managed source pins locally; never commit, push, or open a PR.
[group('maintain')]
[doc('Update CI-managed source pins locally (never commits)')]
[positional-arguments]
update-sources *FLAGS:
    python3 scripts/update_sources.py "$@"

[group('check')]
[doc('Run the Python test suite')]
test:
    @for script in scripts/*.sh scripts/vm/*.sh; do bash -n "$script" || exit 1; done
    python3 -B -m unittest discover -s tests -p 'test_*.py'

[group('check')]
[doc('Run tests and validate the full BuildStream graph')]
validate: test
    just bst show --deps all oci/mercury.bst

[group('build')]
[doc('Build oci/mercury.bst and load it into podman')]
build:
    just bst build oci/mercury.bst
    just export

[group('build')]
[doc('Export the built OCI image into podman')]
export:
    @bash scripts/export.sh

# Push exported image to a local zot registry for lab testing.
[group('build')]
[doc('Push the exported image to a local zot registry')]
push-local $registry="localhost:5000":
    $SUDO_CMD podman push "$image" "docker://$registry/$image"

# Remove generated artifacts (disk image, ISO, OVMF vars, build output).
[group('build')]
[doc('Remove generated disk images, ISO, OVMF vars and build output')]
clean:
    rm -f bootable.raw .ovmf-vars.fd mercury-live.iso install-test.raw install-test-luks.raw install-test-serial.log install-test-vars.fd
    rm -rf .build-out .build-ownership .build-ownership-source logs/boot-test

[group('build')]
[doc('Build the offline UEFI live installer ISO from a local OCI image')]
iso $output="mercury-live.iso" $image=("localhost/" + image_name + ":" + image_tag):
    #!/usr/bin/env bash
    set -euo pipefail
    if podman image exists "${image}" 2>/dev/null || [[ "${image}" != localhost/* ]]; then
        python3 scripts/build_iso.py --no-sudo --image "${image}" --output "${output}"
    else
        $SUDO_CMD python3 scripts/build_iso.py --image "${image}" --output "${output}"
    fi

_require-image:
    @$SUDO_CMD podman image exists "$image" || { echo "Missing $image. Run 'just build' first." >&2; exit 1; }

[group('vm')]
[doc('Install the built image to a raw disk image')]
generate-bootable-image $base_dir=base_dir $filesystem=filesystem: _require-image
    #!/usr/bin/env bash
    set -euo pipefail
    disk="$base_dir/bootable.raw"
    [[ -e $disk ]] || fallocate -l 30G "$disk"
    $SUDO_CMD podman run --rm --privileged --pid=host \
        -v /var/lib/containers:/var/lib/containers -v /dev:/dev \
        -v "$(realpath "$base_dir"):/data" --security-opt label=type:unconfined_t \
        "$image" bootc install to-disk --via-loopback /data/bootable.raw \
        --filesystem "$filesystem" --wipe --bootloader systemd --karg systemd.firstboot=no
    sync
    echo "Bootable disk ready at $disk"

# Boot the raw disk image under UEFI with the host's QEMU and OVMF.
[group('vm')]
[doc('Boot the raw disk image in QEMU')]
boot-vm $base_dir=base_dir:
    #!/usr/bin/env bash
    set -euo pipefail

    DISK=$(realpath "${base_dir}/bootable.raw")
    if [ ! -e "$DISK" ]; then
        echo "ERROR: ${DISK} not found. Run 'just generate-bootable-image' first." >&2
        exit 1
    fi
    command -v qemu-system-x86_64 &>/dev/null || { echo "ERROR: qemu-system-x86_64 not installed" >&2; exit 1; }

    source scripts/vm/firmware.sh
    OVMF_VARS="${base_dir}/.ovmf-vars.fd"
    OVMF_CODE=$(prepare_firmware "$OVMF_VARS")

    echo "==> Booting ${DISK} in QEMU (UEFI, KVM)..."
    echo "    Firmware: ${OVMF_CODE}"
    echo "    RAM: ${vm_ram}M, CPUs: ${vm_cpus}"
    echo ""

    qemu-system-x86_64 \
        -enable-kvm \
        -m "${vm_ram}" \
        -cpu host \
        -smp "${vm_cpus}" \
        -drive file="${DISK}",format=raw,if=virtio \
        -drive if=pflash,format=raw,readonly=on,file="${OVMF_CODE}" \
        -drive if=pflash,format=raw,file="${OVMF_VARS}" \
        -device virtio-vga \
        -display gtk \
        -device virtio-keyboard \
        -device virtio-mouse \
        -device virtio-net-pci,netdev=net0 \
        -netdev user,id=net0,hostfwd=tcp:127.0.0.1:2222-:22 \
        -chardev stdio,id=char0,mux=on,signal=off \
        -serial chardev:char0 \
        -serial chardev:char0 \
        -mon chardev=char0

[group('vm')]
[doc('Run unencrypted + LUKS2 install, OOBE, and boot checks in QEMU')]
install-test $base_dir=base_dir: _require-image
    @bash scripts/vm/install-test.sh

[group('check')]
[doc('Test BuildStream ownership and non-root export in disposable containers')]
test-ownership:
    python3 -m unittest discover -s tests -p 'integration_ownership_*.py' -v

[group('build')]
[doc('Rechunk an image into content-addressed layers with chunkah')]
chunkify $image_ref:
    @bash scripts/chunkify.sh

_require-bcvk: _require-image
    @command -v bcvk >/dev/null || { echo "Install bcvk, qemu-kvm and virtiofsd first." >&2; exit 1; }

[group('vm')]
[doc('Boot the built image in an ephemeral bcvk VM')]
boot-fast: _require-bcvk
    $SUDO_CMD bcvk ephemeral run-ssh --memory "${vm_ram}M" --vcpus "$vm_cpus" "localhost/$image"

[group('vm')]
[doc('Boot the image headless and check graphical.target (CI smoke test)')]
boot-test: _require-bcvk
    @bash scripts/vm/boot-test.sh

[group('check')]
[doc('Generate an SPDX SBOM for the built image')]
sbom:
    #!/usr/bin/env bash
    set -euo pipefail

    ELEMENT="oci/mercury.bst"
    SPDX_NAME="mercury"
    OUTFILE="mercury.spdx.json"

    # Create bind sources even on a cold CI cache.
    mkdir -p "$HOME/.cache/buildstream" "$HOME/.cache/pip" "$HOME/.config/buildstream-generate"
    GIT_SHA="$(git rev-parse HEAD 2>/dev/null || echo unknown)"

    # Resolve the signed graph used for publication. Prime generated sources
    # first so make output cannot pollute buildstream-sbom's bst show pipe.
    podman run --rm \
        --privileged \
        --device /dev/fuse \
        --network=host \
        -v "${PWD}:/src:rw" \
        -v "${HOME}/.cache/buildstream:/root/.cache/buildstream:rw" \
        -v "${HOME}/.config/buildstream-generate:/root/.config/buildstream-generate:rw" \
        -v "${HOME}/.cache/pip:/root/.cache/pip:rw" \
        -w /src \
        -e ELEMENT="${ELEMENT}" \
        -e SPDX_NAME="${SPDX_NAME}" \
        -e OUTFILE="${OUTFILE}" \
        -e GIT_SHA="${GIT_SHA}" \
        "${bst2_image}" \
        bash -euo pipefail -c '
            bst --no-colors -o secure_boot_signing true show --deps none "$ELEMENT" >/dev/null
            for attempt in 1 2 3; do
                pip install --quiet \
                    git+https://gitlab.com/BuildStream/buildstream-sbom.git@0706fec3bedf6f73bd9d2fed32c2aed585feef8d \
                    && break
                echo "buildstream-sbom install failed (attempt ${attempt}/3); retrying in 5s..."
                if [ "$attempt" = 3 ]; then exit 1; fi
                sleep 5
            done
            buildstream-sbom "${ELEMENT}" \
                --spdx-name "${SPDX_NAME}" \
                --spdx-namespace "https://github.com/projectsolstice/mercury/sbom/${GIT_SHA}" \
                --spdx-creator "Tool: buildstream-sbom" \
                --spdx-creator "Organization: Project Solstice" \
                --deps all \
                --option secure_boot_signing true \
                --output "/src/${OUTFILE}"
        '
    echo ""
    echo "==> SBOM written to: $(pwd)/${OUTFILE}"
    du -sh "${OUTFILE}"
    echo ""
    echo "==> Package count:"
    jq '.packages | length' "${OUTFILE}"

[group('check')]
[doc('Verify the cosign signature of a published image')]
verify $image_ref="":
    # Exact identity: only build.yml on main may have signed. GitHub keeps
    # owner capitalisation in the cert; match case-insensitively.
    cosign verify \
        --certificate-identity-regexp \
            '(?i)^https://github\.com/projectsolstice/mercury/\.github/workflows/build\.yml@refs/heads/main$' \
        --certificate-oidc-issuer https://token.actions.githubusercontent.com \
        "${image_ref:-ghcr.io/projectsolstice/mercury:latest}"

[group('check')]
[doc('Check bootc, composefs, swap and systemd-oomd')]
lint:
    #!/usr/bin/env bash
    set -euo pipefail
    $SUDO_CMD podman run --rm --privileged --pull=never "$image" bootc container lint
    $SUDO_CMD podman run --rm -i --pull=never "$image" bash -s <<'CHECKS'
    set -uo pipefail
    STATUS=0
    fail() { echo "FAIL: $1" >&2; STATUS=1; }

    [[ -e /usr/lib/composefs/setup-root-conf.toml ]] || fail "missing composefs setup-root-conf.toml"
    for f in /usr/lib/ostree/prepare-root.conf /etc/ostree/prepare-root.conf; do
        [[ ! -e $f ]] || fail "$f selects the ostree backend"
    done

    SD=/usr/lib/systemd
    [ -f "$SD/system/mercury-zram.service" ] || fail "mercury-zram.service not shipped"
    [ -x /usr/libexec/mercury/zram-setup ] || fail "/usr/libexec/mercury/zram-setup missing or not executable"
    [ -L "$SD/system/swap.target.wants/mercury-zram.service" ] || fail "mercury-zram.service not enabled in swap.target"

    # GNOME OS zswap-generator would add a loop-backed swap on the read-only root.
    if [ -e /usr/lib/systemd/system-generators/zswap-generator ] || [ -e /usr/lib/zswap-generator ]; then
        fail "GNOME OS zswap-generator still shipped"
    fi
    [ -e /usr/lib/sysctl.d/50-zswap.conf ] && fail "GNOME OS 50-zswap.conf sysctl still shipped"

    # systemd-oomd: shipped, enabled, and policy on every slice but session.slice.
    for unit in systemd-oomd.service systemd-oomd.socket; do
        [ -f "$SD/system/$unit" ] || fail "$unit not shipped (systemd built without oomd?)"
    done
    [ -x "$SD/systemd-oomd" ] || fail "systemd-oomd binary missing"
    [ -L "$SD/system/multi-user.target.wants/systemd-oomd.service" ] \
        || fail "systemd-oomd.service not enabled"
    [ -L "$SD/system/sockets.target.wants/systemd-oomd.socket" ] \
        || fail "systemd-oomd.socket not enabled"
    for d in system/system.slice.d user/app.slice.d user/background.slice.d; do
        grep -qx "ManagedOOMMemoryPressure=kill" "$SD/$d/10-mercury-oomd.conf" 2>/dev/null \
            || fail "$d has no ManagedOOMMemoryPressure=kill"
    done
    if grep -rqs "ManagedOOM" "$SD/user/session.slice.d" "$SD/user/slice.d"; then
        fail "oomd policy reaches session.slice: it would kill niri or Triton"
    fi

    [ "$STATUS" -eq 0 ] && echo "PASS: composefs/zram/oomd configuration OK"
    exit "$STATUS"
    CHECKS
