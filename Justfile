[group('info')]
[doc('List available recipes')]
default:
    @just --list

export image_name := env("BUILD_IMAGE_NAME", "mercury")
export image_tag := env("BUILD_IMAGE_TAG", "latest")
export image := image_name + ":" + image_tag
export secure_boot_signing := env("BUILD_SECURE_BOOT_SIGNING", "false")
export base_dir := env("BUILD_BASE_DIR", ".")
export bst2_image := env("BST2_IMAGE", "registry.gitlab.com/freedesktop-sdk/infrastructure/freedesktop-sdk-docker-images/bst2:latest@sha256:1fd500d753dc87d74bfd53c10d6bd45be1ecfe078952db6c576f5534a44185db")
export chunkah_image := env("CHUNKAH_IMAGE", "quay.io/coreos/chunkah:v0.6.0@sha256:ff8b8b466a942ec6000445d4001fc661e2fc5a952ad9ee29b4de9ab09d1d1708")
export SUDO_CMD := if `id -u` == "0" { "" } else { "sudo" }
export vm_ram := env("VM_RAM", "8192")
export vm_cpus := env("VM_CPUS", "4")
export OCI_IMAGE_CREATED := env("OCI_IMAGE_CREATED", "")
export OCI_IMAGE_REVISION := env("OCI_IMAGE_REVISION", "")
export OCI_IMAGE_VERSION := env("OCI_IMAGE_VERSION", "")

[group('build')]
[doc('Run bst inside the pinned bst2 container')]
[positional-arguments]
bst *ARGS:
    #!/usr/bin/env bash
    set -euo pipefail
    [[ -n ${BST_RUNNER:-} ]] && exec "$BST_RUNNER" "$@"
    read -ra flags <<< "${BST_FLAGS_OVERRIDE:-${BST_FLAGS:-}}"
    if [[ -z ${BST_FLAGS_OVERRIDE:-} ]]; then
        [[ " ${flags[*]} " == *" --no-interactive "* ]] || flags+=(--no-interactive)
        if [[ ! " ${flags[*]} " =~ [[:space:]](-o|--option)[[:space:]]secure_boot_signing[[:space:]](true|false)[[:space:]] ]]; then
            flags+=(-o secure_boot_signing "$secure_boot_signing")
        fi
    fi
    mkdir -p "$HOME/.cache/buildstream"
    exec podman run --rm --privileged --pids-limit=-1 --device /dev/fuse --network=host \
        -v "$PWD:/src:rw" -w /src \
        -v "$HOME/.cache/buildstream:/root/.cache/buildstream:rw" \
        "$bst2_image" bash -c 'exec bst --colors "$@"' -- "${flags[@]}" "$@"

[group('build')]
[doc('Start or stop the GHCR BuildStream cache proxy')]
cache-proxy $action="start":
    #!/usr/bin/env bash
    set -euo pipefail
    name=bst-cache-proxy
    case "${action}" in
        start) ;;
        stop)
            [[ -n "${CACHE_PROXY_LOG:-}" ]] && podman logs "$name" > "$CACHE_PROXY_LOG" 2>&1 || true
            podman rm -f "$name" >/dev/null 2>&1 || true
            exit 0 ;;
        *) echo "usage: just cache-proxy [start|stop]" >&2; exit 2 ;;
    esac
    store="${CACHE_PROXY_STORE:-${HOME}/.cache/mercury-bst-cache-proxy}"
    mkdir -p "$store" "${HOME}/.cache/buildstream"
    podman rm -f "$name" >/dev/null 2>&1 || true
    podman run -d --name "$name" --security-opt label=disable --network=host \
        -v "${HOME}/.cache/buildstream:/bstcache:ro" \
        -v "${store}:/store" \
        -v "${PWD}/scripts:/scripts:ro" \
        -e CACHE_REPO="${CACHE_REPO:-ghcr.io/projectsolstice/mercury-bst-cache}" \
        -e CACHE_PUSH="${CACHE_PUSH:-0}" \
        -e REGISTRY_USER -e REGISTRY_TOKEN -e CACHE_SOURCE \
        -e UPSTREAMS="${UPSTREAMS-https://gbm.gnome.org:11003,https://cache.freedesktop-sdk.io:11001}" \
        -e USED_LOG=/store/used.log \
        "${bst2_image}" python3 /scripts/bst_ghcr_cache.py >/dev/null
    for _ in $(seq 120); do
        if podman logs "$name" 2>&1 | grep -q "serving on"; then podman logs "$name"; exit 0; fi
        [[ -n "$(podman ps -q --filter "name=^${name}$" --filter status=running)" ]] || { podman logs "$name" >&2; exit 1; }
        sleep 1
    done
    podman logs "$name" >&2; echo "cache proxy did not start within 120s" >&2; exit 1

[group('check')]
[doc('Test the artifact cache proxy against a fake registry')]
test-cache-proxy:
    podman run --rm --security-opt label=disable --network=none \
        -v "$PWD/scripts:/scripts:ro" -v "$PWD/tests:/tests:ro" \
        -e PYTHONPATH=/scripts -e PYTHONDONTWRITEBYTECODE=1 \
        "{{bst2_image}}" python3 -m unittest /tests/integration_bst_ghcr_cache.py

