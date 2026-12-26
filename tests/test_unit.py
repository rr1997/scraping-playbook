"""Offline tests for the skill's scripts. Websites, LeetCode and GitHub are played by a local server.

    python3 tests/test_unit.py          (or: python3 tests/run_all.py)
"""
from __future__ import annotations

import csv
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import zipfile
from pathlib import Path

os.environ["SCRAPE_BACKOFF"] = "0.01"  # before the scripts are imported: retries must not slow the tests

sys.path.insert(0, str(Path(__file__).resolve().parent))
from helpers import FIXTURES, SCRIPTS, Server, captured_stdout, html, read_jsonl  # noqa: E402

import batch_prep  # noqa: E402
import contacts  # noqa: E402
import fill_template  # noqa: E402
import gmail_queries  # noqa: E402
import gmail_tools  # noqa: E402
import htmlkit  # noqa: E402
import leetcode  # noqa: E402
import merge_results  # noqa: E402
import polite_fetch  # noqa: E402
import xlsx_to_csv  # noqa: E402

BOOKS = (FIXTURES / "books.html").read_text(encoding="utf-8")


class TempDir(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="sp-test-"))
        self.cwd = os.getcwd()
        os.chdir(self.tmp)

    def tearDown(self):
        os.chdir(self.cwd)
        shutil.rmtree(self.tmp, ignore_errors=True)


# ---------------------------------------------------------------- htmlkit

class TestSelectors(unittest.TestCase):
    def setUp(self):
        self.root = htmlkit.parse(BOOKS)

    def sel(self, css):
        return htmlkit.select(self.root, css)

    def test_basic_compound_and_combinators(self):
        self.assertEqual(len(self.sel("article.product_pod")), 3)
        self.assertEqual(len(self.sel("article.product_pod.featured")), 1)
        self.assertEqual(len(self.sel("ol.row > li > article")), 3)
        self.assertEqual(len(self.sel("main article h3 a")), 3)
        self.assertEqual(len(self.sel("ol > article")), 0, "article is a grandchild of ol, not a child")
        self.assertEqual(len(self.sel("#prices")), 1)
        self.assertEqual(len(self.sel("h1, h3")), 4)

    def test_attribute_operators(self):
        self.assertEqual(len(self.sel("[data-id]")), 3)
        self.assertEqual(len(self.sel("[data-id=b2]")), 1)
        self.assertEqual(len(self.sel("[data-id='b3']")), 1)
        self.assertEqual(len(self.sel('a[href^="../../"]')), 2)
        self.assertEqual(len(self.sel('a[href$="index.html"]')), 3)
        self.assertEqual(len(self.sel('a[href*="noahs"]')), 1)
        self.assertEqual(len(self.sel("p[class~=Four]")), 1)
        self.assertEqual(len(self.sel("html[lang|=en]")), 1)

    def test_pseudo_classes(self):
        self.assertEqual(htmlkit.select_one(self.root, "ul.tags li:first-child").text_inline(), "travel")
        self.assertEqual(htmlkit.select_one(self.root, "ul.tags li:last-child").text_inline(), "memoir")
        self.assertEqual(htmlkit.select_one(self.root, "ul.tags li:nth-child(2)").text_inline(), "asia")
        self.assertEqual(htmlkit.select_one(self.root, "#prices tr:nth-of-type(2) td:nth-child(2)").text_inline(), "£45.17")

    def test_unsupported_selectors_fail_clearly(self):
        for bad in ("a + b", "li ~ li", "a:hover", "li:nth-child()", "", "a,", "[x=]"):
            with self.assertRaises(htmlkit.SelectorError, msg=bad):
                htmlkit.select(self.root, bad)

    def test_implicit_end_tags(self):
        tags = self.sel("ul.tags")[0]
        self.assertEqual([li.text_inline() for li in tags.element_children()], ["travel", "asia", "memoir"])
        cells = [td.text_inline() for td in self.sel("#prices tr")[1].element_children()]
        self.assertEqual(cells, ["Himalayas", "£45.17"])
        paras = [p.text_inline() for p in self.sel("main > p")]
        self.assertEqual(paras[:2], ["Three books, one table, and a contact line.", "Second paragraph without a closing tag"])

    def test_deep_nesting_has_no_recursion_limit(self):
        root = htmlkit.parse("<div>" * 6000 + "deep" + "</div>" * 6000)
        self.assertEqual(root.text(), "deep")
        self.assertEqual(len(htmlkit.select(root, "div div div")), 5998)


