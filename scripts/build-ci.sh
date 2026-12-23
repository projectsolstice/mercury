#!/usr/bin/env bash
# Warm Mercury's package cache on slice runners without pulling the full upstream runtime.
set -euo pipefail
read -ra targets <<< "${TARGETS:?}"
if [[ ${PACKAGE_SLICE:-false} != true ]]; then
    exec python3 -B -m tools.solstice_build bst build "${targets[@]}"
fi

# Walk the evaluated graph so conditionals and nested stacks work; skip stacks and upstream junctions.
graph=$(python3 -B -m tools.solstice_build bst --no-colors show --deps run --format '%{kind} %{name}' "${targets[@]}")
packages=()
while read -r kind name; do
    [[ $kind == stack || $name == *:* ]] && continue
    [[ $name == *.bst && -f elements/$name ]] || {
        echo "Unexpected BuildStream element: $kind $name" >&2
        exit 1
    }
    packages+=("$name")
done <<< "$graph"
if (( ${#packages[@]} == 0 )); then
    echo "No Mercury packages found in $TARGETS" >&2
    exit 1
fi
# Uncached packages still pull their build dependencies on demand.
printf 'Warming %d Mercury packages for %s\n' "${#packages[@]}" "$TARGETS"
exec python3 -B -m tools.solstice_build bst build --deps none "${packages[@]}"
