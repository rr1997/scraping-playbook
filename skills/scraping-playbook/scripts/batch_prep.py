#!/usr/bin/env python3
"""Clean scraped items and split them into batch files for extraction by parallel agents (one agent per batch).

  python3 batch_prep.py posts.jsonl --text content --id id --keep title,date,url --min-chars 200 \
      --require "interview|onsite|round" --out-dir work

Writes work/batch_01.jsonl, batch_02.jsonl, ... (one JSON object per line: id, the --keep fields, text) and
work/prep_summary.json. Old batch files with the same prefix are removed first, so re-runs never mix.

Cleaning: long fenced code blocks are cut to their first lines, markdown images are dropped, HTML tags are removed
with --strip-html, whitespace is collapsed and each text is capped (--cap). A batch holds about --batch-chars
characters (default 110,000: one agent can read the whole file carefully).
"""
from __future__ import annotations

import argparse
import html
import json
import re
import sys
from pathlib import Path

FENCE = re.compile(r"```.*?```", re.S)
IMAGE = re.compile(r"!\[[^\]]*\]\([^)]*\)")
TAG = re.compile(r"<[^>]+>")


def load(path: Path):
    text = path.read_text(encoding="utf-8")
    if path.suffix.lower() != ".jsonl":
        try:
            data = json.loads(text)
            return data if isinstance(data, list) else (data.get("items") or data.get("rows") or [data])
        except ValueError:
            pass  # not one JSON document: read it as JSON Lines
    return [json.loads(ln) for ln in text.splitlines() if ln.strip()]


def clean(text: str, cap: int, code_lines: int, strip_html: bool) -> str:
    def trim(m):
        lines = m.group(0).splitlines()
        if len(lines) <= code_lines:
            return m.group(0)
        return "\n".join(lines[: code_lines - 2] + ["... [code truncated]", "```"])

    text = FENCE.sub(trim, text or "")
    text = IMAGE.sub("", text)
    if strip_html:
        text = html.unescape(TAG.sub(" ", text))
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n", text).strip()
    return text[:cap] + (" ... [truncated]" if len(text) > cap else "")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0], formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("input", help=".json (list) or .jsonl")
    ap.add_argument("--text", default="content", help="field with the text (default content)")
    ap.add_argument("--id", default="id", help="field with a unique id (default id)")
    ap.add_argument("--keep", default="title,date", help="comma-separated fields copied into each batch row")
    ap.add_argument("--min-chars", type=int, default=0, help="drop items whose cleaned text is shorter")
    ap.add_argument("--cap", type=int, default=7000, help="max characters of text per item (default 7000)")
    ap.add_argument("--code-lines", type=int, default=30, help="longer code blocks are cut (default 30 lines)")
    ap.add_argument("--strip-html", action="store_true", help="remove HTML tags from the text")
    ap.add_argument("--require", help="keep only items whose title or text matches this regex (case-insensitive)")
    ap.add_argument("--sort", help="sort by this field, newest/largest first (e.g. date)")
    ap.add_argument("--batch-chars", type=int, default=110_000, help="characters per batch (default 110,000)")
    ap.add_argument("--prefix", default="batch_", help="batch file prefix (default batch_)")
    ap.add_argument("--out-dir", default="work")
    a = ap.parse_args(argv)

    items = load(Path(a.input))
    keep = [k.strip() for k in a.keep.split(",") if k.strip()]
    rx = re.compile(a.require, re.I) if a.require else None
    rows, seen = [], set()
    stats = {"input": len(items), "no_id": 0, "duplicates": 0, "no_text": 0, "too_short": 0, "filtered_out": 0}
    for it in items:
        key = it.get(a.id)
        if key is None:
            stats["no_id"] += 1
            continue
        if key in seen:
            stats["duplicates"] += 1
            continue
        seen.add(key)
        raw = it.get(a.text)
        if not raw:
            stats["no_text"] += 1
            continue
        text = clean(str(raw), a.cap, a.code_lines, a.strip_html)
        if len(text) < a.min_chars:
            stats["too_short"] += 1
            continue
        if rx and not (rx.search(text) or rx.search(str(it.get("title") or ""))):
            stats["filtered_out"] += 1
            continue
        rows.append({"id": key, **{k: it.get(k) for k in keep if k != "id"}, "text": text})
    if a.sort:
        rows.sort(key=lambda r: (r.get(a.sort) is not None, r.get(a.sort)), reverse=True)

    out = Path(a.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    for f in out.glob(f"{a.prefix}*.jsonl"):
        f.unlink()
    batches, cur, size = [], [], 0
    for r in rows:
        n = len(r["text"]) + sum(len(str(r.get(k) or "")) for k in keep) + 150
        if cur and size + n > a.batch_chars:
            batches.append(cur)
            cur, size = [], 0
        cur.append(r)
        size += n
    if cur:
        batches.append(cur)
    width = max(2, len(str(len(batches))))
    files = []
    for i, b in enumerate(batches, 1):
        f = out / f"{a.prefix}{i:0{width}d}.jsonl"
        with open(f, "w", encoding="utf-8") as fh:
            for r in b:
                fh.write(json.dumps(r, ensure_ascii=False) + "\n")
        files.append({"file": f.name, "items": len(b), "chars": sum(len(r["text"]) for r in b)})
    summary = {**stats, "kept": len(rows), "batches": len(batches), "chars": sum(len(r["text"]) for r in rows),
               "files": files}
    (out / "prep_summary.json").write_text(json.dumps(summary, indent=1))
    print(json.dumps({k: v for k, v in summary.items() if k != "files"}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
