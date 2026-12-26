# Scraping playbook

An agent skill for GitHub Copilot CLI (and any agent that reads `SKILL.md` folders) that collects data from the web
and from your own accounts carefully: public APIs first, polite crawling, read-only in signed-in accounts, and
every number checked before it reaches you.

It is the playbook behind earlier projects:
- A 118-page ladder of Google LeetCode problems.
- 448 real system-design questions mined from 1,154 LeetCode Discuss posts.
- A recruiter directory pulled from Gmail.
- 418 researched freight-forwarder leads.

Every script uses only Python's standard library or plain browser JavaScript. Nothing comes from PyPI or npm.

<p align="center"><img src="docs/images/doors.png" alt="Pick the cheapest door: public API, then plain HTTP, then a throwaway headless Chrome, then your own Chrome read-only" width="420"></p>

## What it can do

| Area | What you get | How |
|---|---|---|
| **LeetCode** | Discuss interview posts with full text, every problem, company-wise lists, contest ratings, NeetCode patterns | Public GraphQL API and GitHub data, no sign-in |
| **Gmail** | Your threads with chosen companies, people and contacts, each phone number shown next to the line it came from | Your own Chrome, read-only; `gmail_tools.py` turns search results and threads into rows |
| **LinkedIn, Naukri and other social sites** | Company pages, job ads, posts; hiring signals with their source and date | Your Chrome, read-only, at human pace; public pages first |
| **Any website** | Items, text, tables and contacts from public pages, sitemaps and Excel registers | Polite HTTP, or a throwaway headless Chrome for pages built by JavaScript |

## Install

**GitHub Copilot CLI:**

```bash
git clone https://github.com/rr1997/scraping-playbook.git
copilot skill add ./scraping-playbook/skills     # registers the folder that holds the skill
copilot skill list                               # scraping-playbook should be listed
```

**Other agents:** copy `skills/scraping-playbook/` into the agent's skills folder (for Claude Code,
`~/.claude/skills/`).

