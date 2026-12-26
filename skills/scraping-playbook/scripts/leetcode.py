#!/usr/bin/env python3
"""LeetCode public data from the terminal, no login: Discuss posts, the problem list, company lists and ratings.

  python3 leetcode.py discuss --tag google --keywords "L4" --keywords "onsite" --since 2026-09-01 --content --out posts.jsonl
  python3 leetcode.py post 8661839                     # one post's markdown
  python3 leetcode.py check-tag facebook               # does this tag really filter? (wrong tags are silently ignored)
  python3 leetcode.py problems --out problems.json     # every problem: id, slug, title, difficulty, acceptance, tags
  python3 leetcode.py company Google --period six-months --out google_6m.csv   # public company-wise lists (GitHub)
  python3 leetcode.py company --list                   # which companies have lists (set GITHUB_TOKEN to
                                                       # raise GitHub's API rate limit; it is sent only there)
  python3 leetcode.py ratings --out ratings.json       # contest difficulty ratings (zerotrac, GitHub)
  python3 leetcode.py neetcode --out neetcode.json     # pattern labels, NeetCode 150, Blind 75 (GitHub)

Things that bite (all checked live, Dec 2026):
- A tag LeetCode does not know is ignored and you get ALL posts. Meta is "facebook", Walmart is "walmart-labs".
  Run check-tag first; `discuss` refuses unknown tags unless --no-check-tag.
- One query never returns more than 3,000 posts. To go further back, split it: one tag or keyword per query.
- The problem list returns at most 100 problems per request.

Standard library only. Polite by default: list pages one at a time with a pause, post bodies at most 3 in parallel,
backoff on 429 and 5xx. `discuss` output is resumable: re-run the same command and it only fetches what is missing.
"""
from __future__ import annotations

import argparse
import collections
import csv
import difflib
import io
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

GRAPHQL = os.environ.get("LEETCODE_GRAPHQL_URL", "https://leetcode.com/graphql/")
GITHUB_RAW = os.environ.get("GITHUB_RAW_BASE", "https://raw.githubusercontent.com")
GITHUB_API = os.environ.get("GITHUB_API_BASE", "https://api.github.com")
BACKOFF = float(os.environ.get("SCRAPE_BACKOFF", "3"))  # seconds; tests set it near zero
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/142.0 Safari/537.36")
COMPANY_REPO = "liquidslr/leetcode-company-wise-problems"
RATINGS_REPO = "zerotrac/leetcode_problem_rating"
NEETCODE_REPO = "neetcode-gh/leetcode"
PERIODS = {"thirty-days": "1. Thirty Days.csv", "three-months": "2. Three Months.csv",
           "six-months": "3. Six Months.csv", "more-than-six-months": "4. More Than Six Months.csv",
           "all": "5. All.csv"}
RESULT_CAP = 3000
PAGE = 50
KNOWN_TAGS = {"meta": "facebook", "walmart": "walmart-labs"}  # checked live: the left names do not filter

LIST_Q = """query discussPostItems($orderBy: ArticleOrderByEnum, $keywords: [String]!, $tagSlugs: [String!],
  $skip: Int, $first: Int) { ugcArticleDiscussionArticles(orderBy: $orderBy, keywords: $keywords,
  tagSlugs: $tagSlugs, skip: $skip, first: $first) { totalNum pageInfo { hasNextPage } edges { node {
  title topicId slug createdAt hitCount tags { slug } } } } }"""
DETAIL_Q = "query discussPostDetail($topicId: ID!) { ugcArticleDiscussionArticle(topicId: $topicId) { content } }"
PROBLEMS_Q = """query problemsetQuestionList($categorySlug: String, $limit: Int, $skip: Int,
  $filters: QuestionListFilterInput) { problemsetQuestionList: questionList(categorySlug: $categorySlug,
  limit: $limit, skip: $skip, filters: $filters) { total: totalNum questions: data { questionFrontendId
  titleSlug title difficulty acRate paidOnly: isPaidOnly topicTags { slug } } } }"""


def log(*a):
    print(*a, file=sys.stderr, flush=True)


