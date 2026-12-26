#!/usr/bin/env python3
"""Polite fetching of public web pages, written as JSON Lines: robots.txt is always respected, requests to one site
are spaced out, 429/5xx are retried with backoff (Retry-After honoured), and successful pages are cached on disk so a
re-run costs nothing. Optional link following (pagination, categories), sitemap seeding, and extraction of text,
links, tables, meta tags and CSS-selector items.

  # one page, repeated items (each book on a category page)
  python3 polite_fetch.py https://books.toscrape.com/catalogue/category/books/travel_2/index.html \
      --item "article.product_pod" --field "title=h3 a@title" --field "price=.price_color" \
      --field "rating=p.star-rating@class" --field "url=h3 a@href" --out travel.jsonl

  # follow pagination links ("next" pages) up to 20 pages
  python3 polite_fetch.py START_URL --follow "page-\\d+\\.html$" --max 20 --item ... --out all.jsonl

  # many pages: text, links and tables
  python3 polite_fetch.py --urls urls.txt --text --links --tables --out pages.jsonl

  # every URL in a sitemap that matches a pattern
  python3 polite_fetch.py --sitemap https://example.com/sitemap.xml --match "/contact" --text --out contact.jsonl

Standard library only. The user agent is honest by default (--user-agent to change it). Output rows: url,
final_url, status, content_type, from_cache, fetched_at, error, skipped, title (+ meta), and what you asked for:
text, links, tables, items or fields, json.
"""
from __future__ import annotations

import argparse
import collections
import hashlib
import http.client
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import urllib.robotparser
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import htmlkit  # noqa: E402

DEFAULT_UA = "scraping-playbook/1.0 (+https://github.com/rr1997/scraping-playbook)"
BACKOFF = float(os.environ.get("SCRAPE_BACKOFF", "1.5"))  # seconds; tests set it near zero
RETRY = {429, 500, 502, 503, 504}


def kind_of(content_type):
    """'html', 'json', 'text' or 'binary' from a Content-Type header (missing = html)."""
    c = (content_type or "").split(";")[0].strip().lower()
    if not c or "html" in c or c in ("application/xml", "text/xml") or c.endswith("+xml"):
        return "html"  # XML (sitemaps, feeds) goes through the same tolerant parser
    if c.endswith("json") or c.endswith("+json"):
        return "json"
    if c.startswith("text/") or c in ("application/javascript", "application/x-javascript"):
        return "text"
    return "binary"  # pdf, xlsx (application/vnd...sheet, which contains "xml"!), zip, images


def crawl_delay(robots_text, ua):
    """Crawl-delay for our group (or *), as a float: urllib.robotparser only understands whole seconds."""
    token = ua.lower().split("/")[0]
    best, star, agents, in_rules = None, None, [], False
    for raw in robots_text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if ":" not in line:
            continue
        key, val = (s.strip() for s in line.split(":", 1))
        key = key.lower()
        if key == "user-agent":
            if in_rules:
                agents, in_rules = [], False
            agents.append(val.lower())
        else:
            in_rules = True
            if key == "crawl-delay":
                try:
                    d = float(val)
                except ValueError:
                    continue
                if any(a != "*" and a in token for a in agents):
                    best = d
                elif "*" in agents and star is None:
                    star = d
    return best if best is not None else star


def log(*a):
    print(*a, file=sys.stderr, flush=True)


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def host_of(url):
    return urllib.parse.urlsplit(url).netloc.lower()


def strip_fragment(url):
    return urllib.parse.urldefrag(url)[0]


def retry_after(err):
    v = err.headers.get("Retry-After") if getattr(err, "headers", None) else None
    try:
        return min(float(v), 120.0) if v else None
    except ValueError:
        return None


def decode(body: bytes, content_type: str) -> str:
    m = re.search(r"charset=([\w-]+)", content_type or "", re.I)
    charset = m.group(1) if m else None
    if not charset:
        head = body[:4096].decode("ascii", "replace")
        m = re.search(r"""<meta[^>]+charset=["']?([\w-]+)""", head, re.I)
        charset = m.group(1) if m else "utf-8"
    try:
        return body.decode(charset, "replace")
    except LookupError:
        return body.decode("utf-8", "replace")