[group('maintain')]
[doc('Generate a Secure Boot key pair (release, test, or ephemeral)')]
secure-boot-keygen $kind="release":
    #!/usr/bin/env bash
    set -euo pipefail
    key=files/boot-keys/private/secure-boot.key
    cert=files/boot-keys/modules/linux-module-cert.crt
    case "${kind}" in
        release) cn="Mercury Secure Boot Signing Key" ;;
        test) cn="TEST Mercury Secure Boot Signing Key - do not ship" ;;
        ephemeral)
            cn="TEST Mercury Secure Boot Signing Key - do not ship"
            cert=files/boot-keys/private/secure-boot.crt ;;
        *) echo "kind must be release, test, or ephemeral" >&2; exit 1 ;;
    esac
    [[ ! -e "$key" && ! -e "$cert" ]] || { echo "Refusing to overwrite $key or $cert" >&2; exit 1; }
    mkdir -p "$(dirname "$key")" "$(dirname "$cert")"
    conf="$(mktemp)"; trap 'rm -f "$conf"' EXIT
    printf '[req]\ndistinguished_name=dn\nprompt=no\nx509_extensions=ext\n[dn]\nO=Project Solstice\nOU=Mercury\nCN=%s\n[ext]\nbasicConstraints=critical,CA:FALSE\nkeyUsage=digitalSignature\nextendedKeyUsage=codeSigning\nsubjectKeyIdentifier=hash\nauthorityKeyIdentifier=keyid\n' "$cn" > "$conf"
    (umask 077 && openssl req -x509 -new -quiet -config "$conf" -newkey rsa:4096 -sha256 -nodes -days 36500 -keyout "$key" -out "$cert")
    chmod 644 "$cert"
    openssl x509 -in "$cert" -noout -subject -enddate -fingerprint -sha256

[group('maintain')]
[doc('Generate a TPM2 PCR 11 signing key pair (RSA-2048; release or ephemeral)')]
pcr-keygen $kind="release":
    #!/usr/bin/env bash
    set -euo pipefail
    priv=files/boot-keys/private/tpm2-pcr-private-key.pem
    case "${kind}" in
        release) pub=files/boot-keys/pcr/tpm2-pcr-public-key.pem ;;
        ephemeral) pub=files/boot-keys/private/tpm2-pcr-public-key.pem ;;
        *) echo "kind must be release or ephemeral" >&2; exit 1 ;;
    esac
    [[ ! -e "$priv" && ! -e "$pub" ]] || { echo "Refusing to overwrite $priv or $pub" >&2; exit 1; }
    mkdir -p "$(dirname "$priv")" "$(dirname "$pub")"
    (umask 077 && openssl genpkey -algorithm RSA -pkeyopt rsa_keygen_bits:2048 -out "$priv")
    openssl pkey -in "$priv" -pubout -out "$pub"
    chmod 644 "$pub"
    openssl pkey -pubin -in "$pub" -outform DER | sha256sum | awk '{print "SHA256:" $1}'

[group('maintain')]
[doc('Update CI-managed source pins locally (never commits)')]
[positional-arguments]
update-sources *FLAGS:
    python3 scripts/update_sources.py "$@"

[group('check')]
[doc('Run static repo hygiene checks and the Python test suite')]
test:
    python3 -B scripts/mercury_dev.py doctor

[group('maintain')]
[doc('Run unified Mercury repo maintenance CLI (doctor, update, iso, export, vm-test, ...)')]
[positional-arguments]
dev *ARGS:
    python3 -B scripts/mercury_dev.py "$@"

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
[doc('Pack oci/mercury.bst with Chunkah and load it into Podman')]
export:
    @bash scripts/export.sh

[private]
pack-checked-out scratch:
    @bash scripts/export.sh --checked-out {{quote(scratch)}}

[private]
verify-uki rootfs:
    @bash scripts/export.sh --verify-uki {{quote(rootfs)}}

[group('build')]
[doc('Remove generated build and test artifacts')]
clean:
    rm -f bootable.raw .ovmf-vars.fd mercury-live.iso install-test.raw install-test-luks.raw install-test-serial.log install-test-vars.fd
    $SUDO_CMD rm -rf .build-out .build-out.* .build-ownership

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

_require-bcvk: _require-image
    @command -v bcvk >/dev/null || { echo "Install bcvk, qemu-kvm and virtiofsd first." >&2; exit 1; }

[group('vm')]
[doc('Run unencrypted + LUKS2 install, OOBE, and boot checks in QEMU')]
install-test $base_dir=base_dir:
    @if [ -z "${MERCURY_ROOTFS:-}" ]; then just _require-image; fi
    @bash scripts/vm/install-test.sh

