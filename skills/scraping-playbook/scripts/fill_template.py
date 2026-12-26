#!/usr/bin/env python3
"""Fill a browser script's __ARGS__ (or any __NAME__) placeholder with JSON, so it can be pasted into the Chrome
DevTools MCP tool evaluate_script, or run by chrome_extract.mjs.

  python3 fill_template.py browser/gmail_search.js --args '{"queries": {"a": "from:acme.in"}, "maxPages": 3}'
  python3 fill_template.py browser/gmail_search.js --set queries=@queries.json --set maxPages=5 --out /tmp/search.js
  python3 fill_template.py browser/gmail_threads.js --set ids=@ids.json --set account=0 --chunk ids=300 \
      --set saveAs=threads_{n}.json --out-dir /tmp/threads/   # threads_01.js, threads_02.js ... ({n} = chunk number)

--set key=value merges into the __ARGS__ object (value: JSON, or @file.json, or plain text). Other placeholders
can be filled with --raw NAME=JSON. The result is checked: no placeholder may remain, and `node --check` must
accept it when Node is installed. Keep filled scripts under ~60 KB; split big id lists with --chunk.
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

PLACEHOLDER = re.compile(r"__([A-Z][A-Z0-9_]*)__")


def parse_value(v: str):
    if v.startswith("@"):
        return json.loads(Path(v[1:]).read_text(encoding="utf-8"))
    try:
        return json.loads(v)
    except ValueError:
        return v


def strip_header(code: str) -> str:
    """Drop the leading // comment block: the pasted function stays short."""
    lines = code.splitlines()
    i = 0
    while i < len(lines) and (not lines[i].strip() or lines[i].lstrip().startswith("//")):
        i += 1
    return "\n".join(lines[i:]).strip() + "\n"


def fill(template: str, args: dict | None, raw: dict, keep_comments: bool = False) -> str:
    out = template if keep_comments else strip_header(template)
    if args is not None:
        out = out.replace("__ARGS__", json.dumps(args, ensure_ascii=False, separators=(",", ":")))
    for name, value in raw.items():
        out = out.replace(f"__{name}__", json.dumps(value, ensure_ascii=False, separators=(",", ":")))
    left = sorted(set(PLACEHOLDER.findall(out)))
    if left:
        raise ValueError(f"placeholders left unfilled: {left}")
    return out


def node_check(code: str):
    if not shutil.which("node"):
        return None
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as f:
        f.write(code)
        path = f.name
    try:
        r = subprocess.run(["node", "--check", path], capture_output=True, text=True, timeout=30)
        return None if r.returncode == 0 else r.stderr.strip()
    finally:
        Path(path).unlink(missing_ok=True)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0], formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("template")
    ap.add_argument("--args", help="the whole __ARGS__ object as JSON (or @file.json)")
    ap.add_argument("--set", action="append", default=[], help="key=value merged into __ARGS__ (repeatable)")
    ap.add_argument("--raw", action="append", default=[], help="NAME=JSON for another __NAME__ placeholder")
    ap.add_argument("--chunk", help="key=N: split the list at args[key] into files of N items")
    ap.add_argument("--out", help="output file (default: stdout)")
    ap.add_argument("--out-dir", help="with --chunk: folder for the numbered files")
    ap.add_argument("--keep-comments", action="store_true", help="keep the explanatory header comments")
    a = ap.parse_args(argv)

    template = Path(a.template).read_text(encoding="utf-8")
    uses_args = "__ARGS__" in template
    args = parse_value(a.args) if a.args else ({} if uses_args else None)
    for s in a.set:
        if "=" not in s:
            ap.error(f"--set {s!r} must be key=value")
        k, v = s.split("=", 1)
        args[k.strip()] = parse_value(v)
    raw = {}
    for s in a.raw:
        k, v = s.split("=", 1)
        raw[k.strip()] = parse_value(v)

    jobs = [(a.out, args)]
    if a.chunk:
        key, n = a.chunk.split("=", 1)
        items, n = args.get(key) or [], int(n)
        folder = Path(a.out_dir or ".")
        folder.mkdir(parents=True, exist_ok=True)
        stem = Path(a.template).stem
        parts = [items[i:i + n] for i in range(0, len(items), n)] or [[]]
        width = max(2, len(str(len(parts))))

        def numbered(value, i):  # "threads_{n}.json" -> "threads_01.json" in chunk 1
            return value.replace("{n}", f"{i:0{width}d}") if isinstance(value, str) else value

        jobs = [(folder / f"{stem}_{i:0{width}d}.js", {**{k: numbered(v, i) for k, v in args.items()}, key: part})
                for i, part in enumerate(parts, 1)]
    for out, job_args in jobs:
        code = fill(template, job_args, raw, a.keep_comments)
        err = node_check(code)
        if err:
            print(f"node --check failed for {out or 'output'}:\n{err}", file=sys.stderr)
            return 1
        if len(code) > 60_000:
            print(f"warning: {out or 'output'} is {len(code) // 1000} KB; smaller pieces are safer (--chunk)",
                  file=sys.stderr)
        if out:
            Path(out).write_text(code, encoding="utf-8")
            print(f"{out}  ({len(code):,} chars)", file=sys.stderr)
        else:
            sys.stdout.write(code)
    return 0


if __name__ == "__main__":
    sys.exit(main())
