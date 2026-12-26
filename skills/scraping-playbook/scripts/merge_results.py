#!/usr/bin/env python3
"""Merge what the extraction agents wrote, check nothing was skipped, and group duplicates.

Contract (see references/extraction-agents.md): for every work/batch_NN.jsonl an agent writes
work/result_NN.json, a JSON list with one entry per input row: {"id": <row id>, "items": [ {...}, ... ]}
(an empty list when the row has nothing). This script then:

  1. reports batches with no result file and rows the agent never answered (it skipped them),
  2. flattens every item and copies source fields from the batch row onto it (--carry),
  3. groups items by a normalised key (--key) and counts them, most common first.

  python3 merge_results.py work --key topic --carry date,title,url --count-by company --require topic,q \
      --stopwords "design,a,an,the,system" --out merged

Writes merged_flat.json and merged_groups.json. Exit code 1 if results are missing (use --allow-missing to accept).
"""
from __future__ import annotations

import argparse
import collections
import json
import re
import sys
from pathlib import Path


def norm_key(value, stopwords):
    k = re.sub(r"\(.*?\)", " ", str(value or "").lower())
    words = [w for w in re.split(r"[^a-z0-9+#]+", k) if w and w not in stopwords]
    return " ".join(words)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0], formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("work", help="folder with batch_*.jsonl and result_*.json")
    ap.add_argument("--prefix", default="batch_", help="batch file prefix (default batch_)")
    ap.add_argument("--result-prefix", default="result_", help="result file prefix (default result_)")
    ap.add_argument("--items-key", default="items", help="list key inside each result entry (default items)")
    ap.add_argument("--key", help="item field to group by (e.g. topic); omit to skip grouping")
    ap.add_argument("--stopwords", default="", help="comma-separated words ignored when comparing keys")
    ap.add_argument("--carry", default="", help="batch-row fields copied onto each item (e.g. date,title,url)")
    ap.add_argument("--count-by", default="", help="comma-separated item fields to count inside each group")
    ap.add_argument("--require", default="", help="comma-separated fields every item must have")
    ap.add_argument("--samples", type=int, default=5, help="sample items kept per group (default 5)")
    ap.add_argument("--allow-missing", action="store_true")
    ap.add_argument("--out", default="merged", help="output prefix (default merged)")
    a = ap.parse_args(argv)

    work = Path(a.work)
    carry = [c for c in a.carry.split(",") if c]
    count_by = [c for c in a.count_by.split(",") if c]
    required = [c for c in a.require.split(",") if c]
    stop = {w.strip().lower() for w in a.stopwords.split(",") if w.strip()}

    missing_files, unanswered, unknown_ids, invalid = [], {}, {}, []
    flat = []
    batches = sorted(work.glob(f"{a.prefix}*.jsonl"))
    if not batches:
        print(f"no {a.prefix}*.jsonl files in {work}", file=sys.stderr)
        return 1
    for bf in batches:
        tag = bf.stem[len(a.prefix):]
        rows = {}
        for ln in bf.read_text(encoding="utf-8").splitlines():
            if ln.strip():
                r = json.loads(ln)
                rows[r["id"]] = r
        rf = work / f"{a.result_prefix}{tag}.json"
        if not rf.exists():
            missing_files.append(rf.name)
            continue
        try:
            results = json.loads(rf.read_text(encoding="utf-8"))
        except ValueError as e:
            invalid.append(f"{rf.name}: not valid JSON ({e})")
            continue
        if isinstance(results, dict):
            results = results.get("results") or [results]
        answered = set()
        for entry in results:
            rid = entry.get("id")
            if rid not in rows and str(rid) in {str(k) for k in rows}:
                rid = next(k for k in rows if str(k) == str(rid))  # "123" vs 123
            if rid not in rows:
                unknown_ids.setdefault(rf.name, []).append(rid)
                continue
            answered.add(rid)
            for it in entry.get(a.items_key) or []:
                if not isinstance(it, dict):
                    invalid.append(f"{rf.name} id {rid}: item is not an object")
                    continue
                lacking = [f for f in required if it.get(f) in (None, "", [])]
                if lacking:
                    invalid.append(f"{rf.name} id {rid}: missing {lacking}")
                    continue
                src = rows[rid]
                flat.append({**it, "source_id": rid, **{c: src.get(c) for c in carry}, "batch": tag})
        skipped = [k for k in rows if k not in answered]
        if skipped:
            unanswered[rf.name] = skipped

    groups = []
    if a.key:
        spellings = collections.defaultdict(collections.Counter)
        buckets = collections.defaultdict(list)
        for it in flat:
            k = norm_key(it.get(a.key), stop)
            if not k:
                continue
            spellings[k][str(it.get(a.key)).strip()] += 1
            buckets[k].append(it)
        for k, items in buckets.items():
            g = {"key": k, "name": spellings[k].most_common(1)[0][0], "count": len(items),
                 "sources": sorted({str(i["source_id"]) for i in items})}
            dates = [i.get("date") for i in items if i.get("date")]
            if dates:
                g["latest"] = max(dates)
            for c in count_by:
                g[f"by_{c}"] = dict(collections.Counter(str(i.get(c)) for i in items if i.get(c)).most_common())
            g["samples"] = items[: a.samples]
            groups.append(g)
        groups.sort(key=lambda g: (-g["count"], g["name"]))

    Path(f"{a.out}_flat.json").write_text(json.dumps(flat, indent=1, ensure_ascii=False), encoding="utf-8")
    if a.key:
        Path(f"{a.out}_groups.json").write_text(json.dumps(groups, indent=1, ensure_ascii=False), encoding="utf-8")
    report = {"batches": len(batches), "missing_result_files": missing_files,
              "rows_not_answered": {k: len(v) for k, v in unanswered.items()},
              "unknown_ids": {k: v[:10] for k, v in unknown_ids.items()}, "invalid": invalid[:20],
              "items": len(flat), "groups": len(groups) if a.key else None}
    print(json.dumps(report, indent=1))
    for g in groups[:15]:
        print(f"  {g['count']:>4}x  {g['name'][:70]}", file=sys.stderr)
    if (missing_files or invalid) and not a.allow_missing:
        print("Some results are missing or invalid: re-run those agents (or --allow-missing).", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
