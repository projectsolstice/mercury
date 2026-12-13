#!/usr/bin/env bash
# Slice runners warm Mercury's package cache. Only the image runner needs
# the entire runtime closure, including artifacts from upstream junctions.
set -euo pipefail
read -ra targets <<< "${TARGETS:?}"
if [[ ${PACKAGE_SLICE:-false} != true ]]; then
    exec just bst build "${targets[@]}"
fi

# Use the evaluated graph so conditional dependencies and nested stacks work.
# A stack has no files and building it can pull every upstream dependency.
graph=$(just bst --no-colors show --deps run --format '%{kind} %{name}' "${targets[@]}")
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
# Uncached packages still bring in their build dependencies on demand.
printf 'Warming %d Mercury packages for %s\n' "${#packages[@]}" "$TARGETS"
exec just bst build --deps none "${packages[@]}"
