#!/usr/bin/env python3
"""The steps between the Gmail browser scripts and contacts.py: choose the threads to read, then turn the read
threads into one row per message.

  # 1. results of browser/gmail_search.js (returned JSON or saveAs downloads), one Gmail account at a time
  python3 gmail_tools.py pick search_u0_*.json --own me@gmail.com --since 2024-01-01 --out work/u0
      -> work/u0/thread_ids.json (for gmail_threads.js) and work/u0/pick_report.json

  # 2. results of browser/gmail_threads.js
  python3 gmail_tools.py flatten threads_u0_*.json --own me@gmail.com --since 2024-01-01 --out work/messages.jsonl
      -> one JSON line per message, and work/failed_ids_u0.json for threads to read again

  # 3. contacts with their source lines
  python3 contacts.py extract work/messages.jsonl --text-field body --links-field links --id-field mid \
      --own me@gmail.com --own "+91 90000 00000" --country 91 --out work/contacts.json

pick drops a thread only when every other person in it writes from a noise domain (job boards, newsletters, course
sites; --noise-file adds more, --keep rescues one). LinkedIn is not noise: recruiters' InMails arrive from it.
It also reports searches that stopped early ("next_start": run gmail_search.js again from that page) and whether
Gmail was in "most relevant" mode.
"""
from __future__ import annotations

import argparse
import collections
import json
import re
import sys
from pathlib import Path

NOISE = set("""naukri.com indeed.com glassdoor.com instahyre.com iimjobs.com hirist.tech hirist.com foundit.in
monsterindia.com shine.com timesjobs.com apna.co unstop.com wellfound.com angel.co cutshort.io ziprecruiter.com
dice.com jobrightai.com jobscan.co techgig.com ambitionbox.com substack.com medium.com quora.com beehiiv.com
mail.beehiiv.com googlegroups.com redditmail.com coursera.org udemy.com educative.io geeksforgeeks.org leetcode.com
interviewbit.com scaler.com codechef.com codeforces.com hackerearth.com topcoder.com""".split())
MONTHS = {m: i for i, m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split(), 1)}
MON = r"(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?"
LABEL = re.compile(r"([\d,]+)\s*[–-]\s*([\d,]+)\s+of\s+([\d,]+|many)", re.I)


def iso_date(s):
    """'Mon, 1 Dec 2026, 10:30', 'Tue, Dec 3, 2024 at 2:05 PM' or '3 Dec 2024' -> '2026-12-01' ('' if unknown)."""
    s = re.sub(r"\s+", " ", str(s or "")).lower()
    y = re.search(r"\b(20\d\d)\b", s)
    m = re.search(rf"\b{MON}\s+(\d{{1,2}})\b", s) or re.search(rf"\b(\d{{1,2}})\s+{MON}", s)
    if not (y and m):
        return ""
    a, b = m.group(1), m.group(2)
    mon, day = (a, b) if a.isalpha() else (b, a)
    return f"{y.group(1)}-{MONTHS[mon[:3]]:02d}-{int(day):02d}"


def domain(addr):
    return (addr or "").lower().strip(" <>").rsplit("@", 1)[-1]


def in_set(d, domains):
    return any(d == x or d.endswith("." + x) for x in domains)


def load(path):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return data


def cmd_pick(a):
    own = {o.lower() for o in a.own}
    noise = set(NOISE)
    if a.noise_file:
        noise |= {ln.strip().lower() for ln in Path(a.noise_file).read_text().splitlines()
                  if ln.strip() and not ln.startswith("#")}
    noise -= {k.lower() for k in a.keep}
    threads, searches, accounts, relevance = {}, {}, set(), False
    for f in a.files:
        data = load(f)
        accounts.add(data.get("account"))
        relevance = relevance or bool(data.get("relevanceMode"))
        for key, res in (data.get("results") or {}).items():
            s = searches.setdefault(key, {"rows": 0, "new_threads": 0, "last_page": 0, "complete": True})
            s["rows"] += len(res.get("rows") or [])
            pages = res.get("pages") or []
            last = pages[-1] if pages else ""
            page = int((re.match(r"p(\d+)", last) or [0, 0])[1])
            if page >= s["last_page"]:  # the furthest page read decides whether the search is finished
                m = LABEL.search(last)
                more = bool(m) and (m.group(3).lower() == "many"
                                    or int(m.group(2).replace(",", "")) < int(m.group(3).replace(",", "")))
                s.update(last_page=page, complete=not more)
                s.pop("next_start", None)
                if more:
                    s["next_start"] = page + 1
            for r in res.get("rows") or []:
                th = r.get("th")
                if not th:
                    continue
                if th not in threads:
                    threads[th] = {"row": r, "searches": []}
                    s["new_threads"] += 1
                if key not in threads[th]["searches"]:
                    threads[th]["searches"].append(key)
    if len(accounts) > 1:
        print(f"these files mix Gmail accounts {sorted(map(str, accounts))}: run pick once per account",
              file=sys.stderr)
        return 1
    kept, dropped, domains = [], collections.Counter(), collections.Counter()
    for th, t in threads.items():
        r = t["row"]
        others = {domain(e) for _, e in (r.get("s") or []) if e and e.lower() not in own}
        day = iso_date(r.get("d"))
        if others and all(in_set(d, noise) for d in others):
            dropped["noise_senders"] += 1
            continue
        if a.since and day and day < a.since:
            dropped["older_than_since"] += 1
            continue
        kept.append(th)
        domains.update(others)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "thread_ids.json").write_text(json.dumps(kept))
    report = {"account": next(iter(accounts), None), "relevance_mode_seen": relevance, "threads_found": len(threads),
              "kept": len(kept), "dropped": dict(dropped),
              "incomplete": {k: v["next_start"] for k, v in searches.items() if not v["complete"]},
              "searches": searches, "top_domains": domains.most_common(30)}
    (out / "pick_report.json").write_text(json.dumps(report, indent=1))
    print(json.dumps({k: report[k] for k in ("account", "relevance_mode_seen", "threads_found", "kept", "dropped",
                                             "incomplete")}))
    if relevance:
        print("Gmail was sorting by 'most relevant', which hides matches: switch to 'Most recent' and search again.",
              file=sys.stderr)
    for k, start in report["incomplete"].items():
        print(f"search {k!r} has more pages: run gmail_search.js again with start={start}", file=sys.stderr)
    return 0


