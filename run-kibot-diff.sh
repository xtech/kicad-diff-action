#!/usr/bin/env bash
# Compare the working tree's PCB, schematic, and BOM with a base commit (default: main).
set -euo pipefail

if [[ ${1:-} == -h || ${1:-} == --help ]]; then
    cat <<EOF
Usage: $0 [base-commit]
Compare the working tree with main, falling back to origin/HEAD and then HEAD.
Requires Bash, Git, tar, rsync and Docker.
Set KICAD_BOARD to a repository-relative path without its extension to select a board.
Set BOM_CONFIG and BOM_FILE together for a custom KiBot BOM.
Each run fetches the latest action from main on GitHub.
Set KICAD_DIFF_ACTION_REPO to a local clone to use its main branch offline.
Open local-diff/pcb-diff.html after rendering.
EOF
    exit 0
fi
if (( $# > 1 )); then
    printf 'Usage: %s [base-commit]\n' "$0" >&2
    exit 1
fi

cd "$(dirname "$0")"
cd "$(git rev-parse --show-toplevel)"
if [[ -L local-diff || ( -e local-diff && ! -d local-diff ) ]]; then
    echo "Expected local-diff to be a directory inside the repository." >&2
    exit 1
fi

base_ref=${1:-refs/heads/main}
if (( $# == 0 )) && ! git show-ref --verify --quiet "$base_ref"; then
    base_ref=$(git symbolic-ref --quiet refs/remotes/origin/HEAD || echo HEAD)
fi
if ! base_sha=$(git rev-parse --verify --quiet --end-of-options "${base_ref}^{commit}"); then
    printf 'Unknown base commit: %s\n' "$base_ref" >&2
    exit 1
fi

board=${KICAD_BOARD:-}
for path in "$board" "${BOM_CONFIG:-}" "${BOM_FILE:-}"; do
    if [[ $path == /* || /$path/ == */../* ]]; then
        echo "Expected a relative path inside the project: $path" >&2
        exit 1
    fi
done
if [[ -n ${BOM_CONFIG:-} && -z ${BOM_FILE:-} || -z ${BOM_CONFIG:-} && -n ${BOM_FILE:-} ]]; then
    echo "Set both BOM_CONFIG and BOM_FILE to use a custom KiBot BOM." >&2
    exit 1
fi

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

# Keep KiCad's temporary and generated files out of the working tree.
proposed=$work/project/proposed
mkdir -p "$work/project/base" "$proposed" "$work/output" "$work/action"
git archive "$base_sha" | tar -x -C "$work/project/base"
git ls-files --cached --others --exclude-standard -z -- . ':(exclude)local-diff' |
    rsync -a --from0 --files-from=- --ignore-missing-args ./ "$proposed/"

if [[ -z $board ]]; then
    # Prefer a single KiCad project when backup copies also contain a PCB and schematic.
    shopt -s globstar nullglob dotglob
    boards=()
    projects=()
    for pcb in "$proposed"/**/*.kicad_pcb; do
        prefix=${pcb%.kicad_pcb}
        [[ -f $prefix.kicad_sch ]] || continue
        path=${prefix#"$proposed/"}
        boards+=("$path")
        if [[ -f $prefix.kicad_pro ]]; then projects+=("$path"); fi
    done
    if (( ${#projects[@]} == 1 )); then
        board=${projects[0]}
    elif (( ${#boards[@]} == 1 )); then
        board=${boards[0]}
    else
        echo "Set KICAD_BOARD to the board path without its extension. Found ${#boards[@]} PCB and schematic pairs." >&2
        for path in "${boards[@]}"; do printf '  %s\n' "$path" >&2; done
        exit 1
    fi
fi
for revision in base proposed; do
    for extension in kicad_pcb kicad_sch; do
        if [[ ! -f $work/project/$revision/$board.$extension ]]; then
            echo "Missing $board.$extension in $revision" >&2
            exit 1
        fi
    done
done
if [[ -n ${BOM_CONFIG:-} && ! -f $proposed/$BOM_CONFIG ]]; then
    echo "Missing KiBot config in working tree: $BOM_CONFIG" >&2
    exit 1
fi

# Fetch the latest action from main without exposing either repository's Git metadata to Docker.
action_repo=${KICAD_DIFF_ACTION_REPO:-https://github.com/xtech/kicad-diff-action.git}
git init --quiet --bare "$work/action.git"
git --git-dir="$work/action.git" fetch --quiet --depth 1 --no-tags "$action_repo" refs/heads/main
git --git-dir="$work/action.git" archive FETCH_HEAD | tar -x -C "$work/action"

printf 'Using kicad-diff-action main (%s)\n' "$(git --git-dir="$work/action.git" rev-parse --short FETCH_HEAD)"
printf 'Comparing %s against %s (%s)\n' "$board" "$base_ref" "${base_sha:0:12}"
docker run --rm --network none --user "$(id -u):$(id -g)" -e HOME=/tmp \
    -v "$work/action:/action:ro" -v "$work/project:/work" -v "$work/output:/output" -w /output \
    -e BOM_CONFIG -e BOM_FILE ghcr.io/inti-cmnb/kicad10_auto_full:latest \
    bash /action/kibot-diff.sh "$board"

mv "$work/output/pcb-diff.html" "$work/output/diff/"
if [[ ! -d local-diff ]]; then printf '*\n' > "$work/output/diff/.gitignore"; fi
# Remove stale plots from previous runs without deleting unrelated files.
rsync -a --delete --filter='risk /*/page-*.svg' --filter='risk /*/page-*.png' \
    --filter='risk /*/*-diff_*.pdf' --filter='protect *' "$work/output/diff/" local-diff/
printf 'Open %s/local-diff/pcb-diff.html\n' "$PWD"
