---
name: scraping-playbook
description: >-
  Collect data at volume from the web and from the user's own accounts with tested, standard-library scripts and
  site playbooks: LeetCode (Discuss interview posts, every problem, company-wise lists, ratings, NeetCode patterns,
  via the public GraphQL API and GitHub data), Gmail threads and contacts (read-only, in the user's signed-in
  Chrome), LinkedIn, Naukri, YouTube, Reddit and Discord (read-only, human pace), and any public website, sitemap or
  government register (polite crawling with robots.txt, caching, CSS-selector items, lead lists with checked emails).
  Use it whenever the user wants to scrape, crawl, mine, collect, gather, export or "get all" posts, questions, jobs,
  companies, contacts, prices or listings from a site or an inbox into CSV, JSON or a PDF, even if they never say
  "scrape" (for example "get every Google question asked on LeetCode", "find all recruiter emails in my Gmail",
  "list Mumbai freight forwarders that are hiring"). Not for a single fact that one web search answers.
---

# Scraping playbook

Proven ways to collect data at volume, taken from runs that worked:

- A 118-page ladder of Google LeetCode problems.
- 1,154 Discuss posts mined into 448 design questions by parallel agents.
- 89 recruiter contacts pulled from two Gmail inboxes.
- 418 researched freight-forwarder leads from public websites, plus 2,123 more from a government register.

Every script uses only the Python standard library or plain browser JavaScript, because PyPI and npm can be blocked.
Paths below are relative to this skill's folder.

## Ground rules

These rules protect the user's accounts and keep the data trustworthy. When one of them shapes the plan, say so in
a sentence.

1. **Use the cheapest door first.** A public API or dataset beats a web page. A plain HTTP request beats a browser.
   A throwaway headless browser beats the user's own Chrome, because signed-in browsing spends the user's account
   reputation.
2. **Stay read-only in signed-in accounts.** Never send, post, like, follow, connect, apply, accept, delete,
   archive, mark as read or change a setting.
   - The one exception is a setting that reading needs, such as Gmail's search sort. Tell the user when you change
     one.
3. **Work only in tabs you open.** Use your own tab, or an isolated browser context. Never use or close the user's
   tabs, and close yours when you finish.
4. **Go at human pace on signed-in sites, and stop at any check.**
   - LinkedIn: one page every 10-20 seconds, and a few dozen pages per session at most.
   - Gmail: three requests at a time.
   - At a security check, captcha, "unusual activity" warning or sign-in wall, stop and tell the user. Never try
     to get around one: no captcha solvers, stealth plugins, rotating proxies or faked identities.
5. **Be polite to public sites.**
   - Follow robots.txt; the scripts always do.
   - Space out requests: 1 second per site by default, longer if the site's Crawl-delay says so.
   - Cache pages, and slow down when a site answers 429 or 5xx.
6. **Handle people's data carefully.**
   - Collect only the fields the task needs, and keep the results private: not in git, and not pasted into other
     services.
   - Check every contact against the exact line it came from.
   - Delete temporary copies of private data, such as email bodies, when you finish.
   - Skip personal LinkedIn profiles unless the user names one person.
   - From government registers, take the published company email, not personal mobile numbers.
7. **Respect terms and copyright.** When a site bans bulk collection or the content is copyrighted (videos, paid
   content), read it in the browser and summarise it instead of downloading it, and tell the user why.

## Workflow

### 1. Pin down the deliverable

Write down these points before opening any site:
- what one row is, and its fields;
- the scope (companies, keywords, sites) and the time window;
- the rough volume;
- the output format (CSV, JSON, PDF or a short report).

Ask the user when an answer would change the approach. Give a time estimate up front, for example "about 1,200
posts, around 10 minutes".

### 2. Pick the door

