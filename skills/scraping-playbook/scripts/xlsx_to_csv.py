#!/usr/bin/env python3
"""Turn an .xlsx sheet into CSV with the standard library (an xlsx file is a zip of XML). Public registers and
government lists are often published as xlsx.

  python3 xlsx_to_csv.py register.xlsx --out register.csv
  python3 xlsx_to_csv.py register.xlsx --sheet 2 --drop-cols "Mobile no." --out register.csv
  python3 xlsx_to_csv.py register.xlsx --list            # sheet names

--drop-cols removes columns you should not keep (for example personal mobile numbers when you only need the
published company email). Dates stay as Excel serial numbers (days since 1899-12-30).
"""
from __future__ import annotations

import argparse
import csv
import re
import sys
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path

NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
      "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
      "rel": "http://schemas.openxmlformats.org/package/2006/relationships"}


def col_index(ref):
    letters = re.match(r"[A-Z]+", ref).group()
    n = 0
    for ch in letters:
        n = n * 26 + ord(ch) - 64
    return n - 1


def sheets(z):
    wb = ET.fromstring(z.read("xl/workbook.xml"))
    rels = ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))
    target = {r.get("Id"): r.get("Target") for r in rels.findall("rel:Relationship", NS)}
    out = []
    for s in wb.findall("m:sheets/m:sheet", NS):
        t = target[s.get(f"{{{NS['r']}}}id")].lstrip("/")
        out.append((s.get("name"), t if t.startswith("xl/") else "xl/" + t))
    return out


def shared_strings(z):
    if "xl/sharedStrings.xml" not in z.namelist():
        return []
    root = ET.fromstring(z.read("xl/sharedStrings.xml"))
    return ["".join(t.text or "" for t in si.iter(f"{{{NS['m']}}}t")) for si in root.findall("m:si", NS)]


def read_rows(z, path, strings):
    root = ET.fromstring(z.read(path))
    rows = []
    for row in root.iter(f"{{{NS['m']}}}row"):
        cells = {}
        for c in row.findall("m:c", NS):
            t, v = c.get("t"), c.find("m:v", NS)
            if t == "s" and v is not None:
                val = strings[int(v.text)]
            elif t == "inlineStr":
                val = "".join(x.text or "" for x in c.iter(f"{{{NS['m']}}}t"))
            elif t == "b" and v is not None:
                val = "TRUE" if v.text == "1" else "FALSE"
            else:
                val = v.text if v is not None and v.text is not None else ""
                if re.fullmatch(r"-?\d+\.0", val):
                    val = val[:-2]
            ref = c.get("r")
            cells[col_index(ref) if ref else len(cells)] = val.strip()
        if cells:
            rows.append([cells.get(i, "") for i in range(max(cells) + 1)])
    return rows


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0], formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("xlsx")
    ap.add_argument("--sheet", default="1", help="sheet name or 1-based number (default 1)")
    ap.add_argument("--drop-cols", default="", help="comma-separated header names to leave out")
    ap.add_argument("--skip-rows", type=int, default=0, help="rows above the header to skip")
    ap.add_argument("--list", action="store_true", help="print the sheet names and stop")
    ap.add_argument("--out", help="CSV path (default: stdout)")
    a = ap.parse_args(argv)
    with zipfile.ZipFile(a.xlsx) as z:
        all_sheets = sheets(z)
        if a.list:
            for i, (name, _) in enumerate(all_sheets, 1):
                print(f"{i}\t{name}")
            return 0
        pick = [s for s in all_sheets if s[0] == a.sheet]
        if not pick and a.sheet.isdigit() and 1 <= int(a.sheet) <= len(all_sheets):
            pick = [all_sheets[int(a.sheet) - 1]]
        if not pick:
            print(f"no sheet {a.sheet!r}; sheets: {[s[0] for s in all_sheets]}", file=sys.stderr)
            return 1
        rows = read_rows(z, pick[0][1], shared_strings(z))[a.skip_rows:]
    if not rows:
        print("empty sheet", file=sys.stderr)
        return 1
    width = max(len(r) for r in rows)
    rows = [r + [""] * (width - len(r)) for r in rows]
    drop = {d.strip().lower() for d in a.drop_cols.split(",") if d.strip()}
    keep = [i for i, h in enumerate(rows[0]) if h.strip().lower() not in drop]
    missing = drop - {h.strip().lower() for h in rows[0]}
    if missing:
        print(f"warning: no column named {sorted(missing)}", file=sys.stderr)
    out = open(a.out, "w", newline="", encoding="utf-8") if a.out else sys.stdout
    w = csv.writer(out)
    for r in rows:
        if any(r[i] for i in keep):
            w.writerow([r[i] for i in keep])
    if a.out:
        out.close()
        print(f"{len(rows) - 1} data rows, {len(keep)} columns -> {a.out}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