class TestExtraction(unittest.TestCase):
    def setUp(self):
        self.root = htmlkit.parse(BOOKS)
        self.base = "https://books.example/catalogue/category/travel/index.html"

    def test_text_skips_scripts_and_styles(self):
        text = self.root.text()
        self.assertIn("Fixture & friends 2026", text)
        self.assertNotIn("tracking", text)
        self.assertNotIn("display: none", text)
        self.assertNotIn("Travel | Books Fixture", text, "the <title> lives in <head>, which is not page text")

    def test_items_and_fields(self):
        fields = [htmlkit.parse_field(f) for f in ("title=h3 a@title", "price=.price_color", "url=h3 a@href",
                                                   "rating=p.star-rating@class", "id=@data-id", "tags[]=ul.tags li",
                                                   "stock=.availability")]
        items = htmlkit.extract_items(self.root, "article.product_pod", fields, self.base)
        self.assertEqual(len(items), 3)
        self.assertEqual(items[0]["title"], "It's Only the Himalayas")
        self.assertEqual(items[0]["url"], "https://books.example/catalogue/its-only-the-himalayas_981/index.html")
        self.assertEqual(items[2]["url"], "https://books.example/catalogue/see-america_404/index.html")
        self.assertEqual(items[1]["price"], "£49.43")
        self.assertEqual(items[0]["tags"], ["travel", "asia", "memoir"])
        self.assertEqual(items[2]["tags"], [])
        self.assertEqual(items[0]["id"], "b1")
        self.assertEqual(items[0]["stock"], "In stock")
        self.assertEqual(items[2]["rating"], "star-rating Three")

    def test_parse_field_errors(self):
        for bad in ("noequals", "=h3", "x=a + b"):
            with self.assertRaises(ValueError, msg=bad):
                htmlkit.parse_field(bad)

    def test_links_tables_meta(self):
        links = htmlkit.links(self.root, self.base)
        hrefs = [x["href"] for x in links]
        self.assertIn("mailto:Sales@Example-Books.co.in", hrefs)
        self.assertIn("tel:+919876543210", hrefs)
        self.assertEqual(hrefs.count("https://books.example/catalogue/category/travel/page-2.html"), 1,
                         "a fragment is the same page")
        self.assertFalse(any(h.startswith(("javascript:", "#")) for h in hrefs))
        self.assertEqual(htmlkit.links(self.root, self.base, pattern=r"page-\d")[0]["text"], "next")
        tables = htmlkit.tables(self.root)
        self.assertEqual(tables[0][0], ["Book", "Price"])
        self.assertEqual(len(tables[0]), 3, "the nested table's row is not a row of the outer table")
        self.assertEqual(tables[1], [["nested cell"]])
        m = htmlkit.meta(self.root, self.base)
        self.assertEqual(m["title"], "Travel | Books Fixture")
        self.assertEqual(m["h1"], "Travel")
        self.assertEqual(m["og:title"], "Travel books")
        self.assertEqual(m["canonical"], "https://books.example/catalogue/travel/index.html")


# ---------------------------------------------------------------- polite_fetch

def run_fetch(*argv):
    with captured_stdout():
        return polite_fetch.main(list(argv))


