# LinkedIn and other social sites (read-only)

Social sites restrict accounts that behave like bots, and the user's account matters more than any dataset. In one
earlier session the agent first kept LinkedIn out of automated browsing. The user then allowed signed-in, read-only
use. The rules below are the version of that which kept the account safe.

## LinkedIn

**Try these sources first, in order:**
1. The company's own website: team, careers and contact pages.
2. A web search such as `site:linkedin.com/company <name>`, or `site:linkedin.com/jobs <role> <city>`. This gives
   public results without signing in.
3. LinkedIn's public company pages; many show the About section when signed out.
4. The user's signed-in LinkedIn, read-only, in a tab you open, after the user has said yes.

**What you may read:**
- Company pages: about, jobs and posts.
- Job searches and job ads.
- Post searches.
- One personal profile, only if the user names that person and asks.

`linkedin_page.js` skips profiles and people searches unless you pass `allowProfile: true`.

**What you must never do:** connect, message, follow, like, react, comment, repost, apply (including Easy Apply),
endorse, save, send InMail, export connections, or open many profiles.

**Pace:**
- One page every 10-20 seconds, with variation.
- At most 30-50 pages in a session, and one LinkedIn tab at a time.
- Stop at the first security check, captcha, "unusual activity" warning or sign-in wall (`linkedin_page.js` returns
  `blocked: true`). Tell the user, and do not retry that day.

**Useful URLs:**

| Page | URL |
|---|---|
| Company about | `https://www.linkedin.com/company/<slug>/about/` |
| Company jobs and posts | `/company/<slug>/jobs/`, `/company/<slug>/posts/` |
| Job search | `/jobs/search/?keywords=documentation%20executive%20mumbai&f_TPR=r604800` |
| One job ad | `/jobs/view/<id>/` |
| Post search | `/search/results/content/?keywords=hiring%20documentation&datePosted=%22past-week%22` |
| Company search | `/search/results/companies/?keywords=freight%20forwarder%20mumbai` |

In job searches, `f_TPR` filters by time posted: `r86400` is the past day, `r604800` the past week, `r2592000` the
past month. In post searches, `datePosted` takes `"past-24h"`, `"past-week"` or `"past-month"`.

**Changes seen live in December 2026 (`linkedin_page.js` handles both the old and the new layout):**
- **Job searches now redirect to LinkedIn's AI search** (`/jobs/search-results/`), which can ignore `location=`
  and search near the user's own location instead.
  - A Mumbai search came back as "Greater Hyderabad Area".
  - Put the city into `keywords`, and check `resultsHeader` in the extractor's output: it shows the area LinkedIn
    really searched.
- **Job cards** are `[componentkey="job-card-component-ref-<id>"]`, with lines for title, company, location and
  "Posted N days ago".
- **The About page** has no `<dl>` list any more. Each field is a label line ("Website", "Industry", "Company
  size", "Headquarters", "Type") followed by its value, and the extractor reads those lines.
- **Post search cards** no longer carry the post's id, so there is no post URL. Record the search URL, the author
  and the time ("10h", "2d") as the source.

**Reading a page.** Fill `browser/linkedin_page.js` with `fill_template.py`, open the page in your tab, wait 3-5
seconds, then run it.
- It returns `type`, plus `about`, `jobs`, `job` or `posts` depending on the page, plus `text` and `links`.
- LinkedIn's markup changes often, so every card also has `lines` (its visible text, line by line). Parse those
  when the named fields come back empty.
- For long result lists, run `autoscroll.js` first: `itemSelector` set to `[data-job-id]` or `[data-urn]`, and
  `maxScrolls` set to 5.

**Hiring signals for lead research:**
- Job ads, with title, date posted and location.
- "We're hiring" posts from the company page.
- The employee-count range on the About page.

Record the URL and date seen for each signal.

## Naukri (public, no sign-in)

- **Search URLs:** `https://www.naukri.com/<keyword>-jobs-in-<city>?jobAge=30`; page N is
  `.../<keyword>-jobs-in-<city>-N?jobAge=30`.
- **Reading:** `browser/naukri_jobs.js` returns the title, company, location, experience, salary, when posted, the
  description, tags and `nextUrl`. Wait 5-10 seconds between pages.
- **Agencies:** recruitment agencies post for unnamed clients (for example "Talent Corner", "Roots Recruitment",
  "Adecco", "SUCCESS HR"). Filter them by company name before using the ads as hiring signals.
- **Blocks:** if `blocked: true` (an Access Denied or captcha page), stop. Don't switch to headless Chrome to get
  around it.

## YouTube

- Every video watched while signed in goes into the user's watch history and changes their recommendations. Say so,
  and cap the session at about 15-25 videos.
- Read the title, description, chapters and transcript (the "Show transcript" panel) in the page. Never like,
  subscribe, comment or download videos.

## Instagram

- View posts and reels in the browser and describe them. Don't download media (it breaks the terms and copyright).
- Never open or touch direct messages. The user may have a messages tab open: leave it alone.

## Reddit

- Public threads are readable signed out; `old.reddit.com` pages are lighter.
- Read a few relevant threads and quote with links. Never vote, post or message.

## Discord

- Read a few key channels and threads in the browser and take notes.
- Don't mass-export servers: the terms forbid it and accounts get banned. Summarise instead.

## X (Twitter)

- Most content sits behind a sign-in wall and the rate limits are tight. Prefer other sources, or read single
  posts the user links to.