def http(url, data=None, headers=None, tries=6, timeout=30):
    """GET (or POST when data is given) with retries on 429/5xx and network errors."""
    h = {"user-agent": UA, **(headers or {})}
    last = None
    for attempt in range(tries):
        try:
            req = urllib.request.Request(url, data=data, headers=h, method="POST" if data is not None else "GET")
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code not in (429, 500, 502, 503, 504) or attempt == tries - 1:
                raise
            last = e
            ra = e.headers.get("Retry-After") if e.headers else None
            wait = min(float(ra), 120.0) if ra and ra.replace(".", "", 1).isdigit() else BACKOFF * (attempt + 1)
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            if attempt == tries - 1:
                raise
            last, wait = e, BACKOFF * (attempt + 1)
        log(f"  {last}: retrying in {wait:.0f}s")
        time.sleep(wait)
    raise RuntimeError(f"gave up on {url}: {last}")


def gql(query, variables, op):
    body = json.dumps({"query": query, "variables": variables, "operationName": op}).encode()
    j = json.loads(http(GRAPHQL, body, {"content-type": "application/json", "referer": "https://leetcode.com/discuss/"}))
    if j.get("errors"):
        raise RuntimeError(f"LeetCode GraphQL error: {str(j['errors'])[:300]}")
    return j["data"]


def discuss_page(keywords, tag, skip, first=PAGE):
    v = {"orderBy": "MOST_RECENT", "keywords": [keywords or ""], "tagSlugs": [tag] if tag else [], "skip": skip,
         "first": first}
    return gql(LIST_Q, v, "discussPostItems")["ugcArticleDiscussionArticles"]


def post_content(topic_id):
    a = gql(DETAIL_Q, {"topicId": str(topic_id)}, "discussPostDetail")["ugcArticleDiscussionArticle"]
    return a["content"] if a else None


def post_url(pid, slug):
    return f"https://leetcode.com/discuss/post/{pid}/{slug}/" if slug else f"https://leetcode.com/discuss/post/{pid}/"


def tag_check(tag):
    """Does LeetCode filter by this tag? An unknown tag is ignored and every post comes back."""
    d = discuss_page("", tag, 0, 30)
    edges = d.get("edges") or []
    carrying = sum(1 for e in edges if tag in [t["slug"] for t in e["node"].get("tags") or []])
    ok = bool(edges) and carrying >= 0.8 * len(edges)
    res = {"tag": tag, "filters": ok, "sampled": len(edges), "carrying_tag": carrying, "total": d.get("totalNum")}
    if not ok:
        hits = discuss_page(tag.replace("-", " "), None, 0, PAGE)
        seen = collections.Counter(t["slug"] for e in hits.get("edges") or [] for t in e["node"].get("tags") or [])
        low = tag.lower()
        guesses = [KNOWN_TAGS[low]] if low in KNOWN_TAGS else []
        guesses += [s for s, _ in seen.most_common() if (low in s or s in low) and s not in guesses]
        guesses += [s for s in difflib.get_close_matches(low, list(seen), n=5, cutoff=0.6) if s not in guesses]
        res["hint"] = ("LeetCode ignored this tag and returned unfiltered posts. Use the slug LeetCode shows on "
                       "posts (Meta is 'facebook', Walmart is 'walmart-labs'). Check a guess with check-tag.")
        res["guesses"] = guesses[:6]
    return res