class TestPoliteFetch(TempDir):
    def test_robots_rules_and_crawl_delay(self):
        routes = {"/robots.txt": html("User-agent: *\nDisallow: /private\nCrawl-delay: 0.4\n", ctype="text/plain"),
                  "/a": html("<title>A</title><p>a"), "/b": html("<title>B</title><p>b"),
                  "/private/x": html("<p>secret")}
        with Server(routes) as s:
            run_fetch(f"{s.url}/a", f"{s.url}/private/x", f"{s.url}/b", "--out", "o.jsonl", "--delay", "0", "--no-cache")
            rows = read_jsonl("o.jsonl")
            times = s.hits("/a") + s.hits("/b")
        self.assertEqual([r.get("skipped") for r in rows], [None, "disallowed by robots.txt", None])
        self.assertEqual([r.get("title") for r in rows if "title" in r], ["A", "B"])
        self.assertEqual(s.hits("/private"), [], "a disallowed page must never be requested")
        self.assertGreaterEqual(times[1] - times[0], 0.38, "Crawl-delay must space out requests")

    def test_unreachable_robots_means_no_crawling(self):
        with Server({"/robots.txt": html("oops", status=503), "/a": html("<p>a")}) as s:
            run_fetch(f"{s.url}/a", "--out", "o.jsonl", "--delay", "0", "--no-cache")
            self.assertEqual(read_jsonl("o.jsonl")[0]["skipped"], "disallowed by robots.txt")
            self.assertEqual(s.hits("/a"), [])

    def test_retry_after_429_then_success_and_giving_up_on_500(self):
        calls = {"n": 0}

        def flaky(req):
            calls["n"] += 1
            if calls["n"] == 1:
                return 429, {"Retry-After": "0", "content-type": "text/plain"}, "slow down"
            return html("<title>ok</title>")

        routes = {"/flaky": flaky, "/broken": html("down", status=500)}
        with Server(routes) as s:
            run_fetch(f"{s.url}/flaky", f"{s.url}/broken", "--out", "o.jsonl", "--delay", "0", "--no-cache")
            rows = read_jsonl("o.jsonl")
            broken_calls = len(s.hits("/broken"))
        self.assertEqual((rows[0]["status"], rows[0]["title"]), (200, "ok"))
        self.assertEqual(calls["n"], 2)
        self.assertEqual((rows[1]["status"], rows[1]["error"]), (500, "HTTP 500"))
        self.assertEqual(broken_calls, 4, "4 tries, then give up")

    def test_cache_makes_reruns_free(self):
        with Server({"/a": html("<title>A</title>")}) as s:
            run_fetch(f"{s.url}/a", "--out", "1.jsonl", "--delay", "0")
            run_fetch(f"{s.url}/a", "--out", "2.jsonl", "--delay", "0")
            self.assertEqual(len(s.hits("/a")), 1)
        self.assertEqual([read_jsonl("1.jsonl")[0]["from_cache"], read_jsonl("2.jsonl")[0]["from_cache"]], [False, True])

    def test_pagination_duplicates_and_unique_items(self):
        def page(n, ids, nxt):
            pods = "".join(f'<article class="pod"><a href="/item/{i}">Item {i}</a></article>' for i in ids)
            pager = "".join(f'<a href="/list/page-{p}.html">page {p}</a>' for p in nxt)
            return html(f"<!-- generated {time.time()} --><main>{pods}{pager}</main>")

        routes = {"/list/index.html": page(1, [1, 2], [1, 2]), "/list/page-1.html": page(1, [1, 2], [1, 2]),
                  "/list/page-2.html": page(2, [3, 2], [1]), "/elsewhere.html": html("<p>x")}
        with Server(routes) as s:
            run_fetch(f"{s.url}/list/index.html", "--follow", r"/list/page-\d+\.html$", "--item", "article.pod",
                      "--field", "name=a", "--field", "url=a@href", "--unique", "url", "--out", "o.jsonl",
                      "--delay", "0", "--no-cache")
        rows = read_jsonl("o.jsonl")
        self.assertEqual(len(rows), 3)
        self.assertTrue(rows[1]["duplicate_of"].endswith("/list/index.html"), "page-1 is the index page again")
        names = [it["name"] for r in rows for it in r.get("items", [])]
        self.assertEqual(names, ["Item 1", "Item 2", "Item 3"], "item 2 on page 2 was already seen")

    def test_max_pages_and_charset_and_sitemap(self):
        latin = "<html><head><meta charset='iso-8859-1'><title>Caf\xe9</title></head><body>na\xefve</body></html>"
        sitemap = ("<?xml version='1.0'?><urlset xmlns='http://www.sitemaps.org/schemas/sitemap/0.9'>"
                   "<url><loc>{u}/contact</loc></url><url><loc>{u}/blog/1</loc></url><url><loc>{u}/latin</loc></url>"
                   "</urlset>")
        with Server() as s:
            s.routes.update({"/sitemap.xml": html(sitemap.format(u=s.url), ctype="application/xml"),
                             "/contact": html("<title>Contact</title>"), "/blog/1": html("<title>Blog</title>"),
                             "/latin": (200, {"content-type": "text/html"}, latin.encode("latin-1"))})
            run_fetch("--sitemap", f"{s.url}/sitemap.xml", "--match", "contact|latin", "--text", "--out", "o.jsonl",
                      "--delay", "0", "--no-cache")
            rows = read_jsonl("o.jsonl")
            run_fetch("--sitemap", f"{s.url}/sitemap.xml", "--max", "1", "--out", "m.jsonl", "--delay", "0", "--no-cache")
        self.assertEqual([r["title"] for r in rows], ["Contact", "Café"])
        self.assertIn("naïve", rows[1]["text"])
        self.assertEqual(len(read_jsonl("m.jsonl")), 1)

    def test_binary_files_are_saved_not_parsed(self):
        with Server({"/files/register.xlsx": (200, {"content-type": "application/vnd.openxmlformats-officedocument"
                                                                    ".spreadsheetml.sheet"}, b"PK\x03\x04data")}) as s:
            run_fetch(f"{s.url}/files/register.xlsx", "--save-dir", "dl", "--out", "o.jsonl", "--delay", "0")
        row = read_jsonl("o.jsonl")[0]
        self.assertTrue(row["saved"].endswith("register.xlsx"))
        self.assertEqual(Path(row["saved"]).read_bytes(), b"PK\x03\x04data")
        self.assertFalse(list(Path(".cache").rglob("*.json")), "binary responses are never cached")


# ---------------------------------------------------------------- leetcode (fake GraphQL and GitHub)

def make_posts(n=130, newest_day=40):
    posts = []
    for i in range(n):
        day = newest_day - i // 4  # four posts a day, newest first
        tags = ["google", "interview"] if i % 2 == 0 else ["amazon"]
        posts.append({"title": f"Post {i} {'L4 onsite' if i % 3 == 0 else 'question'}", "topicId": str(9000 - i),
                      "slug": f"post-{i}", "createdAt": f"2026-{1 + day // 28:02d}-{1 + day % 28:02d}T10:00:00+00:00",
                      "hitCount": i, "tags": [{"slug": t} for t in tags]})
    return posts


class FakeLeetCode:
    def __init__(self, posts, cap=None, broken_ids=()):
        self.posts, self.cap = posts, cap
        self.fail_left = {i: 6 for i in broken_ids}  # fails all 6 tries of the first run
        self.detail_calls = []
        self.problems = [{"questionFrontendId": str(i), "titleSlug": f"p-{i}", "title": f"P{i}",
                          "difficulty": ["Easy", "Medium", "Hard"][i % 3], "acRate": 50.123, "paidOnly": i % 5 == 0,
                          "topicTags": [{"slug": "array"}]} for i in range(1, 251)]

    def __call__(self, req):
        q, v = req.json["query"], req.json["variables"]
        if "ugcArticleDiscussionArticles" in q:
            known = {"google", "amazon", "interview"}
            sel = [p for p in self.posts if not v["tagSlugs"] or v["tagSlugs"][0] not in known
                   or v["tagSlugs"][0] in [t["slug"] for t in p["tags"]]]
            if v["keywords"] and v["keywords"][0]:
                sel = [p for p in sel if v["keywords"][0].lower() in p["title"].lower()]
            limit = min(len(sel), self.cap) if self.cap else len(sel)
            page = sel[v["skip"]: min(v["skip"] + v["first"], limit)]
            data = {"ugcArticleDiscussionArticles": {"totalNum": min(len(sel), 3000) if not self.cap else 3000,
                                                     "pageInfo": {"hasNextPage": v["skip"] + v["first"] < limit},
                                                     "edges": [{"node": p} for p in page]}}
        elif "ugcArticleDiscussionArticle(" in q:
            tid = int(v["topicId"])
            self.detail_calls.append(tid)
            if self.fail_left.get(tid):
                self.fail_left[tid] -= 1
                return 500, {"content-type": "text/plain"}, "boom"
            data = {"ugcArticleDiscussionArticle": None if tid == 8999 else {"content": f"Body of {tid}"}}
        elif "questionList" in q:
            qs = self.problems[v["skip"]: v["skip"] + min(v["limit"], 100)]
            data = {"problemsetQuestionList": {"total": len(self.problems), "questions": qs}}
        else:
            return 400, {}, "unknown query"
        return 200, {"content-type": "application/json"}, json.dumps({"data": data})