| What you need | Door | Use |
|---|---|---|
| LeetCode posts, problems, company lists, ratings, patterns | public GraphQL API + GitHub data | `scripts/leetcode.py`, see `references/leetcode.md` |
| Public pages, sitemaps, registers, contact pages | plain HTTP | `scripts/polite_fetch.py`, `contacts.py`, `xlsx_to_csv.py`, see `references/websites-and-lists.md` |
| Public pages whose content is drawn by JavaScript | throwaway headless Chrome | `scripts/chrome_extract.mjs` + `scripts/browser/*.js` |
| The user's Gmail | the user's signed-in Chrome | `gmail_queries.py`, `browser/gmail_search.js`, `gmail_tools.py pick`, `browser/gmail_threads.js`, `gmail_tools.py flatten`, see `references/gmail.md` |
| LinkedIn, Naukri, YouTube, Reddit, Discord, Instagram | the user's Chrome or public pages | `browser/linkedin_page.js`, `browser/naukri_jobs.js`, see `references/linkedin-and-social.md` |
| Anything in the user's Chrome | Chrome DevTools MCP (`chrome-devtools-*` tools) | `scripts/fill_template.py`, see `references/chrome-devtools.md` |

- **Does the page need JavaScript?** It does if `polite_fetch.py --text` shows little of what the browser shows.
- **Look for the site's own JSON API first.** Load the page in Chrome and run `list_network_requests`. The JSON a
  page fetches for itself is usually easier and gentler to call than scraping its HTML; that is how LeetCode's
  GraphQL API was found.

### 3. Probe small, then check that the filter really filters

Run one page or one query first and read real rows. Then check for the things that go wrong silently:

- **A filter that does nothing.** LeetCode ignores tags it doesn't know and returns every post (Meta's tag is
  `facebook`). Gmail's "most relevant" sort drops matches.
- **A hidden cap.** LeetCode returns at most 3,000 results per Discuss query and at most 100 problems per request.
- **Duplicate pages.** `page-1.html` can be the same page as `index.html`.

Then estimate the full run and tell the user.

### 4. Collect into a raw file you can resume

Write raw results to disk as you go (JSON Lines, keyed by a stable id), so a re-run only fetches what is missing.
The scripts here already work this way. Keep raw data apart from cleaned data, and record counts and anything that
came back incomplete.

### 5. Turn text into structure

- **Fixed layouts (cards, rows, tables):** use CSS selectors with `polite_fetch.py --item/--field` or
  `browser/extract_items.js`.
- **Free text that needs judgement (interview posts, email bodies):** batch it and give the batches to parallel
  agents:
  1. `batch_prep.py` splits the text into batch files.
  2. One agent per batch extracts items under a strict JSON contract.
  3. `merge_results.py` combines the results.

  Read `references/extraction-agents.md` first; it has the contract and a prompt template.
- **Contacts:** `contacts.py extract`, which keeps every value with its source line.

### 6. Merge, de-duplicate and verify

- `merge_results.py` lists batches with no result and rows an agent skipped. Re-run those before you trust any
  totals.
- Group by a normalised key and keep the most common spelling.
- Check 5 random rows against the live page or email.
- For contacts:
  - drop no-reply addresses and the user's own;
  - check that each domain accepts mail with `contacts.py mx`;
  - reduce to one row per company with `contacts.py dedupe`.

### 7. Deliver and clean up

- Hand over the files with a short plain-language summary: counts, sources, date range, and what is missing and why.
- For a PDF, write HTML and print it with headless Chrome:
  `"<chrome>" --headless=new --no-pdf-header-footer --print-to-pdf=out.pdf page.html`.
- Close the tabs you opened and delete temporary private files. Never commit scraped personal data.

## Scripts

Each script prints `--help`. The Python scripts need Python 3.9 or later; `chrome_extract.mjs` needs Node 22 or
later and Chrome.

