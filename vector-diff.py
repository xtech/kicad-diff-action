"""Write a standalone SVG for each changed KiDiff layer or schematic sheet."""

import base64
import csv
from html import escape
import json
from pathlib import Path
import re
import subprocess
import sys

from PIL import Image, ImageChops

TILE = 4


def tint_clip(delta, tolerance, margin, cells):
    # Reordering identical schematic strokes can change antialiasing by 1–2 gray levels.
    # Threshold before reducing so even a single high-contrast pixel survives.
    if delta.getextrema()[1] <= tolerance:
        return ""
    grid = delta.point(lambda v: 255 if v > tolerance else 0).reduce(TILE)

    # Combine adjacent tiles in each row into a single rectangle in the clip path.
    path = []
    for y in range(grid.height):
        row = grid.crop((0, y, grid.width, y + 1)).tobytes()
        for run in re.finditer(rb"[^\0]+", row):
            left, right = run.span()
            cells.update((x, y) for x in range(left, right))
            width = (right - left) * TILE + 2 * margin
            path.append(f"M{left*TILE-margin} {y*TILE-margin}h{width}v{TILE+2*margin}h-{width}z")
    return "".join(path)


def change_map(page, schematic):
    # KiDiff keeps skipped pages too. Its red/green comparison is gray on unchanged pages.
    with Image.open(page) as image:
        red, green, _ = image.convert("RGB").split()
    tolerance = 2 if schematic else 0
    # Allow for rounding between the raster and vector viewports. Thin lines on
    # PCB plots can also have gaps in the 150 DPI comparison.
    margin = 2 if schematic else 8
    cells = set()
    clips = {
        "removed": tint_clip(ImageChops.subtract(red, green), tolerance, margin, cells),
        "added": tint_clip(ImageChops.subtract(green, red), tolerance, margin, cells),
    }
    return clips, change_boxes(cells, radius=3 if schematic else 2)


def change_boxes(cells, radius):
    # Group nearby strokes into review stops. Keep the tint clip tighter than
    # the boxes, which can span large areas of unchanged wiring.
    boxes = []
    while cells:
        stack = [cells.pop()]
        left, top = right, bottom = stack[0]
        while stack:
            x, y = stack.pop()
            left, top = min(left, x), min(top, y)
            right, bottom = max(right, x), max(bottom, y)
            for i in range(x - radius, x + radius + 1):
                for j in range(y - radius, y + radius + 1):
                    if (i, j) in cells:
                        cells.remove((i, j))
                        stack.append((i, j))
        boxes.append([left * TILE, top * TILE, (right - left + 1) * TILE, (bottom - top + 1) * TILE])
    return sorted(boxes, key=lambda box: (box[1], box[0]))


def schematic_content(plot):
    # KiCad includes the file name and export timestamp in a non-rendered SVG title.
    return re.sub(rb"<title>[^<]*</title>", b"", plot[0], count=1)


def read_plot(cache, key, board, schematic):
    if schematic:
        source = cache / (board + key.removeprefix("Schematic_root") + ".svg")
    else:
        source = cache / (key + ".pdf")
    if not source.exists():  # Layer or sheet exists on only one revision.
        return None

    vector = (source.read_bytes() if schematic else
              subprocess.check_output(["pdftocairo", "-svg", str(source), "-"]))
    # The cache preview supplies only the page size and a tight initial camera frame.
    # All geometry displayed, including at the deepest zoom, comes from the vector plot.
    with Image.open(cache / (key + ".png")) as preview:
        bounds = ImageChops.invert(preview.convert("L")).getbbox()
        return vector, preview.width, preview.height, bounds


def write_thumbnail(path, comparison, bounds):
    # Downsample the finished KiDiff comparison, after old and new ink have been blended.
    with Image.open(comparison) as image:
        thumb = image.crop(bounds).convert("RGB")
        thumb.thumbnail((128, 128), Image.Resampling.LANCZOS)
        thumb.save(path)


