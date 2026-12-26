# Public websites, registers and lead lists

## Contents
- Recipes for polite_fetch.py
- Finding where the data really is
- Pages that need JavaScript
- Lead lists (companies and contacts)
- Public registers and files
- Job boards

## Recipes for polite_fetch.py

```bash
S=<skill>/scripts
# items on one page (each product, row, result card)
python3 $S/polite_fetch.py "https://books.toscrape.com/catalogue/category/books/travel_2/index.html" \
    --item "article.product_pod" --field "title=h3 a@title" --field "price=.price_color" \
    --field "url=h3 a@href" --out data/travel.jsonl

# follow pagination; --unique drops items already seen (page-1.html is often the index page again)
python3 $S/polite_fetch.py START_URL --follow "page-\d+\.html$" --max 100 --item ... --unique url --out data/all.jsonl

# visit every detail page found on list pages: first collect the URLs, then fetch them
python3 -c "import json;[print(i['url']) for l in open('data/all.jsonl') for i in json.loads(l).get('items',[])]" > urls.txt
python3 $S/polite_fetch.py --urls urls.txt --field "upc=table tr:nth-child(1) td" --field "title=h1" \
    --field "desc=article.product_page > p" --out data/details.jsonl

# a site's contact and about pages from its sitemap, with text and links (emails and phones come next)
python3 $S/polite_fetch.py --sitemap https://acme.in/sitemap.xml --match "contact|about|team" --text --links \
    --out data/acme_pages.jsonl
python3 $S/contacts.py extract data/acme_pages.jsonl --text-field text --links-field links --id-field url \
    --country 91 --out data/acme_contacts.json --csv data/acme_contacts.csv

# a JSON API the page itself uses
python3 $S/polite_fetch.py "https://example.com/api/items?page=1" --json --out data/api.jsonl
```

- **Output rows** carry `status`, `from_cache` and `error`. Re-runs are served from the cache
  (`.cache/polite_fetch`); delete the folder to fetch fresh copies.
- **Robots.txt.** A page the site disallows shows `skipped: disallowed by robots.txt`. Accept it; don't change
  the user agent to get around it.
- **Persistent 403 or 429.** The site doesn't want automated visits. Slow down (`--delay 5`) or stop, and tell the
  user. Don't switch to headless Chrome to get past a block.
- **Selectors.** `+` and `~` (sibling selectors) are not supported. Select the parent instead, or use
  `:nth-child(N)`. The browser scripts support full CSS.

## Finding where the data really is

1. **View the source.** `polite_fetch.py URL --text` shows the HTML text. If the data is there, use selectors.
2. **Look for a JSON API.** Open the page in Chrome, run `list_network_requests`, then `get_network_request` on the
   JSON calls. Many sites load their lists from a JSON API that takes `page`/`offset` parameters; call that
   directly with `--json`. This is how LeetCode's GraphQL API was found.
3. **Look for a sitemap.** Try `/sitemap.xml`, or the `Sitemap:` line in `/robots.txt`. A sitemap lists every page
   once, which beats crawling.
4. **Use the site's own search,** if it has a results page with stable URLs.

## Pages that need JavaScript

If the text you need is missing from `--text` but visible in Chrome, the page draws it with JavaScript. Use a
throwaway headless Chrome; it carries no sign-in and no history.

```bash
node $S/chrome_extract.mjs --urls urls.txt --js $S/browser/extract_items.js \
    --args '{"item": ".quote", "fields": {"text": ".text", "author": ".author", "tags[]": ".tag"}}' \
    --delay-ms 2000 --wait-ms 1500 --out data/quotes.jsonl
```

- It respects robots.txt and blocks images and fonts.
- `--wait-ms` gives the page time to draw after loading. For infinite lists, run `browser/autoscroll.js` first,
  in the user's Chrome or in your own script built on `chrome_extract.mjs`.

## Lead lists (companies and contacts)

This is the pipeline that produced 418 researched freight-forwarder leads.

1. **Split the research** by region or source, one research agent each.
   - Each agent writes a CSV with this exact header:
     `company,segment,city,area,website,email,email_source,phone,contact_person,services,hook,hook_source,size_signal,intent_signal,fit,notes`
   - Every email, hook and signal needs its source URL. A claim without a source is left out.
2. **Merge:** `contacts.py dedupe all.csv --out leads.csv`.
   - The key is the website domain, else the company email domain, else the company name with words like "Pvt
     Ltd" removed.
   - Free-mail and directory sites (gmail.com, justdial.com, linkedin.com...) never count as a company domain.
3. **Check emails:** `contacts.py mx --from leads.csv`. A domain with no mail server (neither MX nor A record)
   can't receive email; move those rows to a call list.
4. **Score:** fit (High 3, Medium 2, Low 1) + buying signal (a recent job ad for the exact work = 2, another
   signal = 1) + 1 for the region the user can visit. P1 is 5 or more. Keep the formula in the README of the output.
5. **Write openers carefully:** one true line per company from its public page, with the source link kept next to
   it. Show the drafts to the user; never send email from the scraping session.

## Public registers and files

- **Download the file:** `polite_fetch.py URL --save-dir data/raw`. PDFs and Excel files are saved, never parsed
  as pages.
- **Excel to CSV:** `xlsx_to_csv.py register.xlsx --drop-cols "Mobile no." --out register.csv`.
  - Drop columns the task doesn't need, personal mobile numbers above all. Under India's DPDP Act, data a
    government publishes is exempt from consent, but using only what the task needs is still the rule.
- **Example:** DG Shipping's register of multimodal transport operators. It has company name, email, registration
  number and status, but no city.
- **Keep the source URL and download date** with the data.

## Job boards

See `linkedin-and-social.md` for Naukri and LinkedIn Jobs. Other boards (Indeed, Glassdoor, foundit) usually
forbid scraping and block it. Prefer the companies' own careers pages, or ATS pages: Greenhouse
(`boards-api.greenhouse.io/v1/boards/<company>/jobs`), Lever (`api.lever.co/v0/postings/<company>`) and Ashby
publish public JSON for job ads.
