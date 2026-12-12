"""Embed the vector comparisons and gallery controls in a single Actions artifact."""

import base64
import gzip
from html import escape
from pathlib import Path
from xml.etree import ElementTree

SVG = "{http://www.w3.org/2000/svg}"
XLINK = "{http://www.w3.org/1999/xlink}"


def radio_group(name, label, options):
    print(f'<div class="modes" role="radiogroup" aria-label="{label}">')
    for index, (key, title) in enumerate(options):
        checked = " checked" if index == 0 else ""
        print(f'<input type="radio" name="{name}" id="{name}-{key}" value="{key}"{checked}>'
              f'<label for="{name}-{key}">{title}</label>')
    print('</div>')


def render_sections():
    plots = {}
    sections = [("pcb", "PCB with fills", "Layers"), ("pcb_no_fills", "PCB without fills", "Layers"),
                ("sch", "Schematic", "Sheets")]
    radio_group("mode", "Diff view", [(key, title) for key, title, _ in sections])
    radio_group("layout", "Comparison layout", [("overlay", "Overlay"), ("split", "Side by side")])
    print('</header><main><aside>')
    for key, title, noun in sections:
        directory = Path("diff") / key
        if not directory.is_dir():
            raise SystemExit(f"Missing diff output: {directory}")
        pages = sorted(directory.glob("page-*.svg"))
        hidden = "" if key == "pcb" else " hidden"
        print(f'<section id="{key}"{hidden}><h2>{noun}<small>{len(pages)}</small></h2>'
              f'<div class="items" role="radiogroup" aria-label="{title}">')
        for number, path in enumerate(pages, 1):
            root = ElementTree.parse(path).getroot()
            label = escape(root.findtext(SVG + "title"))
            box = escape(root.attrib["viewBox"])
            boxes = escape(root.attrib["data-boxes"])
            clips = {clip.attrib["id"]: escape(clip.find(SVG + "path").attrib["d"])
                     for clip in root.iter(SVG + "clipPath")}
            plot_id = f"{key}-{path.stem}"
            # Embed each source once. The viewer waits for both images before showing either layout.
            for image in root.iter(SVG + "image"):
                name = f'{plot_id}-{escape(image.attrib["id"])}'
                data = base64.b64decode(image.attrib[XLINK + "href"].split(",", 1)[1])
                size = int(image.attrib["width"]), int(image.attrib["height"])
                plots[name] = (*size, gzip.compress(data, compresslevel=5, mtime=0))
            thumbnail = base64.b64encode(path.with_suffix(".png").read_bytes()).decode("ascii")
            checked = " checked" if number == 1 else ""
            print(f'<label class="item"><input type="radio" name="page-{key}" data-box="{box}" data-plot="{plot_id}" '
                  f'data-boxes="{boxes}" data-removed="{clips["removed"]}" data-added="{clips["added"]}"{checked}>'
                  f'<img class="thumb" src="data:image/png;base64,{thumbnail}" alt="">'
                  f'<div><span>{label}</span><small class="viewed"></small></div>'
                  f'<small>{number:02}</small></label>')
        print('</div></section>')
    print('</aside>')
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