class TestLeetCode(TempDir):
    def run_lc(self, server, fake, *argv):
        old = (leetcode.GRAPHQL, leetcode.GITHUB_RAW, leetcode.GITHUB_API)
        leetcode.GRAPHQL, leetcode.GITHUB_RAW, leetcode.GITHUB_API = f"{server.url}/graphql/", server.url, server.url
        try:
            with captured_stdout() as out:
                code = leetcode.main(list(argv))
            return code, out.getvalue()
        finally:
            leetcode.GRAPHQL, leetcode.GITHUB_RAW, leetcode.GITHUB_API = old

    def test_discuss_since_content_and_resume(self):
        fake = FakeLeetCode(make_posts(), broken_ids={9000 - 2})
        with Server({"/graphql/": fake}) as s:
            code, out = self.run_lc(s, fake, "discuss", "--tag", "google", "--since", "2026-02-02", "--content",
                                    "--delay", "0", "--out", "posts.jsonl")
            first = read_jsonl("posts.jsonl")
            pages = len([1 for _ in s.log]) - 1 - len(fake.detail_calls)
            code2, out2 = self.run_lc(s, fake, "discuss", "--tag", "google", "--since", "2026-02-02", "--content",
                                      "--delay", "0", "--out", "posts.jsonl")
        self.assertEqual(code, 0)
        dates = [r["date"] for r in first]
        self.assertTrue(all(d >= "2026-02-02" for d in dates), dates[-3:])
        self.assertEqual(len(first), 24, "posts 0..47 are in the window; the even ones carry the google tag")
        self.assertTrue(all("google" in r["tags"] for r in first))
        self.assertEqual(first[0]["url"], "https://leetcode.com/discuss/post/9000/post-0/")
        self.assertLessEqual(pages, 3, "paging stops once a whole page is older than --since")
        self.assertEqual(json.loads(out)["body_errors"], 1)
        failed = [r for r in first if r.get("error")]
        self.assertEqual([r["id"] for r in failed], [8998])
        again = read_jsonl("posts.jsonl")
        self.assertEqual(json.loads(out2)["bodies_fetched"], 1, "the re-run only fetches the body that failed")
        self.assertFalse(any(r.get("error") for r in again))

    def test_unknown_tag_is_refused_and_cap_is_reported(self):
        fake = FakeLeetCode(make_posts(), cap=100)
        with Server({"/graphql/": fake}) as s:
            code, _ = self.run_lc(s, fake, "discuss", "--tag", "meta", "--delay", "0", "--out", "x.jsonl")
            self.assertEqual(code, 2)
            self.assertFalse(Path("x.jsonl").exists())
            code, out = self.run_lc(s, fake, "check-tag", "meta")
            self.assertEqual((code, json.loads(out)["guesses"][0]), (1, "facebook"))
            code, out = self.run_lc(s, fake, "discuss", "--keywords", "", "--since", "2025-01-01", "--delay", "0",
                                    "--no-check-tag", "--out", "capped.jsonl")
        info = json.loads(out)["incomplete_queries"]
        self.assertEqual(len(info), 1)
        self.assertIn("3000", info[0]["warning"])

    def test_problems_company_and_ratings(self):
        fake = FakeLeetCode([])
        csv_text = ("Difficulty,Title,Frequency,Acceptance Rate,Link,Topics\n"
                    "EASY,Two Sum,100.0,0.58,https://leetcode.com/problems/two-sum,\"Array, Hash Table\"\n"
                    "HARD,Median,50.5,0.4,https://leetcode.com/problems/median-of-two-sorted-arrays,Binary Search\n")
        routes = {"/graphql/": fake,
                  "/liquidslr/leetcode-company-wise-problems/main/Google/1.%20Thirty%20Days.csv": html(csv_text, ctype="text/csv"),
                  "/repos/liquidslr/leetcode-company-wise-problems/contents/": html(json.dumps(
                      [{"name": "Google", "type": "dir"}, {"name": "Goldman Sachs", "type": "dir"},
                       {"name": "README.md", "type": "file"}]), ctype="application/json"),
                  "/zerotrac/leetcode_problem_rating/main/data.json": html(json.dumps(
                      [{"ID": 1, "TitleSlug": "two-sum", "Title": "Two Sum", "Rating": 1150.27,
                        "ContestID_en": "Weekly 1", "ProblemIndex": "Q1"}]), ctype="application/json"),
                  "/neetcode-gh/leetcode/main/.problemSiteData.json": html(json.dumps(
                      [{"problem": "Two Sum", "link": "two-sum/", "pattern": "Arrays & Hashing", "difficulty": "Easy",
                        "neetcode150": True, "blind75": True, "video": "x"},
                       {"problem": "Odd one", "pattern": "Misc"}]), ctype="application/json")}
        with Server(routes) as s:
            self.assertEqual(self.run_lc(s, fake, "problems", "--delay", "0", "--out", "p.json")[0], 0)
            self.assertEqual(self.run_lc(s, fake, "company", "google", "--period", "thirty-days", "--out", "g.csv")[0], 0)
            code, _ = self.run_lc(s, fake, "company", "Gogle", "--out", "x.csv")
            self.assertEqual(self.run_lc(s, fake, "ratings", "--out", "r.json")[0], 0)
            self.assertEqual(self.run_lc(s, fake, "neetcode", "--out", "n.csv")[0], 0)
        nc = list(csv.DictReader(Path("n.csv").read_text().splitlines()))
        self.assertEqual([(r["slug"], r["pattern"], r["neetcode150"]) for r in nc], [("two-sum", "Arrays & Hashing", "True")])
        probs = json.loads(Path("p.json").read_text())
        self.assertEqual(len(probs), 250)
        self.assertEqual(probs[0]["url"], "https://leetcode.com/problems/p-1/")
        rows = list(csv.DictReader(Path("g.csv").read_text().splitlines()))
        self.assertEqual([r["slug"] for r in rows], ["two-sum", "median-of-two-sorted-arrays"])
        self.assertEqual(rows[0]["topics"], "Array; Hash Table")
        self.assertEqual(code, 1, "an unknown company is an error with suggestions")
        self.assertEqual(json.loads(Path("r.json").read_text())[0]["rating"], 1150.3)


