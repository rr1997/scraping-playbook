"""Live checks against the real sites (network needed, about a minute): LeetCode's GraphQL API, the public GitHub
data, books.toscrape.com and quotes.toscrape.com (sites made for scraping practice). They catch the day a site
changes under us. Nothing here signs in anywhere.

    python3 tests/test_live.py          (or: python3 tests/run_all.py --live)
"""
from __future__ import annotations

import datetime
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from helpers import SCRIPTS, captured_stdout, read_jsonl  # noqa: E402

import leetcode  # noqa: E402
import polite_fetch  # noqa: E402

BOOKS = "https://books.toscrape.com/catalogue/category/books"


class Live(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="sp-live-"))
        self.cwd = os.getcwd()
        os.chdir(self.tmp)

    def tearDown(self):
        os.chdir(self.cwd)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_leetcode_tags_posts_and_problem_list(self):
        self.assertTrue(leetcode.tag_check("google")["filters"])
        bad = leetcode.tag_check("meta")
        self.assertFalse(bad["filters"], "LeetCode now filters by 'meta': update KNOWN_TAGS and the docs")
        since = (datetime.date.today() - datetime.timedelta(days=21)).isoformat()
        with captured_stdout() as out:
            code = leetcode.main(["discuss", "--tag", "google", "--since", since, "--max-pages", "3", "--content",
                                  "--out", "posts.jsonl"])
        self.assertEqual(code, 0)
        rows = read_jsonl("posts.jsonl")
        self.assertGreater(len(rows), 0, "no Google posts in three weeks: has the API changed?")
        self.assertTrue(all("google" in r["tags"] and r["date"] >= since for r in rows))
        self.assertTrue(all(r["url"].startswith("https://leetcode.com/discuss/post/") for r in rows))
        self.assertGreater(sum(1 for r in rows if r.get("content")), 0.8 * len(rows), json.loads(out.getvalue()))
        page = leetcode.gql(leetcode.PROBLEMS_Q, {"categorySlug": "", "limit": 100, "skip": 0, "filters": {}},
                            "problemsetQuestionList")["problemsetQuestionList"]
        self.assertEqual(len(page["questions"]), 100)
        self.assertGreater(page["total"], 3500)
        self.assertEqual(page["questions"][0]["titleSlug"], "two-sum")

    def test_github_company_lists_ratings_and_neetcode(self):
        with captured_stdout():
            self.assertEqual(leetcode.main(["company", "Google", "--period", "six-months", "--out", "g.json"]), 0)
            self.assertEqual(leetcode.main(["ratings", "--out", "r.json"]), 0)
            self.assertEqual(leetcode.main(["neetcode", "--out", "n.json"]), 0)
        g = json.loads(Path("g.json").read_text())
        self.assertGreater(len(g), 50)
        self.assertTrue(all(x["url"].startswith("https://leetcode.com/problems/") for x in g))
        self.assertGreater(len(json.loads(Path("r.json").read_text())), 2000)
        nc = json.loads(Path("n.json").read_text())
        self.assertEqual(sum(1 for x in nc if x["neetcode150"]), 150)
        self.assertIn("two-sum", {x["slug"] for x in nc})

    def test_polite_fetch_on_a_practice_site(self):
        with captured_stdout():
            polite_fetch.main([f"{BOOKS}/travel_2/index.html", "--item", "article.product_pod",
                               "--field", "title=h3 a@title", "--field", "price=.price_color",
                               "--field", "url=h3 a@href", "--out", "travel.jsonl"])
            polite_fetch.main([f"{BOOKS}/mystery_3/index.html", "--follow", r"mystery_3/page-\d+\.html$",
                               "--item", "article.product_pod", "--field", "url=h3 a@href", "--unique", "url",
                               "--out", "mystery.jsonl"])
        travel = read_jsonl("travel.jsonl")[0]["items"]
        self.assertEqual(len(travel), 11)
        self.assertTrue(all(x["price"].startswith("£") and x["url"].startswith("https://books.toscrape.com/catalogue/")
                            for x in travel))
        mystery = read_jsonl("mystery.jsonl")
        self.assertEqual(sum(len(r.get("items", [])) for r in mystery), 32)
        self.assertEqual(sum(1 for r in mystery if r.get("duplicate_of")), 1, "page-1.html repeats the index page")

    @unittest.skipUnless(shutil.which("node"), "Node is not installed")
    def test_headless_chrome_on_a_javascript_page(self):
        args = json.dumps({"item": ".quote", "fields": {"text": ".text", "author": ".author", "tags[]": ".tag"}})
        r = subprocess.run(["node", str(SCRIPTS / "chrome_extract.mjs"), "--url", "https://quotes.toscrape.com/js/",
                            "--js", str(SCRIPTS / "browser" / "extract_items.js"), "--args", args],
                           capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr[-500:])
        row = json.loads(r.stdout.splitlines()[0])
        self.assertTrue(row["ok"], row)
        self.assertEqual(row["result"]["found"], 10, "the quotes are drawn by JavaScript: plain HTTP would see none")
        self.assertTrue(row["result"]["items"][0]["author"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
