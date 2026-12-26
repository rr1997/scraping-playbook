#!/usr/bin/env python3
"""Rebuild the README images: docs/diagrams/*.d2 -> docs/images/<name>.svg and <name>.png.

    python3 docs/build_images.py

Needs d2 (brew install d2) and Google Chrome (for the PNG copies).
"""
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
DIAGRAMS = REPO / "docs" / "diagrams"
IMAGES = REPO / "docs" / "images"
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
D2 = shutil.which("d2") or "/opt/homebrew/bin/d2"


def svg_size(svg):
    m = re.search(r'viewBox="[-\d.]+ [-\d.]+ ([\d.]+) ([\d.]+)"', svg)
    return (float(m.group(1)), float(m.group(2))) if m else (1200.0, 800.0)


def png_from_svg(svg_path, png_path):
    """Screenshot the SVG in headless Chrome as an <img>, the way GitHub shows it; about 2000 px wide at most."""
    w, h = svg_size(svg_path.read_text())
    scale = max(1.0, min(2.0, 2000 / w))
    with tempfile.TemporaryDirectory() as tmp:
        page = Path(tmp) / "img.html"
        page.write_text(f'<html><body style="margin:0;background:#fff"><img src="{svg_path.as_uri()}" '
                        f'style="display:block;width:{w:.0f}px;height:{h:.0f}px"></body></html>')
        subprocess.run([CHROME, "--headless=new", "--disable-gpu", "--hide-scrollbars", f"--user-data-dir={tmp}/u",
                        f"--force-device-scale-factor={scale:.2f}", f"--window-size={w:.0f},{h:.0f}",
                        f"--screenshot={png_path}", page.as_uri()], check=True, capture_output=True, timeout=120)


def main():
    IMAGES.mkdir(parents=True, exist_ok=True)
    for src in sorted(DIAGRAMS.glob("*.d2")):
        if src.name.startswith("_"):
            continue
        svg = IMAGES / f"{src.stem}.svg"
        subprocess.run([D2, "--layout=elk", "--pad=24", str(src), str(svg)], check=True, capture_output=True,
                       cwd=DIAGRAMS)
        png_from_svg(svg, IMAGES / f"{src.stem}.png")
        w, h = svg_size(svg.read_text())
        print(f"  {svg.relative_to(REPO)} + .png  ({w:.0f} x {h:.0f})")


if __name__ == "__main__":
    main()
