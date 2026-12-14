#!/usr/bin/env bash
set -euo pipefail

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
board=$1
BOARD_NAME=${board##*/}
scripts=$(cd "$(dirname "$0")" && pwd)

for section in sch pcb pcb_no_fills; do
    extension=kicad_pcb
    zones=none
    if [[ $section == sch ]]; then extension=kicad_sch; fi
    if [[ $section == pcb_no_fills ]]; then zones=unfill; fi
    output="${BOARD_NAME}-diff_${extension#kicad_}.pdf"
    # Keep KiDiff's original vector plots until the gallery images have been built.
    kicad-diff.py --no_reader --all_pages --only_different --keep_pngs --zones "$zones" \
        --cache_dir "$tmp/$section/cache" --old_file_hash base --new_file_hash proposed \
        --output_dir "$tmp/$section/pages" --output_name "$output" \
        "/work/base/$board.$extension" "/work/proposed/$board.$extension"
    mkdir -p "diff/$section"
    mv "$tmp/$section/pages/$output" "diff/$section/$output"
    python3 "$scripts/vector-diff.py" "$tmp/$section" "diff/$section" "$BOARD_NAME"
done

# Render the proposed board even when KiDiff found no changed layers.
kibot -c "$scripts/board-views.kibot.yaml" -d diff/renders \
    -b "/work/proposed/$board.kicad_pcb" -e "/work/proposed/$board.kicad_sch"
for side in top bottom; do
    rsvg-convert --keep-aspect-ratio --width 128 --height 128 \
        -o "diff/renders/$side.png" "diff/renders/$side.svg"
done

for revision in base proposed; do
    project="/work/$revision/$board"
    if [[ -n ${BOM_CONFIG:-} ]]; then
        # Use the production BOM definition for both revisions, including its part filters.
        mkdir "$tmp/$revision-bom"
        (cd /work/proposed && kibot -c "$BOM_CONFIG" -s drc,set_text_variables -d "$tmp/$revision-bom" \
            -b "$project.kicad_pcb" -e "$project.kicad_sch" bom)
        csv="$tmp/$revision-bom/$BOM_FILE"
    else
        csv="$tmp/$revision.csv"
        kicad-cli sch export bom --fields Reference,Value,Footprint,DNP --labels Designator,Value,Footprint,DNP \
            --ref-range-delimiter '' -o "$csv" "$project.kicad_sch"
    fi
    python3 "$scripts/normalize-bom.py" "$csv" > "diff/bom_$revision.csv"
done
diff -u --label base --label proposed diff/bom_base.csv diff/bom_proposed.csv \
    > diff/bom_diff.txt || [[ $? == 1 ]]
python3 "$scripts/render-diff.py" > pcb-diff.html