[group('vm')]
[doc('Boot the built image in an ephemeral bcvk VM')]
boot-fast: _require-bcvk
    $SUDO_CMD bcvk ephemeral run-ssh --memory "${vm_ram}M" --vcpus "$vm_cpus" "localhost/$image"

[group('check')]
[doc('Generate an SPDX SBOM for the built image')]
sbom:
    #!/usr/bin/env bash
    set -euo pipefail
    mkdir -p "$HOME/.cache/buildstream" "$HOME/.cache/pip" "$HOME/.config/buildstream-generate"
    GIT_SHA="$(git rev-parse HEAD 2>/dev/null || echo unknown)"
    podman run --rm --privileged --device /dev/fuse --network=host \
        -v "${PWD}:/src:rw" \
        -v "${HOME}/.cache/buildstream:/root/.cache/buildstream:rw" \
        -v "${HOME}/.config/buildstream-generate:/root/.config/buildstream-generate:rw" \
        -v "${HOME}/.cache/pip:/root/.cache/pip:rw" \
        -w /src -e GIT_SHA="${GIT_SHA}" "${bst2_image}" bash -euo pipefail -c '
            bst --no-colors -o secure_boot_signing true show --deps none oci/mercury.bst >/dev/null
            for i in 1 2 3; do
                pip install --quiet git+https://gitlab.com/BuildStream/buildstream-sbom.git@0706fec3bedf6f73bd9d2fed32c2aed585feef8d && break
                [[ "$i" == 3 ]] && exit 1; sleep 5
            done
            buildstream-sbom oci/mercury.bst --spdx-name mercury \
                --spdx-namespace "https://github.com/projectsolstice/mercury/sbom/${GIT_SHA}" \
                --spdx-creator "Tool: buildstream-sbom" --spdx-creator "Organization: Project Solstice" \
                --deps all --option secure_boot_signing true --output /src/mercury.spdx.json
        '
    echo "==> SBOM written: mercury.spdx.json ($(jq '.packages | length' mercury.spdx.json) packages)"

[group('check')]
[doc('Verify the cosign signature of a published image')]
verify $image_ref="":
    cosign verify \
        --certificate-identity-regexp '(?i)^https://github\.com/projectsolstice/mercury/\.github/workflows/build\.yml@refs/heads/main$' \
        --certificate-oidc-issuer https://token.actions.githubusercontent.com \
        "${image_ref:-ghcr.io/projectsolstice/mercury:latest}"

[group('check')]
[doc('Check bootc, composefs, swap and systemd-oomd')]
lint:
    #!/usr/bin/env bash
    set -euo pipefail
    target=(--pull=never "$image")
    if [[ -n ${MERCURY_ROOTFS:-} ]]; then target=(--rootfs "$MERCURY_ROOTFS:O"); fi
    $SUDO_CMD podman run --rm --privileged "${target[@]}" bootc container lint
    $SUDO_CMD podman run --rm -i "${target[@]}" bash -s <<'CHECKS'
    set -uo pipefail
    STATUS=0; SD=/usr/lib/systemd
    fail() { echo "FAIL: $1" >&2; STATUS=1; }
    [[ -e /usr/lib/composefs/setup-root-conf.toml ]] || fail "missing composefs setup-root-conf.toml"
    for f in /usr/lib/ostree/prepare-root.conf /etc/ostree/prepare-root.conf; do [[ ! -e $f ]] || fail "$f selects ostree"; done
    ukis=(/boot/EFI/Linux/*.efi)
    [[ ${#ukis[@]} -eq 1 && -s ${ukis[0]} ]] || fail "expected one UKI under /boot/EFI/Linux"
    for f in /usr/lib/modules/*/vmlinuz /usr/lib/modules/*/initramfs.img; do [[ ! -e $f ]] || fail "unsplit kernel file remains: $f"; done
    [[ -x "$SD/system-generators/zram-generator" && -f "$SD/zram-generator.conf" ]] || fail "zram misconfigured"
    [[ ! -e "$SD/system-generators/zswap-generator" && ! -e /usr/lib/zswap-generator && ! -e /usr/lib/sysctl.d/50-zswap.conf ]] || fail "GNOME OS zswap still shipped"
    for u in systemd-oomd.service systemd-oomd.socket; do [[ -f "$SD/system/$u" ]] || fail "$u missing"; done
    [[ -x "$SD/systemd-oomd" && -L "$SD/system/multi-user.target.wants/systemd-oomd.service" && -L "$SD/system/sockets.target.wants/systemd-oomd.socket" ]] || fail "systemd-oomd not enabled"
    for d in system/system.slice.d user/app.slice.d user/background.slice.d; do
        grep -qx "ManagedOOMMemoryPressure=kill" "$SD/$d/10-mercury-oomd.conf" 2>/dev/null || fail "$d missing oomd policy"
    done
    grep -rqs "ManagedOOM" "$SD/user/session.slice.d" "$SD/user/slice.d" && fail "oomd reaches session.slice"
    [[ "$STATUS" -eq 0 ]] && echo "PASS: composefs/zram/oomd configuration OK"
    exit "$STATUS"
    CHECKS
