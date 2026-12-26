# Gmail (the user's own mail, read-only)

This is for the user's own mailbox only, with their go-ahead: recruiter threads, offers, invoices, orders,
receipts. It runs inside the user's signed-in Chrome tab, so it needs no API key and no password. Nothing is sent,
deleted, archived, labelled or marked as read.

## Steps

1. **Open Gmail in a new tab of your own.** Use `new_page` with `https://mail.google.com/mail/u/0/`.
   - If the user has several accounts, `u/0`, `u/1`, `u/2`... are different inboxes. Check the account shown on
     the page, and ask which ones to search.
2. **Build the searches.**

   ```bash
   python3 <skill>/scripts/gmail_queries.py --preset faang --company PhonePe=phonepe.com \
       --after 2023/01/01 --out work/queries.json
   ```

   Each key is one search:
   - `dom_N`: mail from or to the company domains, with the topic words (recruiting by default).
   - `names_N`: the company names with recruiter words, not from job boards. This catches agency recruiters.
   - `ats`: mail from hiring systems (Greenhouse, Lever, Workday...).
   - `sent`: what the user sent.
   - `linkedin`: LinkedIn message notifications.
3. **Run the searches.**

   ```bash
   python3 <skill>/scripts/fill_template.py <skill>/scripts/browser/gmail_search.js \
       --set queries=@work/queries.json --set maxPages=5 --out work/search.js
   ```

   Paste the contents of `work/search.js` as the `function` of `evaluate_script` in your Gmail tab.
   - Keep each call to about 15 page loads (queries x pages), because calls time out at about 2 minutes. Split the
     query file, or use `--set start=6` to continue.
   - An empty search takes about 12 seconds; that is normal.
   - If `relevanceMode` is true, Gmail is sorting by "most relevant" and hides exact matches. Switch the search
     results sort to "Most recent" once, tell the user you did, and run again.
4. **Pick threads.**

   ```bash
   python3 <skill>/scripts/gmail_tools.py pick ~/Downloads/search_u0*.json --own <the user's address> \
       --since 2024-01-01 --out work/u0
   ```

   - It combines the rows from every search and de-duplicates them by thread.
   - It drops threads whose other senders are all job boards, newsletters or course sites. LinkedIn is kept,
     because recruiters' InMails arrive from it. Add more noise domains with `--noise-file`.
   - It writes `thread_ids.json`, and a report with the threads each search found (that count goes in your
     summary).
   - The report also lists searches that stopped early, with the page to continue from. Run `gmail_search.js`
     again with `start` set to that page.
5. **Read the threads, about 300 per call.**

   ```bash
   python3 <skill>/scripts/fill_template.py <skill>/scripts/browser/gmail_threads.js \
       --set ids=@work/u0/thread_ids.json --set account=0 --set saveAs=threads_u0_{n}.json \
       --chunk ids=300 --out-dir work/js
   ```

   - Run each file in turn. `{n}` becomes the chunk number, so each download has its own name. With `saveAs`, the
     full result downloads to the browser's download folder and only counts come back to you. Move the downloads
     into a private work folder (for example `$TMPDIR/<task>/`). Chrome may ask once to allow multiple downloads.
   - Threads that fail (`err: EMPTY ...`) are listed in `failed`. Run those ids again a minute later.
   - The script reads three threads at a time; don't raise that.
6. **Analyse.**
   - Flatten the downloads into one row per message:

     ```bash
     python3 <skill>/scripts/gmail_tools.py flatten ~/Downloads/threads_u0_*.json --own <the user's address> \
         --since 2024-01-01 --out work/messages.jsonl
     ```

     Each row has `mid`, `subj`, `fn`/`fe` (from name and email), `date`, `to`, `cc`, `rt` (reply-to), `body`
     (without quoted replies), `links` (LinkedIn profile, tel:, mailto:, Calendly, WhatsApp), `own` (the user
     wrote it) and a `gmail` link. Threads that failed to load are listed in `failed_ids_u<N>.json`.
   - Get contacts with `contacts.py extract work/messages.jsonl --text-field body --links-field links --id-field
     mid --own <the user's addresses and numbers>`.
   - Classify each thread: a recruiter conversation, automated application mail, a LinkedIn notification, or the
     user's own outreach.
   - Match applications to outcomes by job id, where one exists.
7. **Verify.**
   - Every phone number and email must appear in its `line`.
   - Check 5 threads by opening them in Gmail.
   - Say how each location was found (signature, out-of-office note, or the job location) and mark guesses.
8. **Clean up.**
   - Delete the downloaded thread files and temporary copies of email bodies.
   - Close your Gmail tab.
   - Tell the user that everything was read-only, and that any report contains other people's details and should
     stay private.

## Search syntax that matters

- `from:(a.com OR b.com)` and `to:(...)`: a domain matches every address at that domain.
- `{word1 "two words" word3}` means any of these (OR). A plain space means AND.
- `-category:promotions`, `in:sent`, `after:2024/01/01`, `before:2025/01/01`, `has:attachment`, `filename:pdf`.
- Quoted phrases match exactly. A very long search may be cut off silently, so keep each one to about 15 domains
  (`gmail_queries.py` already splits them).

## How it works, in case Gmail changes

- **The search list.** Rows are `tr.zA`.
  - Thread id: `[data-legacy-thread-id]`. People in the thread: `span[email]`. Subject: `.bog`. Snippet: `.y2`.
    Date: `td.xW span[title]`. Message count: `.bx0`.
  - The counter "1–50 of 230" is the first visible `.Dj`.
  - Pages are `#search/<query>/p2`.
  - Before each search, the script runs a throwaway search, so that it can see the list change.
- **Whole threads.** The script uses Gmail's print view,
  `/mail/u/N/?ik=<page key>&view=pt&search=all&th=<thread id>`, fetched with the tab's own cookies.
  - The page key is `GLOBALS[9]`.
  - Each message is a `table.message`: row 1 is the sender and date, `.recipient div` holds To/Cc/Reply-To, and the
    last row is the body. `.gmail_quote` and `blockquote` are removed.
  - Gmail enforces Trusted Types, so the HTML is parsed through a policy of the script's own.
- **When something stops working.** Take one `take_snapshot` of the search page or one print view, compare it with
  the selectors above, and fix the script. Don't fall back to clicking through threads one by one.