# ---------------------------------------------------------------- batch_prep and merge_results

class TestBatchAndMerge(TempDir):
    def test_batch_prep_cleans_filters_and_splits(self):
        code = "```cpp\n" + "\n".join(f"line {i};" for i in range(60)) + "\n```"
        items = [{"id": i, "title": f"Interview {i}", "date": f"2026-0{1 + i % 9}-01",
                  "content": f"Round {i} was about graphs. ![diagram](x.png)\n\n\n{code}\n" + "word " * 400}
                 for i in range(12)]
        items += [{"id": 3, "title": "dup", "content": "x" * 500}, {"id": 99, "title": "short", "content": "hi"},
                  {"id": 100, "title": "off topic", "content": "nothing relevant " * 30}, {"title": "no id"}]
        Path("in.json").write_text(json.dumps(items))
        Path("work").mkdir()
        Path("work/batch_99.jsonl").write_text("{}\n")  # a stale batch from an earlier run
        with captured_stdout():
            batch_prep.main(["in.json", "--keep", "title,date", "--min-chars", "200", "--require", "graph|round",
                             "--batch-chars", "6000", "--sort", "date", "--out-dir", "work"])
        summary = json.loads(Path("work/prep_summary.json").read_text())
        self.assertEqual((summary["kept"], summary["duplicates"], summary["too_short"], summary["filtered_out"],
                          summary["no_id"]), (12, 1, 1, 1, 1))
        files = sorted(Path("work").glob("batch_*.jsonl"))
        self.assertNotIn("batch_99.jsonl", [f.name for f in files])
        self.assertGreater(len(files), 1)
        rows = [json.loads(ln) for f in files for ln in f.read_text().splitlines()]
        self.assertEqual(len(rows), 12)
        self.assertIn("[code truncated]", rows[0]["text"])
        self.assertNotIn("![diagram]", rows[0]["text"])
        self.assertEqual(rows[0]["date"], "2026-09-01", "sorted newest first")

    def test_merge_reports_gaps_and_groups(self):
        w = Path("work")
        w.mkdir()
        rows1 = [{"id": 1, "date": "2026-01-01", "title": "a"}, {"id": 2, "date": "2026-02-01", "title": "b"}]
        rows2 = [{"id": 3, "date": "2026-03-01", "title": "c"}]
        rows3 = [{"id": 4, "date": "2026-04-01", "title": "d"}]
        for name, rows in (("batch_01", rows1), ("batch_02", rows2), ("batch_03", rows3)):
            (w / f"{name}.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
        (w / "result_01.json").write_text(json.dumps([
            {"id": 1, "items": [{"topic": "Design a URL shortener", "company": "Google", "q": "tiny url"},
                                {"topic": "LRU cache", "company": "Amazon", "q": "lru"}]},
            {"id": "2", "items": [{"topic": "design a url-shortener (HLD)", "company": "Uber", "q": "short links"},
                                  {"topic": "", "company": "Uber", "q": "missing topic"}]},
            {"id": 77, "items": []}]))
        (w / "result_02.json").write_text(json.dumps([]))  # the agent answered nothing
        with captured_stdout() as out:
            code = merge_results.main(["work", "--key", "topic", "--carry", "date,title", "--count-by", "company",
                                       "--require", "topic,q", "--stopwords", "design,a,an,the", "--out", "m"])
        report = json.loads(out.getvalue())
        self.assertEqual(code, 1, "a batch without results fails the merge")
        self.assertEqual(report["missing_result_files"], ["result_03.json"])
        self.assertEqual(report["rows_not_answered"], {"result_02.json": 1})
        self.assertEqual(report["unknown_ids"], {"result_01.json": [77]})
        self.assertEqual(len(report["invalid"]), 1)
        groups = json.loads(Path("m_groups.json").read_text())
        self.assertEqual(groups[0]["count"], 2)
        self.assertEqual(groups[0]["by_company"], {"Google": 1, "Uber": 1})
        self.assertEqual(groups[0]["latest"], "2026-02-01")
        flat = json.loads(Path("m_flat.json").read_text())
        self.assertEqual(flat[0]["title"], "a")


# ---------------------------------------------------------------- contacts and xlsx

class TestContacts(TempDir):
    TEXT = (FIXTURES / "contacts.txt").read_text(encoding="utf-8")

    def test_emails(self):
        found = contacts.find_emails(self.TEXT, own=["candidate.self@gmail.com"])
        emails = [e["email"] for e in found]
        self.assertEqual(emails, ["priya.sharma@acme-corp.com", "careers@acme-corp.com", "hr@acme-corp.com",
                                  "talent.partner@acme-corp.com", "ravi.k@acme-corp.co.in"])
        roles = {e["email"]: e["role"] for e in found}
        self.assertTrue(roles["careers@acme-corp.com"] and roles["talent.partner@acme-corp.com"])
        self.assertFalse(roles["priya.sharma@acme-corp.com"])
        self.assertEqual(found[0]["line"], "Phone: +91 98765 43210 | priya.sharma@acme-corp.com")
        dropped = [e["email"] for e in contacts.find_emails(self.TEXT, drop={"careers", "hr"})]
        self.assertNotIn("careers@acme-corp.com", dropped)
        self.assertIn("no-reply@acme-corp.com", [e["email"] for e in contacts.find_emails(self.TEXT, keep_automated=True)])

    def test_phones_keep_real_numbers_only(self):
        found = contacts.find_phones(self.TEXT, own=["+91 90000 12345"], country="91")
        self.assertEqual([p["phone"] for p in found], ["+919876543210", "+919820123456", "+912223456789", "+442079460958"])
        self.assertTrue(all(p["line"] in self.TEXT for p in found), "each number carries its source line")

    def test_domains_and_dedupe(self):
        self.assertEqual(contacts.domain_of("https://www.acme.co.in/contact"), "acme.co.in")
        self.assertEqual(contacts.domain_of("ops@mail.acme.co.in"), "acme.co.in")
        for free in ("someone@gmail.com", "https://www.linkedin.com/company/acme", "Not found", "justdial.com/x"):
            self.assertEqual(contacts.domain_of(free), "", free)
        with open("p.csv", "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["company", "website", "email", "city"])
            w.writerow(["Acme Logistics Pvt Ltd", "https://acme.in", "ops@acme.in", ""])
            w.writerow(["ACME Logistics", "www.acme.in/about", "sales@acme.in", "Mumbai"])
            w.writerow(["Blue Cargo", "", "bluecargo@gmail.com", "Pune"])
            w.writerow(["Blue Cargo Private Limited", "Not found", "", "Pune"])
            w.writerow(["Other Co", "https://www.facebook.com/other", "info@other.co", ""])
        with captured_stdout() as out:
            contacts.main(["dedupe", "p.csv", "--out", "d.csv"])
        self.assertEqual(json.loads(out.getvalue())["rows_out"], 3)
        rows = list(csv.DictReader(Path("d.csv").read_text().splitlines()))
        self.assertEqual(rows[0]["city"], "Mumbai", "empty fields are filled from the duplicate")
        self.assertEqual(rows[0]["email_all"], "ops@acme.in; sales@acme.in")
        self.assertEqual(rows[1]["dedupe_key"], "name:blue cargo")
        self.assertEqual(rows[2]["dedupe_key"], "other.co")

    def test_mx_uses_dig_and_caches(self):
        bin_dir = self.tmp / "bin"
        bin_dir.mkdir()
        log = self.tmp / "dig.log"
        (bin_dir / "dig").write_text(f"#!/bin/sh\necho \"$@\" >> {log}\n"
                                     "case \"$*\" in *'MX good.in'*) echo '10 mx.good.in.';; "
                                     "*'A web.in'*) echo '1.2.3.4';; esac\n")
        (bin_dir / "dig").chmod(0o755)
        old = os.environ["PATH"]
        os.environ["PATH"] = f"{bin_dir}{os.pathsep}{old}"
        try:
            with captured_stdout() as out:
                contacts.main(["mx", "good.in", "web.in", "none.in"])
            with captured_stdout():
                contacts.main(["mx", "good.in"])
        finally:
            os.environ["PATH"] = old
        self.assertEqual(json.loads(out.getvalue()), {"good.in": "mx", "none.in": "none", "web.in": "a"})
        self.assertEqual(sum("good.in" in ln for ln in log.read_text().splitlines()), 1, "second run uses the cache")

    def test_extract_command_with_links(self):
        rows = [{"url": "https://acme.in/contact", "text": "Mail: hello@acme.in\nTel: 022 4000 1234",
                 "links": [{"href": "mailto:export@acme.in?subject=hi"}, {"href": "tel:+912240001235"}]}]
        Path("pages.json").write_text(json.dumps(rows))
        with captured_stdout():
            contacts.main(["extract", "pages.json", "--links-field", "links", "--id-field", "url", "--country", "91",
                           "--out", "c.json", "--csv", "c.csv"])
        res = json.loads(Path("c.json").read_text())[0]
        self.assertEqual(sorted(e["email"] for e in res["emails"]), ["export@acme.in", "hello@acme.in"])
        self.assertEqual(sorted(p["phone"] for p in res["phones"]), ["+912240001234", "+912240001235"])
        self.assertEqual(res["domains"], ["acme.in"])
        self.assertEqual(len(list(csv.DictReader(Path("c.csv").read_text().splitlines()))), 4)


def make_xlsx(path, rows):
    strings, idx = [], {}

    def sid(s):
        if s not in idx:
            idx[s] = len(strings)
            strings.append(s)
        return idx[s]

    def cell(ref, v):
        if isinstance(v, (int, float)):
            return f'<c r="{ref}"><v>{v}</v></c>'
        return f'<c r="{ref}" t="s"><v>{sid(v)}</v></c>'

    sheet_rows = []
    for r, row in enumerate(rows, 1):
        cells = "".join(cell(f"{chr(65 + c)}{r}", v) for c, v in enumerate(row) if v is not None)
        sheet_rows.append(f'<row r="{r}">{cells}</row>')
    ns = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
    rel = 'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("xl/workbook.xml", f'<workbook {ns} {rel}><sheets><sheet name="Register" sheetId="1" r:id="rId1"/>'
                                      f'</sheets></workbook>')
        z.writestr("xl/_rels/workbook.xml.rels", '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/'
                                                 'relationships"><Relationship Id="rId1" Target="worksheets/sheet1.xml"'
                                                 ' Type="x"/></Relationships>')
        z.writestr("xl/worksheets/sheet1.xml", f"<worksheet {ns}><sheetData>{''.join(sheet_rows)}</sheetData></worksheet>")
        sst = "".join(f"<si><t>{s}</t></si>" for s in strings)
        z.writestr("xl/sharedStrings.xml", f"<sst {ns}>{sst}</sst>")


class TestXlsx(TempDir):
    def test_xlsx_to_csv_with_dropped_column_and_gaps(self):
        make_xlsx("reg.xlsx", [["Company Name", "Mobile no.", "Email id", "Reg no."],
                               ["Acme Shipping", "9876543210", "ops@acme.in", 1234],
                               ["Blue Lines", None, "info@blue.in", 77.0]])
        with captured_stdout():
            self.assertEqual(xlsx_to_csv.main(["reg.xlsx", "--drop-cols", "Mobile no.", "--out", "reg.csv"]), 0)
        rows = list(csv.reader(Path("reg.csv").read_text().splitlines()))
        self.assertEqual(rows, [["Company Name", "Email id", "Reg no."], ["Acme Shipping", "ops@acme.in", "1234"],
                                ["Blue Lines", "info@blue.in", "77"]])
        with captured_stdout() as out:
            xlsx_to_csv.main(["reg.xlsx", "--list"])
        self.assertEqual(out.getvalue().strip(), "1\tRegister")


# ---------------------------------------------------------------- gmail queries and templates

class TestGmailAndTemplates(TempDir):
    def test_gmail_queries(self):
        q = gmail_queries.build({"Google": ["google.com"], "Goldman Sachs": ["gs.com"], "Acme": ["acme.in", "acme.co"]},
                                "recruiter interview", after="2024/01/01", exclude=["news@acme.in"], chunk=2)
        self.assertEqual(sorted(q), ["ats", "dom_1", "dom_2", "linkedin", "names_1", "sent"])
        self.assertTrue(q["dom_1"].startswith("(from:(google.com OR gs.com) OR to:(google.com OR gs.com))"))
        self.assertIn("{recruiter interview}", q["dom_1"])
        self.assertIn("after:2024/01/01", q["dom_2"])
        self.assertIn("-from:(news@acme.in)", q["dom_2"])
        self.assertIn('"Goldman Sachs"', q["names_1"])
        self.assertIn("-from:(linkedin.com", q["names_1"])
        self.assertTrue(q["sent"].startswith("in:sent "))
        with captured_stdout():
            gmail_queries.main(["--preset", "faang", "--no-names", "--out", "q.json"])
        self.assertEqual(sorted(json.loads(Path("q.json").read_text())), ["dom_1"])

    def test_fill_template_chunks_and_checks(self):
        ids = [f"t{i}" for i in range(7)]
        Path("ids.json").write_text(json.dumps(ids))
        with captured_stdout():
            code = fill_template.main([str(SCRIPTS / "browser" / "gmail_threads.js"), "--set", "ids=@ids.json",
                                       "--set", "account=2", "--set", "saveAs=threads_{n}.json", "--chunk", "ids=3",
                                       "--out-dir", "js"])
        self.assertEqual(code, 0)
        files = sorted(Path("js").glob("*.js"))
        self.assertEqual([f.name for f in files], ["gmail_threads_01.js", "gmail_threads_02.js", "gmail_threads_03.js"])
        text = files[2].read_text()
        self.assertTrue(text.startswith("async () => {"), "the header comment is stripped")
        self.assertIn('"ids":["t6"]', text)
        self.assertIn('"account":2', text)
        self.assertIn('"saveAs":"threads_03.json"', text, "{n} becomes the chunk number")
        Path("bad.js").write_text("async () => { return __ARGS__ + __OTHER__; }\n")
        with self.assertRaises(ValueError):
            fill_template.main(["bad.js", "--set", "x=1"])

    @unittest.skipUnless(shutil.which("node"), "Node is not installed")
    def test_every_browser_script_is_valid_javascript_when_filled(self):
        for f in sorted((SCRIPTS / "browser").glob("*.js")):
            for args in (None, {"limit": 3}):
                code = fill_template.fill(f.read_text(), args, {}) if args else f.read_text()
                self.assertIsNone(fill_template.node_check(code), f"{f.name} with {args}")


class TestGmailTools(TempDir):
    def search_file(self, name, account, results, relevance=False):
        Path(name).write_text(json.dumps({"account": account, "results": results, "relevanceMode": relevance}))

    def test_pick_dedupes_drops_noise_and_reports_unfinished_searches(self):
        row = lambda th, people, d="Mon, 1 Dec 2026, 10:00": {"th": th, "s": people, "d": d, "sub": "x"}
        self.search_file("s1.json", 0, {
            "dom": {"q": "from:acme.in", "pages": ["p1 1–50 of 120 [900ms]"],
                    "rows": [row("t1", [["Priya", "priya@acme.in"], ["Me", "me@gmail.com"]]),
                             row("t2", [["Naukri", "alerts@naukri.com"], ["Me", "me@gmail.com"]]),
                             row("t3", [["LinkedIn", "inmail-hit-reply@linkedin.com"]]),
                             row("t4", [["Old", "old@acme.in"]], "Tue, Dec 3, 2023 at 2:05 PM")]},
            "sent": {"q": "in:sent acme", "pages": ["p1 1–2 of 2 [500ms]"], "rows": [row("t1", [["Me", "me@gmail.com"]])]}})
        with captured_stdout() as out:
            code = gmail_tools.main(["pick", "s1.json", "--own", "me@gmail.com", "--since", "2024-01-01", "--out", "w"])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(Path("w/thread_ids.json").read_text()), ["t1", "t3"],
                         "naukri-only and pre-2024 threads dropped; LinkedIn messages kept; t1 once")
        rep = json.loads(Path("w/pick_report.json").read_text())
        self.assertEqual(rep["dropped"], {"noise_senders": 1, "older_than_since": 1})
        self.assertEqual(rep["incomplete"], {"dom": 2}, "50 of 120 read: continue from page 2")
        self.assertEqual(json.loads(out.getvalue())["threads_found"], 4)
        self.search_file("s2.json", 2, {})
        with captured_stdout():
            self.assertEqual(gmail_tools.main(["pick", "s1.json", "s2.json", "--out", "w2"]), 1, "accounts must not mix")

    def test_flatten_rows_failures_and_dates(self):
        threads = [
            {"a": 0, "th": "t1", "subj": "Interview", "msgs": [
                {"fn": "Priya", "fe": "Priya@Acme.in", "d": "Mon, Dec 1, 2026 at 10:00 AM", "to": "me@gmail.com",
                 "body": "Call +91 98765 43210", "links": ["tel:+919876543210"]},
                {"fn": "Me", "fe": "me@gmail.com", "d": "Mon, 1 Dec 2026, 11:00", "body": "Thanks"}]},
            {"a": 0, "th": "t2", "err": "EMPTY status 200 length 10"},
            {"a": 0, "th": "t9", "subj": "old", "msgs": [{"fn": "X", "fe": "x@acme.in", "d": "3 Dec 2022", "body": "hi"}]},
        ]
        Path("r1.json").write_text(json.dumps(threads))
        Path("r2.json").write_text(json.dumps([threads[0]]))  # the same thread read twice
        with captured_stdout() as out:
            gmail_tools.main(["flatten", "r1.json", "r2.json", "--own", "me@gmail.com", "--since", "2024-01-01",
                              "--out", "w/messages.jsonl"])
        rows = read_jsonl("w/messages.jsonl")
        self.assertEqual([(r["mid"], r["fe"], r["date"], r["own"]) for r in rows],
                         [("0:t1:0", "priya@acme.in", "2026-12-01", False), ("0:t1:1", "me@gmail.com", "2026-12-01", True)])
        self.assertEqual(rows[0]["gmail"], "https://mail.google.com/mail/u/0/#all/t1")
        self.assertEqual(json.loads(Path("w/failed_ids_u0.json").read_text()), ["t2"])
        stats = json.loads(out.getvalue())
        self.assertEqual((stats["threads"], stats["messages"], stats["threads_older_than_since"]), (1, 2, 1))
        with captured_stdout():
            contacts.main(["extract", "w/messages.jsonl", "--text-field", "body", "--links-field", "links",
                           "--id-field", "mid", "--country", "91", "--out", "c.json"])
        self.assertEqual(json.loads(Path("c.json").read_text())[0]["phones"][0]["phone"], "+919876543210",
                         "flatten output feeds contacts.py directly")


class TestCommandLines(unittest.TestCase):
    def test_every_script_prints_help(self):
        for f in sorted(SCRIPTS.glob("*.py")):
            if f.name == "htmlkit.py":
                continue
            r = subprocess.run([sys.executable, str(f), "--help"], capture_output=True, text=True, timeout=60)
            self.assertEqual(r.returncode, 0, f"{f.name}: {r.stderr[-300:]}")
            self.assertIn("usage", r.stdout.lower(), f.name)


if __name__ == "__main__":
    unittest.main(verbosity=2)