**You need:**
- Python 3.9 or later.
- For the browser parts, Node 22 or later and Google Chrome.
- For the Chrome steps on signed-in sites, the [Chrome DevTools MCP](https://github.com/ChromeDevTools/chrome-devtools-mcp)
  server connected to your Chrome.

Then ask in plain words, for example:
- *"Get every LeetCode Discuss post from the last month about Google L4 interviews as a CSV."*
- *"Find all recruiter emails in my Gmail from Amazon and Uber since 2024. Show me the plan first."*
- *"Which of these 10 Mumbai freight forwarders are hiring documentation staff?"*
- *"Scrape every book in the Mystery category on books.toscrape.com."*

## How it works

<p align="center"><img src="docs/images/pipeline.png" alt="Seven steps: pin down the deliverable, pick the door, probe small, collect to a resumable file, turn text into structure, merge and verify, deliver and clean up" width="400"></p>

1. **Pin down the deliverable:** the fields of a row, the scope, the time window and the format. Ask when unclear.
2. **Pick the door:** the cheapest way in that works (the picture at the top).
3. **Probe small** and check the silent failures:
   - A filter that doesn't filter: LeetCode ignores tags it doesn't know.
   - A hidden cap: 3,000 results per query.
   - Duplicate pages: `page-1.html` can be the index page again.
4. **Collect into a file you can resume,** so a re-run only fetches what is missing.
5. **Turn text into structure.** Use CSS selectors for fixed layouts. Use batches and parallel agents for free text:

   <p align="center"><img src="docs/images/agents.png" alt="batch_prep.py splits posts into batches, one agent per batch writes results, merge_results.py checks and groups them" width="460"></p>

6. **Merge, de-duplicate and verify:**
   - Re-run batches an agent skipped.
   - Check that each email's domain accepts mail.
   - Spot-check 5 rows.
7. **Deliver and clean up:** CSV, JSON or PDF with a plain summary. Close your tabs and delete private copies.

## Ground rules

- **Read-only in your accounts.** Nothing is sent, posted, liked, connected, applied, deleted or marked as read.
- **Only tabs it opens.** Your own tabs are never touched.
- **Human pace on signed-in sites.** On LinkedIn, one page every 10-20 seconds and a few dozen pages at most.
- **Stop at any security check, captcha or sign-in wall,** and tell you. It never tries to get around one.
- **Polite to public sites.** It follows robots.txt, waits between requests and caches pages.
- **Careful with people's data.** It keeps only the fields the task needs and checks every contact against its
  source. Personal LinkedIn profiles are skipped unless you name the person.

## Use the scripts on their own

```bash
S=skills/scraping-playbook/scripts
python3 $S/leetcode.py check-tag facebook                    # Meta's LeetCode tag is "facebook"
python3 $S/leetcode.py discuss --tag google --since 2026-12-01 --content --out google.jsonl
python3 $S/leetcode.py company Google --period six-months --out google_6m.csv
python3 $S/polite_fetch.py https://books.toscrape.com/catalogue/category/books/mystery_3/index.html \
    --follow "mystery_3/page-\d+\.html$" --item article.product_pod \
    --field "title=h3 a@title" --field "price=.price_color" --field "url=h3 a@href" --unique url --out mystery.jsonl
node   $S/chrome_extract.mjs --url https://quotes.toscrape.com/js/ --js $S/browser/extract_items.js \
    --args '{"item": ".quote", "fields": {"text": ".text", "author": ".author"}}'
python3 $S/contacts.py extract pages.jsonl --text-field text --links-field links --id-field url --out contacts.json
```

Every script has `--help`. [`SKILL.md`](skills/scraping-playbook/SKILL.md) lists them all, and the
[reference pages](skills/scraping-playbook/references) cover each site in detail.

## Tests

```bash
python3 tests/run_all.py            # unit + browser, about 40 seconds
python3 tests/run_all.py --live     # plus the live checks against the real sites, about 1 more minute
```

| Stage | What it checks |
|---|---|
| **unit** (34 tests, offline) | **HTML toolkit:** CSS selectors, broken markup, 6,000-level nesting, text, links, tables. **Polite fetcher:** robots.txt (including unreachable ones and fractional Crawl-delay), retry after 429, giving up on 500, cache, pagination with duplicate pages, sitemaps, character sets, files. **LeetCode tool:** paging stops at the date limit, resumes after a failure, refuses ignored tags, reports the 3,000 cap; problems, company lists, ratings and NeetCode, against a fake API. **Batching and merging:** missing and skipped results. **Contacts:** real phone numbers kept; dial-ins, IDs, prices and your own number dropped; mail-domain check; de-duplication. **Gmail tools:** thread picking, noise dropped, unfinished searches, flattening to messages. **Also:** Excel reading, Gmail searches, template filling, and every script's `--help`. |
| **browser** (11 tests, headless Chrome on local stand-in pages) | **Fake Gmail** with real class names: paging, empty searches, the relevance warning; threads read three at a time, quotes removed, failures reported. **LinkedIn**, in both the old and the December 2026 layout: company, jobs and posts pages; profiles skipped; security checks stop the run. **Naukri:** job cards and block pages. **General:** infinite scroll, file downloads, the command line with robots.txt. |
| **live** (4 tests, network) | **LeetCode:** tag checks, recent Google posts with bodies, the problem list. **GitHub data:** company lists, ratings, NeetCode 150. **Practice site:** books.toscrape.com (11 Travel and 32 Mystery books, the duplicate page caught). **JavaScript page:** quotes.toscrape.com/js read with headless Chrome. |

**Checked in a real signed-in browser too (read-only, December 2026):**
- **LinkedIn:** three pages, which led to the parser updates for LinkedIn's new layout.
- **Gmail:** one search, with only the counts looked at: 50 threads on page one, each with an id, people, subject
  and date.

**The skill itself was evaluated with Anthropic's skill-creator.** The same four tasks were run by agents with and
without the skill; see [Evaluation](#evaluation).

## Evaluation

The skill was tested the way Anthropic's skill-creator recommends:
- Four realistic tasks.
- Each run by a fresh agent with the skill, and by another agent without it.
- Both graded against checks written before the runs.

| Task | With the skill | Without | Time with / without |
|---|---|---|---|
| Recent Google L4/L5 interview posts from LeetCode Discuss, as a CSV | 5/5 | 5/5 | 15 min / 30 min |
| Every Travel and Mystery book on books.toscrape.com, with average prices | 4/4 | 4/4 | 6 min / 5 min |
| A plan to pull recruiter threads from Gmail (plan only, inbox not opened) | 7/7 | 5/7 | 18 min / 19 min |
| A plan to check which five forwarders are hiring, using LinkedIn (plan only) | 7/7 | 7/7 | 11 min / 13 min |
| **All four** | **100%** | **93%** | **12.5 / 16.6 min on average** |

**What the numbers don't show:**
- **LeetCode:** without the skill, the agent had to discover LeetCode's API and write its own scraper, which took twice
  as long.
- **Gmail:**
  - Without the skill, the plan asked you to create a Gmail App Password, a credential you'd have to manage and
    revoke.
  - With the skill, the work stays read-only in your own Chrome tab, and every phone number is checked against the
    line it came from.
- **The data tasks:** these pass either way, because a strong model can scrape a practice site or call an API on its
  own. The skill adds speed, the safety rules and the traps it already knows: ignored LeetCode tags, the 3,000-result
  cap, duplicate pages, and LinkedIn's December 2026 changes.

The tasks and their checks are in [`skills/scraping-playbook/evals/`](skills/scraping-playbook/evals).

## Folder map

```
skills/scraping-playbook/
  SKILL.md                 the skill: rules, workflow, scripts, past mistakes
  references/              one page per site: leetcode, gmail, linkedin-and-social, websites-and-lists,
                           chrome-devtools (driving your Chrome), extraction-agents (batches + parallel agents)
  scripts/                 leetcode.py, polite_fetch.py, htmlkit.py, contacts.py, xlsx_to_csv.py,
                           batch_prep.py, merge_results.py, gmail_queries.py, gmail_tools.py, fill_template.py,
                           chrome_extract.mjs
  scripts/browser/         extract_page, extract_items, autoscroll, gmail_search, gmail_threads,
                           linkedin_page, naukri_jobs (run in a browser tab)
  evals/                   the four test tasks and what a good result looks like
tests/                     run_all.py, test_unit.py, browser_test.mjs, test_live.py, fixtures/ (stand-in pages)
docs/                      diagrams (D2) and the script that renders them
```

## Data sources and thanks

- **LeetCode's public GraphQL API:** Discuss posts and the problem list.
- **[liquidslr/leetcode-company-wise-problems](https://github.com/liquidslr/leetcode-company-wise-problems):**
  company-wise lists. That repo has no licence, so the lists are fetched when you run the script and never copied
  here.
- **[zerotrac/leetcode_problem_rating](https://github.com/zerotrac/leetcode_problem_rating) (MIT):** contest
  ratings.
- **[neetcode-gh/leetcode](https://github.com/neetcode-gh/leetcode) (MIT):** pattern labels, NeetCode 150 and
  Blind 75.
- **[books.toscrape.com](https://books.toscrape.com) and [quotes.toscrape.com](https://quotes.toscrape.com):**
  sites made for scraping practice, used by the live tests.

## Licence

[MIT](LICENSE). Use it responsibly: follow each site's terms, and keep other people's data private.