class Fetcher:
    def __init__(self, ua=DEFAULT_UA, delay=1.0, timeout=30, cache_dir=None, max_bytes=5_000_000, tries=4):
        self.ua, self.delay, self.timeout, self.max_bytes, self.tries = ua, delay, timeout, max_bytes, tries
        self.cache_dir = Path(cache_dir) if cache_dir else None
        if self.cache_dir:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.robots = {}  # origin -> (parser, crawl delay)
        self.last = {}  # host -> monotonic time the last request ended

    def _pause(self, host, delay):
        t = self.last.get(host)
        if t is not None:
            gap = delay - (time.monotonic() - t)
            if gap > 0:
                time.sleep(gap)

    def _request(self, url, delay):
        """One URL with retries. Returns (status or None, headers dict, body bytes, final url, error)."""
        host = host_of(url)
        err = None
        for attempt in range(self.tries):
            self._pause(host, delay)
            try:
                req = urllib.request.Request(url, headers={
                    "user-agent": self.ua, "accept-language": "en",
                    "accept": "text/html,application/xhtml+xml,application/xml;q=0.9,application/json;q=0.8,*/*;q=0.5"})
                with urllib.request.urlopen(req, timeout=self.timeout) as r:
                    body = r.read(self.max_bytes + 1)
                    return r.status, dict(r.headers.items()), body, r.geturl(), None
            except urllib.error.HTTPError as e:
                err = f"HTTP {e.code}"
                headers = dict(e.headers.items()) if e.headers else {}
                e.close()
                if e.code in RETRY and attempt < self.tries - 1:
                    wait = retry_after(e) or BACKOFF * 2 ** attempt
                    log(f"  {e.code} from {host}: waiting {wait:.1f}s, then retry {attempt + 2}/{self.tries}")
                    self.last[host] = time.monotonic()
                    time.sleep(wait)
                    continue
                return e.code, headers, b"", url, err
            except (urllib.error.URLError, TimeoutError, ConnectionError, http.client.HTTPException, OSError) as e:
                err = f"{type(e).__name__}: {getattr(e, 'reason', e)}"
                if attempt < self.tries - 1:
                    time.sleep(BACKOFF * 2 ** attempt)
                    continue
                return None, {}, b"", url, err
            finally:
                self.last[host] = time.monotonic()
        return None, {}, b"", url, err

    def allowed(self, url):
        """(allowed by robots.txt, crawl delay in seconds)."""
        p = urllib.parse.urlsplit(url)
        origin = f"{p.scheme}://{p.netloc}"
        if origin not in self.robots:
            rp = urllib.robotparser.RobotFileParser()
            status, _, body, _, _ = self._request(origin + "/robots.txt", self.delay)
            cd = 0.0
            if status is None or status >= 500 or status in (401, 403):
                rp.disallow_all = True  # unreachable or forbidden robots.txt: do not crawl (RFC 9309)
            elif status >= 400:
                rp.allow_all = True  # no robots.txt: everything is allowed
            else:
                text = body.decode("utf-8", "replace")
                rp.parse(text.splitlines())
                cd = crawl_delay(text, self.ua) or 0.0
            self.robots[origin] = (rp, min(cd, 60.0))
        rp, cd = self.robots[origin]
        return rp.can_fetch(self.ua, url), cd

    def get(self, url, delay=None):
        delay = self.delay if delay is None else delay
        cache = self.cache_dir / (hashlib.sha1(url.encode()).hexdigest() + ".json") if self.cache_dir else None
        if cache and cache.exists():
            d = json.loads(cache.read_text())
            d["from_cache"] = True
            return d
        status, headers, body, final, err = self._request(url, delay)
        ctype = next((v for k, v in headers.items() if k.lower() == "content-type"), "")
        d = {"url": url, "final_url": final, "status": status, "content_type": ctype, "fetched_at": now(),
             "from_cache": False}
        if err:
            d["error"] = err
        if len(body) > self.max_bytes:
            body, d["truncated"] = body[: self.max_bytes], True
        if status == 200 and kind_of(ctype) != "binary":
            d["body"] = decode(body, ctype)
            if cache:
                cache.write_text(json.dumps(d))
        else:
            d["raw"] = body  # binary (pdf, xlsx...) or an error page: never cached
        return d