def write_overlay(path, title, old, new, clips, boxes):
    plots = [plot for plot in (old, new) if plot is not None]
    if not plots:
        raise ValueError(f"No source vector plots for {title}")
    width = max(plot[1] for plot in plots)
    height = max(plot[2] for plot in plots)
    bounds = [plot[3] for plot in plots if plot[3]] or [(0, 0, width, height)]
    x, y = min(b[0] for b in bounds), min(b[1] for b in bounds)
    w, h = max(b[2] for b in bounds) - x, max(b[3] for b in bounds) - y
    pad = max(w, h) * 0.025
    if len(plots) == 1:
        clips["removed" if old else "added"] = f"M0 0H{width}V{height}H0Z"
    with path.open("w", encoding="utf-8") as svg:
        print(f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
              f'viewBox="{x-pad:g} {y-pad:g} {w+2*pad:g} {h+2*pad:g}" data-boxes="{json.dumps(boxes)}">'
              f'<title>{escape(title)}</title><defs>', file=svg)
        for change, ink in clips.items():
            print(f'<clipPath id="{change}"><path d="{ink}"/></clipPath>', file=svg)
        print('</defs>', file=svg)
        # Screen tints the monochrome ink. Darken gives KiDiff's (new, old, min) RGB
        # channels, including neutral gray where the same antialiased edges overlap.
        for revision, plot, color, change in [("base", old, "red", "removed"), ("proposed", new, "lime", "added")]:
            if plot is None:
                continue
            data, pw, ph, _ = plot
            url = base64.b64encode(data).decode("ascii")
            print(f'<g style="isolation:isolate;mix-blend-mode:darken">'
                  f'<rect width="{pw}" height="{ph}" fill="white"/>'
                  f'<image id="{revision}" width="{pw}" height="{ph}" preserveAspectRatio="none" '
                  f'xlink:href="data:image/svg+xml;base64,{url}"/>'
                  f'<rect width="{pw}" height="{ph}" fill="{color}" clip-path="url(#{change})" '
                  f'style="mix-blend-mode:screen"/></g>', file=svg)
        print("</svg>", file=svg)
    return x, y, x + w, y + h


def main(work, output, board):
    schematic = output.name == "sch"
    caches = [work / "cache" / revision for revision in ("base", "proposed")]
    names = {}
    if not schematic:
        for cache in caches:
            with (cache / "layers.csv").open(newline="", encoding="utf-8") as source:
                for row in csv.DictReader(source):
                    name, alias = row["Layer name"], row["User name"]
                    names[int(row["Layer ID"])] = f"{name} ({alias})" if alias else name

    # KiDiff names its per-layer/sheet PNG after the cache key followed by a zero-based subpage.
    keys = [page.stem[len("diff-"):-1] for page in (work / "pages").glob("diff-*0.png")]
    if not keys and not (work / "pages/no-diff.png").exists():
        raise ValueError(f"Missing KiDiff pages for {output}")
    written = set()
    number = 0
    for key in sorted(keys, key=None if schematic else layer_id):
        comparison = work / "pages" / f"diff-{key}0.png"
        clips, boxes = change_map(comparison, schematic)
        if not boxes:
            continue
        old, new = (read_plot(cache, key, board, schematic) for cache in caches)
        if schematic and old and new and schematic_content(old) == schematic_content(new):
            continue
        number += 1
        title = (key.removeprefix("Schematic_root").lstrip("-") or "Root sheet") if schematic else names[layer_id(key)]
        path = output / f"page-{number:03}.svg"
        bounds = write_overlay(path, title, old, new, clips, boxes)
        thumb_path = path.with_suffix(".png")
        write_thumbnail(thumb_path, comparison, bounds)
        written.update((path, thumb_path))
    for stale in (set(output.glob("page-[0-9]*.svg")) | set(output.glob("page-[0-9]*.png"))) - written:
        stale.unlink()


def layer_id(key):
    # KiDiff appends _1 for true-scale plots when the board bounds changed.
    return int(key.split("_")[0])


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3])