def search(keywords, tag, since, until, max_pages, delay):
    """One query, newest first, until a whole page is older than `since` (or the end, or max_pages)."""
    label = f"keywords={keywords!r} tag={tag or '-'}"
    found, total, saw_old, reason, pages = {}, None, False, "max-pages", 0
    for i in range(max_pages):
        d = discuss_page(keywords, tag, i * PAGE)
        pages += 1
        total = d.get("totalNum")
        edges = d.get("edges") or []
        old = 0
        for e in edges:
            n = e["node"]
            day = n["createdAt"][:10]
            if since and day < since:
                old += 1
                continue
            if until and day > until:
                continue
            pid = int(n["topicId"])
            found[pid] = {"id": pid, "title": (n.get("title") or "").strip(), "date": day,
                          "created_at": n["createdAt"], "hits": n.get("hitCount"),
                          "tags": [t["slug"] for t in n.get("tags") or []],
                          "url": post_url(pid, n.get("slug")), "queries": [label]}
        saw_old = saw_old or old > 0
        if not edges or not d.get("pageInfo", {}).get("hasNextPage"):
            reason = "end"
            break
        if old == len(edges):
            reason = "since"
            break
        time.sleep(delay)
    complete = saw_old or (reason == "end" and (total or 0) < RESULT_CAP)
    info = {"query": label, "total": total, "pages": pages, "found": len(found), "complete": complete,
            "stopped": reason}
    if not complete:
        info["warning"] = ("raise --max-pages" if reason == "max-pages" else
                           f"LeetCode stops at {RESULT_CAP} results: older posts need narrower queries "
                           "(one tag or keyword per query)")
    return found, info


def load_jsonl(path: Path):
    rows = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                r = json.loads(line)
                rows[r["id"]] = r
    return rows


def save_jsonl(path: Path, rows):
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        for r in sorted(rows.values(), key=lambda r: r.get("created_at", ""), reverse=True):
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    os.replace(tmp, path)


def fetch_contents(rows, out, workers, every=50):
    todo = [r for r in rows.values() if r.get("content") is None]
    if not todo:
        return 0, 0

    def one(r):
        time.sleep(0.15)
        try:
            return r["id"], post_content(r["id"]), None
        except Exception as e:  # noqa: BLE001 - keep going, record the failure, retry on the next run
            return r["id"], None, str(e)[:200]

    done = errors = 0
    with ThreadPoolExecutor(max_workers=max(1, min(workers, 3))) as ex:
        for pid, text, err in ex.map(one, todo):
            r = rows[pid]
            if err:
                r["error"], errors = err, errors + 1
            else:
                r.pop("error", None)
                r["content"] = text if text is not None else ""
                if text is None:
                    r["missing"] = True  # deleted or hidden post
            done += 1
            if done % every == 0:
                save_jsonl(out, rows)
                log(f"  post bodies {done}/{len(todo)}")
    save_jsonl(out, rows)
    return done - errors, errors


def cmd_discuss(a):
    tags = a.tag or [None]
    if not a.no_check_tag:
        for t in [t for t in tags if t]:
            chk = tag_check(t)
            if not chk["filters"]:
                log(json.dumps(chk, indent=1))
                log(f"Stopping: tag {t!r} does not filter. Fix it, or pass --no-check-tag if you really mean it.")
                return 2
            time.sleep(a.delay)
    out = Path(a.out)
    rows = load_jsonl(out)
    before = len(rows)
    title_rx = re.compile(a.title_regex, re.I) if a.title_regex else None
    infos = []
    for kw in a.keywords or [""]:
        for tag in tags:
            found, info = search(kw, tag, a.since, a.until, a.max_pages, a.delay)
            kept = 0
            for pid, r in found.items():
                if title_rx and not title_rx.search(r["title"]):
                    continue
                kept += 1
                if pid in rows:
                    rows[pid]["queries"] = sorted(set(rows[pid].get("queries", [])) | set(r["queries"]))
                else:
                    rows[pid] = r
            info["kept"] = kept
            infos.append(info)
            log(f"  {info['query']}: {info['found']} found, {kept} kept, {info['pages']} pages"
                + (f"  WARNING: {info['warning']}" if info.get("warning") else ""))
            time.sleep(a.delay)
    save_jsonl(out, rows)
    got = errs = 0
    if a.content:
        got, errs = fetch_contents(rows, out, a.workers)
    summary = {"out": str(out), "posts": len(rows), "new": len(rows) - before, "bodies_fetched": got,
               "body_errors": errs, "incomplete_queries": [i for i in infos if not i["complete"]]}
    print(json.dumps(summary, indent=1))
    return 0


def cmd_post(a):
    text = post_content(a.id)
    if text is None:
        log(f"post {a.id} not found")
        return 1
    print(text)
    return 0