def sitemap_urls(fetcher, url, depth=0):
    d = fetcher.get(url)
    if d.get("status") != 200 or "body" not in d:
        log(f"  sitemap {url}: {d.get('error') or d.get('status')}")
        return []
    try:
        root = ET.fromstring(d["body"].encode("utf-8"))
    except ET.ParseError as e:
        log(f"  sitemap {url}: not XML ({e})")
        return []
    locs = [el.text.strip() for el in root.iter() if el.tag.endswith("loc") and el.text]
    if root.tag.endswith("sitemapindex") and depth < 2:
        return [u for sm in locs for u in sitemap_urls(fetcher, sm, depth + 1)]
    return locs


def safe_name(url, ctype):
    path = urllib.parse.urlsplit(url).path
    name = re.sub(r"[^\w.-]+", "_", Path(path).name or "download")[:120]
    if "." not in name:
        ext = {"pdf": ".pdf", "spreadsheetml": ".xlsx", "ms-excel": ".xls", "csv": ".csv", "zip": ".zip"}
        name += next((e for k, e in ext.items() if k in ctype), ".bin")
    return name


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0], formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("urls", nargs="*", help="start URLs")
    ap.add_argument("--urls", dest="url_file", help="file with one URL per line (# comments allowed)")
    ap.add_argument("--sitemap", action="append", default=[], help="seed URLs from a sitemap (index files followed)")
    ap.add_argument("--match", help="only keep seeded/followed URLs matching this regex")
    ap.add_argument("--out", help="JSON Lines output (default: stdout)")
    ap.add_argument("--append", action="store_true", help="append to --out instead of replacing it")
    ap.add_argument("--delay", type=float, default=1.0, help="seconds between requests to one site (default 1)")
    ap.add_argument("--max", type=int, default=50, help="stop after this many pages (default 50)")
    ap.add_argument("--follow", help="also fetch links whose absolute URL matches this regex (e.g. pagination)")
    ap.add_argument("--depth", type=int, default=10, help="how many link hops --follow may go (default 10)")
    ap.add_argument("--any-host", action="store_true", help="let --follow leave the start site")
    ap.add_argument("--text", action="store_true", help="add the visible text")
    ap.add_argument("--max-text", type=int, default=20000, help="cap on text per page (default 20000 chars)")
    ap.add_argument("--links", action="store_true", help="add the links")
    ap.add_argument("--link-pattern", help="only keep links matching this regex")
    ap.add_argument("--tables", action="store_true", help="add tables as lists of rows")
    ap.add_argument("--item", help="CSS selector of a repeated item (one output object per match)")
    ap.add_argument("--field", action="append", default=[], help="name=css[@attr] (repeatable; see htmlkit.py)")
    ap.add_argument("--unique", help="drop items whose value of this field was already output (e.g. url)")
    ap.add_argument("--json", action="store_true", help="for JSON responses, add the parsed body as 'json'")
    ap.add_argument("--save-dir", help="save non-HTML files (pdf, xlsx, csv...) here")
    ap.add_argument("--cache", default=".cache/polite_fetch", help="cache folder (default .cache/polite_fetch)")
    ap.add_argument("--no-cache", action="store_true")
    ap.add_argument("--user-agent", default=DEFAULT_UA)
    ap.add_argument("--timeout", type=float, default=30)
    a = ap.parse_args(argv)

    fields = [htmlkit.parse_field(f) for f in a.field]
    if a.item:
        htmlkit.compile_selector(a.item)
    match = re.compile(a.match) if a.match else None
    follow = re.compile(a.follow) if a.follow else None
    fetcher = Fetcher(a.user_agent, a.delay, a.timeout, None if a.no_cache else a.cache)

    seeds = list(a.urls)
    if a.url_file:
        seeds += [ln.strip() for ln in Path(a.url_file).read_text().splitlines() if ln.strip() and not ln.startswith("#")]
    for sm in a.sitemap:
        seeds += [u for u in sitemap_urls(fetcher, sm) if not match or match.search(u)]
    if not seeds:
        ap.error("give at least one URL, --urls FILE or --sitemap URL")

    queue = collections.deque((u, 0) for u in seeds)
    seen = {strip_fragment(u) for u in seeds}
    page_texts = {}  # hash of visible text -> first URL (catches page-1.html == index.html and other mirrors)
    unique_seen = set()
    out = open(a.out, "a" if a.append else "w", encoding="utf-8") if a.out else sys.stdout
    stats = collections.Counter()
    try:
        while queue and stats["pages"] < a.max:
            url, depth = queue.popleft()
            ok, crawl_delay = fetcher.allowed(url)
            if not ok:
                stats["robots"] += 1
                out.write(json.dumps({"url": url, "skipped": "disallowed by robots.txt"}) + "\n")
                continue
            d = fetcher.get(url, delay=max(a.delay, crawl_delay))
            stats["pages"] += 1
            stats["cached"] += d.get("from_cache", False)
            row = {k: d[k] for k in ("url", "final_url", "status", "content_type", "from_cache", "fetched_at",
                                      "error", "truncated") if k in d}
            if d.get("error"):
                stats["errors"] += 1
            body, base = d.get("body"), d.get("final_url") or url
            kind = kind_of(d.get("content_type"))
            if body is not None and kind == "json" and a.json:
                try:
                    row["json"] = json.loads(body)
                except ValueError as e:
                    row["error"] = f"bad JSON: {e}"
            elif body is not None and kind == "html":
                root = htmlkit.parse(body)
                row.update(htmlkit.meta(root, base))
                visible = root.text()
                digest = hashlib.sha1(visible.encode("utf-8")).hexdigest()
                if visible and digest in page_texts:
                    row["duplicate_of"] = page_texts[digest]
                    stats["duplicates"] += 1
                    out.write(json.dumps(row, ensure_ascii=False) + "\n")
                    continue
                page_texts[digest] = url
                if a.text:
                    row["text"] = visible[: a.max_text]
                found = htmlkit.links(root, base, a.link_pattern) if (a.links or follow) else []
                if a.links:
                    row["links"] = found
                if a.tables:
                    row["tables"] = htmlkit.tables(root)
                if a.item:
                    items = htmlkit.extract_items(root, a.item, fields, base)
                    if a.unique:
                        fresh = []
                        for it in items:
                            v = it.get(a.unique)
                            if v is not None and v in unique_seen:
                                stats["dup_items"] += 1
                                continue
                            unique_seen.add(v)
                            fresh.append(it)
                        items = fresh
                    row["items"] = items
                    stats["items"] += len(items)
                elif fields:
                    row["fields"] = htmlkit.extract_fields(root, fields, base)
                if follow and depth < a.depth:
                    if a.link_pattern:  # follow every link, not just the ones kept for output
                        found = htmlkit.links(root, base)
                    for ln in found:
                        h = strip_fragment(ln["href"])
                        if not h.startswith("http") or h in seen or not follow.search(h):
                            continue
                        if not a.any_host and host_of(h) != host_of(base):
                            continue
                        if match and not match.search(h):
                            continue
                        seen.add(h)
                        queue.append((h, depth + 1))
            elif d.get("raw") and d.get("status") == 200:
                if a.save_dir:
                    Path(a.save_dir).mkdir(parents=True, exist_ok=True)
                    dest = Path(a.save_dir) / safe_name(base, d.get("content_type") or "")
                    dest.write_bytes(d["raw"])
                    row["saved"] = str(dest)
                else:
                    row["note"] = "binary file (pdf, xlsx...): add --save-dir DIR to keep it"
            out.write(json.dumps(row, ensure_ascii=False) + "\n")
            out.flush()
    finally:
        if out is not sys.stdout:
            out.close()
    left = len(queue)
    log(json.dumps({"pages": stats["pages"], "from_cache": stats["cached"], "errors": stats["errors"],
                    "robots_skipped": stats["robots"], "duplicate_pages": stats["duplicates"],
                    "items": stats["items"], "duplicate_items_dropped": stats["dup_items"],
                    "not_fetched_because_of_max": left}))
    if left:
        log(f"  {left} queued URLs were not fetched: raise --max to get them")
    return 0


if __name__ == "__main__":
    sys.exit(main())
