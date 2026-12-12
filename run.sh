#!/usr/bin/env bash
set -euo pipefail

action=$(cd "$(dirname "$0")" && pwd)
cd "$(git rev-parse --show-toplevel)"
board=${1:?Pass the repository-relative board path without its extension}
base=${2:?Pass a base revision or run on pull_request}
for path in "$board" "${BOM_CONFIG:-}" "${BOM_FILE:-}"; do
    if [[ $path == /* || /$path/ == */../* ]]; then
        echo "Expected a relative path inside the project: $path" >&2
        exit 1
    fi
done
if [[ -n ${BOM_CONFIG:-} && -z ${BOM_FILE:-} || -z ${BOM_CONFIG:-} && -n ${BOM_FILE:-} ]]; then
    echo "Set both bom-config and bom-file to use a custom KiBot BOM." >&2
    exit 1
fi

if ! base_sha=$(git rev-parse --verify --quiet --end-of-options "$base^{commit}"); then
    echo "Base revision '$base' is missing. Fetch both revisions (fetch-depth: 2 for a PR merge)." >&2
    exit 1
fi

# Give KiCad writable snapshots without changing the checkout or passing Git credentials to Docker.
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
for revision in base proposed; do
    ref=HEAD
    if [[ $revision == base ]]; then ref=$base_sha; fi
    mkdir "$work/$revision"
    git archive "$ref" | tar -x -C "$work/$revision"
    for extension in kicad_pcb kicad_sch; do
        if [[ ! -f $work/$revision/$board.$extension ]]; then
            echo "Missing $board.$extension in $revision ($ref)" >&2
            exit 1
        fi
    done
done

if [[ -n ${BOM_CONFIG:-} && ! -f $work/proposed/$BOM_CONFIG ]]; then
    echo "Missing KiBot config in HEAD: $BOM_CONFIG" >&2
    exit 1
fi

output=$(mktemp -d "${RUNNER_TEMP:-/tmp}/kicad-diff.XXXXXXXX")
docker run --rm --network none --user "$(id -u):$(id -g)" -e HOME=/tmp \
    -v "$action:/action:ro" -v "$work:/work" -v "$output:/output" -w /output \
    -e BOM_CONFIG -e BOM_FILE ghcr.io/inti-cmnb/kicad10_auto_full:latest \
    bash /action/kibot-diff.sh "$board"
echo "Preview: $output/pcb-diff.html"
if [[ -n ${GITHUB_OUTPUT:-} ]]; then echo "directory=$output" >> "$GITHUB_OUTPUT"; fi