def cmd_check_tag(a):
    res = tag_check(a.tag)
    print(json.dumps(res, indent=1))
    return 0 if res["filters"] else 1


def write_rows(path, rows, columns=None):
    p = Path(path)
    if p.suffix.lower() == ".csv":
        cols = columns or (list(rows[0].keys()) if rows else [])
        with open(p, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
            w.writeheader()
            for r in rows:
                w.writerow({k: "; ".join(v) if isinstance(v, list) else v for k, v in r.items()})
    else:
        p.write_text(json.dumps(rows, indent=1, ensure_ascii=False), encoding="utf-8")


def cmd_problems(a):
    out, skip, total = [], 0, None
    while total is None or skip < total:
        d = gql(PROBLEMS_Q, {"categorySlug": "", "limit": 100, "skip": skip, "filters": {}},
                "problemsetQuestionList")["problemsetQuestionList"]
        total = d["total"]
        qs = d["questions"] or []
        if not qs:
            break
        for q in qs:
            fid = q["questionFrontendId"]
            out.append({"id": int(fid) if fid.isdigit() else fid, "slug": q["titleSlug"], "title": q["title"],
                        "difficulty": q["difficulty"], "acceptance": round(q["acRate"], 2),
                        "paid_only": q["paidOnly"], "tags": [t["slug"] for t in q["topicTags"] or []],
                        "url": f"https://leetcode.com/problems/{q['titleSlug']}/"})
        skip += len(qs)
        log(f"  problems {skip}/{total}")
        time.sleep(a.delay)
    write_rows(a.out, out)
    print(json.dumps({"out": a.out, "problems": len(out), "total_reported": total}))
    return 0


def company_names():
    url = f"{GITHUB_API}/repos/{COMPANY_REPO}/contents/"
    headers = {"accept": "application/vnd.github+json"}
    if os.environ.get("GITHUB_TOKEN"):
        headers["authorization"] = f"Bearer {os.environ['GITHUB_TOKEN']}"
    items = json.loads(http(url, headers=headers))
    return sorted(i["name"] for i in items if i.get("type") == "dir" and not i["name"].startswith("."))


def cmd_company(a):
    if a.list or not a.name:
        print("\n".join(company_names()))
        return 0
    path = f"{a.name}/{PERIODS[a.period]}"
    url = f"{GITHUB_RAW}/{COMPANY_REPO}/main/{urllib.parse.quote(path)}"
    try:
        text = http(url).decode("utf-8-sig")
    except urllib.error.HTTPError as e:
        if e.code != 404:
            raise
        names = company_names()
        exact = [n for n in names if n.lower() == a.name.lower()]
        if exact:
            a.name = exact[0]
            return cmd_company(a)
        log(f"No list for {a.name!r}. Close names: {difflib.get_close_matches(a.name, names, n=8, cutoff=0.5)}")
        return 1
    rows = []
    for r in csv.DictReader(io.StringIO(text)):
        link = (r.get("Link") or "").strip()
        rows.append({"title": r.get("Title", "").strip(), "difficulty": (r.get("Difficulty") or "").title(),
                     "frequency": float(r.get("Frequency") or 0), "acceptance_rate": r.get("Acceptance Rate"),
                     "url": link, "slug": link.rstrip("/").rsplit("/", 1)[-1] if link else "",
                     "topics": [t.strip() for t in (r.get("Topics") or "").split(",") if t.strip()]})
    write_rows(a.out, rows, ["title", "difficulty", "frequency", "acceptance_rate", "url", "slug", "topics"])
    print(json.dumps({"out": a.out, "company": a.name, "period": a.period, "problems": len(rows),
                      "source": f"https://github.com/{COMPANY_REPO}"}))
    return 0


def cmd_ratings(a):
    data = json.loads(http(f"{GITHUB_RAW}/{RATINGS_REPO}/main/data.json"))
    rows = [{"id": d.get("ID"), "slug": d.get("TitleSlug"), "title": d.get("Title"),
             "rating": round(float(d.get("Rating") or 0), 1), "contest": d.get("ContestID_en"),
             "index": d.get("ProblemIndex")} for d in data]
    write_rows(a.out, rows)
    print(json.dumps({"out": a.out, "rated_problems": len(rows), "source": f"https://github.com/{RATINGS_REPO}"}))
    return 0


def cmd_neetcode(a):
    data = json.loads(http(f"{GITHUB_RAW}/{NEETCODE_REPO}/main/.problemSiteData.json"))
    rows = [{"slug": (d.get("link") or "").strip("/"), "title": d.get("problem"), "pattern": d.get("pattern"),
             "difficulty": d.get("difficulty"), "neetcode150": bool(d.get("neetcode150")),
             "blind75": bool(d.get("blind75")), "video": d.get("video")} for d in data if d.get("link")]
    write_rows(a.out, rows)
    print(json.dumps({"out": a.out, "problems": len(rows), "neetcode150": sum(r["neetcode150"] for r in rows),
                      "patterns": len({r["pattern"] for r in rows}), "source": f"https://github.com/{NEETCODE_REPO}"}))
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0], formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("discuss", help="search Discuss posts (newest first) into a resumable JSONL file")
    p.add_argument("--keywords", action="append", help="search words; repeat for several queries (default: none)")
    p.add_argument("--tag", action="append", help="LeetCode tag slug, e.g. google; repeat for several queries")
    p.add_argument("--since", help="oldest day to keep, YYYY-MM-DD")
    p.add_argument("--until", help="newest day to keep, YYYY-MM-DD")
    p.add_argument("--title-regex", help="keep only posts whose title matches (case-insensitive)")
    p.add_argument("--max-pages", type=int, default=60, help="pages of 50 per query (default 60 = the 3,000 cap)")
    p.add_argument("--content", action="store_true", help="also fetch each post's markdown")
    p.add_argument("--workers", type=int, default=3, help="parallel body downloads, at most 3 (default 3)")
    p.add_argument("--delay", type=float, default=0.25, help="pause between list pages (default 0.25s)")
    p.add_argument("--no-check-tag", action="store_true", help="skip the check that each tag really filters")
    p.add_argument("--out", required=True, help="JSON Lines file; re-runs add to it")
    p.set_defaults(func=cmd_discuss)

    p = sub.add_parser("post", help="print one post's markdown")
    p.add_argument("id", type=int)
    p.set_defaults(func=cmd_post)

    p = sub.add_parser("check-tag", help="check that a tag slug really filters Discuss (exit 1 if not)")
    p.add_argument("tag")
    p.set_defaults(func=cmd_check_tag)

    p = sub.add_parser("problems", help="every problem with difficulty, acceptance, paid flag and topic tags")
    p.add_argument("--out", required=True, help=".json or .csv")
    p.add_argument("--delay", type=float, default=0.3)
    p.set_defaults(func=cmd_problems)

    p = sub.add_parser("company", help="company-wise problem lists from github.com/" + COMPANY_REPO)
    p.add_argument("name", nargs="?", help="folder name in that repo, e.g. Google")
    p.add_argument("--period", choices=list(PERIODS), default="all")
    p.add_argument("--list", action="store_true", help="list the companies")
    p.add_argument("--out", default="company.csv", help=".csv or .json (default company.csv)")
    p.set_defaults(func=cmd_company)

    p = sub.add_parser("ratings", help="contest difficulty ratings from github.com/" + RATINGS_REPO)
    p.add_argument("--out", required=True, help=".json or .csv")
    p.set_defaults(func=cmd_ratings)

    p = sub.add_parser("neetcode", help="NeetCode pattern labels, NeetCode 150 and Blind 75 from github.com/"
                       + NEETCODE_REPO)
    p.add_argument("--out", required=True, help=".json or .csv")
    p.set_defaults(func=cmd_neetcode)

    a = ap.parse_args(argv)
    if getattr(a, "since", None) and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", a.since):
        ap.error("--since must be YYYY-MM-DD")
    return a.func(a)


if __name__ == "__main__":
    sys.exit(main())
