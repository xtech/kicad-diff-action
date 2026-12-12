"""Write one KiCad or JLC BOM row per designator, independent of KiBoM's grouping and row numbers."""

import csv
import re
import sys


def reference_key(row):
    return [int(part) if part.isdigit() else part.casefold()
            for part in re.split(r"(\d+)", row["Designator"])]


with open(sys.argv[1], newline="", encoding="utf-8-sig") as source:
    reader = csv.DictReader(source)
    if "Designator" not in (reader.fieldnames or []):
        raise SystemExit(f"Expected a Designator column in {source.name}")
    fields = [field for field in reader.fieldnames if field != "Component"]
    rows = []
    for row in reader:
        for reference in row["Designator"].split(","):
            rows.append({**row, "Designator": reference.strip()})

writer = csv.DictWriter(sys.stdout, fields, extrasaction="ignore", lineterminator="\n")
writer.writeheader()
writer.writerows(sorted(rows, key=reference_key))
