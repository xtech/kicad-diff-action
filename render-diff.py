"""Embed the vector comparisons, board renders and BOM changes in a single Actions artifact."""

import base64
from collections import Counter, defaultdict
import csv
import gzip
from html import escape
from itertools import zip_longest
from pathlib import Path
import re
from xml.etree import ElementTree

SVG = "{http://www.w3.org/2000/svg}"
XLINK = "{http://www.w3.org/1999/xlink}"


def radio_group(name, label, options):
    print(f'<div class="modes" id="{name}" role="radiogroup" aria-label="{label}">')
    for index, (key, title) in enumerate(options):
        checked = " checked" if index == 0 else ""
        print(f'<input type="radio" name="{name}" id="{name}-{key}" value="{key}"{checked}>'
              f'<label for="{name}-{key}">{title}</label>')
    print('</div>')


def add_plot(plots, name, width, height, data):
    plots[name] = (width, height, gzip.compress(data, compresslevel=5, mtime=0))


def board_render(path, plot_id, plots):
    data = path.read_bytes()
    # The embedded SVG handles its own origin, which can be negative for the bottom side.
    _, _, width, height = map(float, ElementTree.fromstring(data).attrib["viewBox"].split())
    add_plot(plots, f"{plot_id}-proposed", width, height, data)
    pad = max(width, height) * 0.025
    box = f"{-pad:g} {-pad:g} {width+2*pad:g} {height+2*pad:g}"
    return path.stem.title(), box, ""


def comparison(path, plot_id, plots):
    root = ElementTree.parse(path).getroot()
    label = escape(root.findtext(SVG + "title"))
    box = escape(root.attrib["viewBox"])
    boxes = escape(root.attrib["data-boxes"])
    clips = {clip.attrib["id"]: escape(clip.find(SVG + "path").attrib["d"])
             for clip in root.iter(SVG + "clipPath")}
    # Embed each source once. The viewer waits for both images before showing either layout.
    for image in root.iter(SVG + "image"):
        name = f'{plot_id}-{escape(image.attrib["id"])}'
        data = base64.b64decode(image.attrib[XLINK + "href"].split(",", 1)[1])
        add_plot(plots, name, int(image.attrib["width"]), int(image.attrib["height"]), data)
    return label, box, f' data-boxes="{boxes}" data-removed="{clips["removed"]}" data-added="{clips["added"]}"'


def read_bom(path):
    parts = defaultdict(list)
    with path.open(newline="", encoding="utf-8-sig") as source:
        for row in csv.DictReader(source):
            reference = row.pop("Designator")
            parts[reference].append(row)
    return parts


def bom_changes(base, proposed):
    def reference_key(ref):
        return [int(part) if part.isdigit() else part.casefold() for part in re.split(r"(\d+)", ref)]

    for ref in sorted(base | proposed, key=reference_key):
        # Keep repeated references, such as unannotated parts, in export order.
        for old, new in zip_longest(base[ref], proposed[ref]):
            if old == new:
                continue
            kind = "added" if old is None else "removed" if new is None else "changed"
            before, after = old or {}, new or {}
            fields = [(name, before.get(name, ""), after.get(name, ""))
                      for name in before | after if before.get(name, "") != after.get(name, "")]
            if not fields and kind != "changed":
                fields = [("Designator", ref if old is not None else "", ref if new is not None else "")]
            if fields:
                yield ref, kind, fields


def render_bom(base_path, proposed_path):
    changes = list(bom_changes(read_bom(base_path), read_bom(proposed_path)))
    print('<section id="bom" aria-labelledby="bom-title"><header><h2 id="bom-title">Bill of materials</h2>')
    if not changes:
        print('</header><p>No BOM changes</p></section>')
        return

    counts = Counter(kind for _, kind, _ in changes)
    filters = [("all", f"All ({len(changes)})")]
    filters.extend((kind, f"{kind.title()} ({counts[kind]})") for kind in ("added", "changed", "removed"))
    radio_group("bom-filter", "Filter by change", filters)
    print('<input id="bom-search" type="search" aria-label="Search BOM changes" placeholder="Search BOM">'
          '</header><div class="bom-scroll"><table aria-labelledby="bom-title">'
          '<thead><tr><th>Designator</th><th>Field</th><th>Before</th><th>After</th></tr></thead>')
    for ref, kind, fields in changes:
        print(f'<tbody data-change="{kind}">')
        for index, (field, before, after) in enumerate(fields):
            print('<tr>')
            if index == 0:
                print(f'<th scope="rowgroup" rowspan="{len(fields)}"><div>{escape(ref)}'
                      f'<span>{kind.title()}</span></div></th>')
            print(f'<th scope="row">{escape(field)}</th><td>{escape(before)}</td><td>{escape(after)}</td></tr>')
        print('</tbody>')
    print('</table><p id="bom-empty" role="status" hidden>No matching BOM changes</p></div></section>')


def render_sections():
    plots = {}
    sections = [("pcb", "PCB with fills", "Layers"), ("pcb_no_fills", "PCB without fills", "Layers"),
                ("sch", "Schematic", "Sheets")]
    if Path("diff/renders").is_dir():
        sections.append(("renders", "2D renders", "Board sides"))
    modes = [(key, title) for key, title, _ in sections]
    bom_paths = [Path("diff/bom_base.csv"), Path("diff/bom_proposed.csv")]
    has_bom = all(path.is_file() for path in bom_paths)
    if has_bom:
        modes.append(("bom", "BOM diff"))
    radio_group("mode", "View", modes)
    radio_group("layout", "Comparison layout", [("overlay", "Overlay"), ("split", "Side by side")])
    print('</header><main><aside>')
    for key, title, noun in sections:
        directory = Path("diff") / key
        if not directory.is_dir():
            raise SystemExit(f"Missing diff output: {directory}")
        if key == "renders":
            pages = [directory / "top.svg", directory / "bottom.svg"]
            read_page = board_render
        else:
            pages = sorted(directory.glob("page-*.svg"))
            read_page = comparison
        hidden = "" if key == "pcb" else " hidden"
        print(f'<section id="{key}"{hidden}><h2>{noun}<small>{len(pages)}</small></h2>'
              f'<div class="items" role="radiogroup" aria-label="{title}">')
        for number, path in enumerate(pages, 1):
            plot_id = f"{key}-{path.stem}"
            label, box, changes = read_page(path, plot_id, plots)
            thumbnail = base64.b64encode(path.with_suffix(".png").read_bytes()).decode("ascii")
            checked = " checked" if number == 1 else ""
            print(f'<label class="item"><input type="radio" name="page-{key}" data-box="{box}" data-plot="{plot_id}"{changes}{checked}>'
                  f'<img class="thumb" src="data:image/png;base64,{thumbnail}" alt="">'
                  f'<div><span>{label}</span><small class="viewed"></small></div>'
                  f'<small>{number:02}</small></label>')
        print('</div></section>')
    print('</aside>')
    if has_bom:
        render_bom(*bom_paths)
    return plots


if __name__ == "__main__":
    template = Path(__file__).with_name("diff-gallery.html").read_text(encoding="utf-8")
    start, rest = template.split("<!-- GALLERIES -->")
    viewer, end = rest.split("<!-- PLOTS -->")
    print(start)
    plots = render_sections()
    print(viewer)
    for plot_id, (width, height, compressed) in plots.items():
        data = base64.b64encode(compressed).decode("ascii")
        print(f'<script id="{plot_id}" type="application/octet-stream" '
              f'data-width="{width}" data-height="{height}">{data}</script>')
    print(end)