| Script | What it does |
|---|---|
| `leetcode.py` | `discuss` (resumable post search with bodies), `post`, `check-tag`, `problems`, `company`, `ratings`, `neetcode` |
| `polite_fetch.py` | Public pages to JSON Lines: robots.txt, delays, retries, cache, `--follow` for pagination, `--sitemap`, `--text/--links/--tables`, `--item/--field`, `--unique`, `--save-dir` |
| `htmlkit.py` | The HTML parser and CSS selectors behind `polite_fetch.py`; import it in your own code |
| `chrome_extract.mjs` | Runs a `browser/*.js` extractor on public URLs in a throwaway headless Chrome (images blocked, robots.txt respected) |
| `browser/extract_page.js` | Title, meta tags, main text, links and tables of the open page |
| `browser/extract_items.js` | Repeated items by CSS selector; same field syntax as `polite_fetch.py` |
| `browser/autoscroll.js` | Loads more of an infinite list, within limits |
| `browser/gmail_search.js`, `browser/gmail_threads.js` | Gmail searches, then whole threads through Gmail's print view |
| `browser/linkedin_page.js`, `browser/naukri_jobs.js` | Read-only readers for LinkedIn pages and Naukri search results |
| `fill_template.py` | Fills a browser script's `__ARGS__` and strips its header, ready to paste into `evaluate_script`; splits long id lists with `--chunk` |
| `gmail_queries.py` | Gmail search strings for a set of companies (domains, names, hiring systems, sent mail, LinkedIn messages) |
| `gmail_tools.py` | `pick` (search results to thread ids, noise dropped, unfinished searches reported), `flatten` (read threads to one row per message, ready for `contacts.py`) |
| `batch_prep.py`, `merge_results.py` | Batches for parallel extraction agents, then a checked merge |
| `contacts.py` | `extract` (emails and phones with their source lines), `mx` (does the domain accept mail), `dedupe` (one row per company) |
| `xlsx_to_csv.py` | Excel registers to CSV, with `--drop-cols` for columns you must not keep |

Field syntax for `--field` and `extract_items.js`:
- `name=css` takes the text of the first match.
- `name=css@attr` takes an attribute; `href` and `src` become absolute URLs.
- `name=@attr` takes an attribute of the item itself.
- `name[]=css` takes every match, as a list.

## Mistakes already made (and fixed)

- **A LeetCode tag that didn't filter.** The tag `meta` returned all 3,000 posts unfiltered. `leetcode.py discuss`
  now checks every tag first and refuses unknown ones.
- **Duplicate pages counted twice.** `page-1.html` repeated the index page, giving 52 "books" instead of 32.
  `polite_fetch.py` now flags pages whose visible text it has already seen, and `--unique url` drops repeated items.
- **Excel files read as web pages.** Their content type includes "xml". They are now treated as files and saved
  with `--save-dir`.
- **Fractional crawl delays ignored.** Python's built-in robots.txt parser only reads whole seconds, so a delay
  like `Crawl-delay: 0.5` was skipped. `polite_fetch.py` now reads the delay itself.
- **Chrome DevTools MCP limits.**
  - Every `navigate_page` or `new_page` reply lists all open tabs, about 10 KB with many tabs open. Navigate with
    `evaluate_script` (`location.href = ...`) instead.
  - `evaluate_script` times out after about 2 minutes, so split work into chunks.
  - `evaluate_script` cannot write files. Return small JSON, or pass `saveAs` to download the full result.
- **Gmail traps.**
  - The account number matters (`/mail/u/0/` is not `/mail/u/2/`).
  - The "most relevant" sort hides exact matches.
  - The print view needs Gmail's page key; `gmail_threads.js` reads it.
- **Numbers that only look like phone numbers.** Meeting dial-ins, job IDs, prices and the user's own number were
  being picked up. `contacts.py` filters them out and keeps each number's source line so a person can check it.
- **A headless Chrome run that hung for 45 seconds.** A timer that was never cleared kept the run alive after the
  work finished. `chrome_extract.mjs` now clears it.
- **LinkedIn changed its layout (December 2026).** Job searches now go to an AI search that can ignore the city in
  the URL (a Mumbai search returned Hyderabad jobs), the About page lost its field list, and post cards lost their
  links. `linkedin_page.js` reads both layouts and returns `resultsHeader`; check it, and put the city into the
  keywords.
- **Chrome DevTools tools timing out.** Chrome was waiting for someone to click "Allow remote debugging?". Ask the
  user first; restarting Chrome (with their go-ahead, open tabs saved) is the fallback. See
  `references/chrome-devtools.md`.