def cmd_flatten(a):
    own = {o.lower() for o in a.own}
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    seen, failed, stats = set(), collections.defaultdict(list), collections.Counter()
    with open(out, "w", encoding="utf-8") as fh:
        for f in a.files:
            data = load(f)
            for t in data if isinstance(data, list) else data.get("threads", []):
                if not t:
                    continue
                key = (t.get("a"), t.get("th"))
                if t.get("err"):
                    failed[t.get("a")].append(t.get("th"))
                    continue
                if key in seen:
                    continue
                seen.add(key)
                msgs = t.get("msgs") or []
                dates = [iso_date(m.get("d")) for m in msgs]
                if a.since and [d for d in dates if d] and max(d for d in dates if d) < a.since:
                    stats["threads_older_than_since"] += 1
                    continue
                stats["threads"] += 1
                for i, (m, day) in enumerate(zip(msgs, dates)):
                    fe = (m.get("fe") or "").strip().lower()
                    row = {"mid": f"{t.get('a')}:{t.get('th')}:{i}", "a": t.get("a"), "th": t.get("th"),
                           "subj": t.get("subj", ""), "i": i, "date": day, "date_raw": m.get("d", ""),
                           "own": fe in own, "fn": m.get("fn", ""), "fe": fe, "to": m.get("to", ""),
                           "cc": m.get("cc", ""), "rt": m.get("rt", ""), "body": m.get("body", ""),
                           "links": m.get("links") or [],
                           "gmail": f"https://mail.google.com/mail/u/{t.get('a')}/#all/{t.get('th')}"}
                    fh.write(json.dumps(row, ensure_ascii=False) + "\n")
                    stats["messages"] += 1
                    stats["own_messages"] += row["own"]
    for acct, ids in failed.items():
        retry = [i for i in dict.fromkeys(ids) if (acct, i) not in seen]
        if retry:
            (out.parent / f"failed_ids_u{acct}.json").write_text(json.dumps(retry))
            stats[f"failed_u{acct}"] = len(retry)
    print(json.dumps({"out": str(out), **stats}))
    if any(k.startswith("failed_u") for k in stats):
        print("some threads did not load: read the failed_ids_u*.json ids again a minute later", file=sys.stderr)
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0], formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("pick", help="search results -> thread ids to read, with a report")
    p.add_argument("files", nargs="+", help="gmail_search.js results (JSON), one account")
    p.add_argument("--own", action="append", default=[], help="your own address(es)")
    p.add_argument("--since", help="drop threads whose newest row date is older (YYYY-MM-DD)")
    p.add_argument("--noise-file", help="more noise domains, one per line")
    p.add_argument("--keep", action="append", default=[], help="a default noise domain to keep")
    p.add_argument("--out", required=True, help="folder for thread_ids.json and pick_report.json")
    p.set_defaults(func=cmd_pick)
    p = sub.add_parser("flatten", help="read threads -> one JSON line per message")
    p.add_argument("files", nargs="+", help="gmail_threads.js results (JSON)")
    p.add_argument("--own", action="append", default=[], help="your own address(es): their messages get own=true")
    p.add_argument("--since", help="drop threads whose newest message is older (YYYY-MM-DD)")
    p.add_argument("--out", required=True, help="messages .jsonl (failed ids go next to it)")
    p.set_defaults(func=cmd_flatten)
    a = ap.parse_args(argv)
    return a.func(a)


if __name__ == "__main__":
    sys.exit(main())
