# LeetCode

Everything below works from the terminal without signing in (checked live in December 2026). The scripts set a
normal browser user agent, because LeetCode's API refuses unknown clients.

## Contents
- What you can get
- Commands
- The GraphQL API and its traps
- Mining interview questions from Discuss (the proven pipeline)
- Joining the datasets into a ladder

## What you can get

| Data | Source | Command |
|---|---|---|
| Discuss posts (title, date, tags, views, full markdown) | `https://leetcode.com/graphql/` | `leetcode.py discuss`, `post` |
| Every problem: id, slug, difficulty, acceptance, paid flag, topic tags | GraphQL `questionList` | `leetcode.py problems` (about 4,150 problems, 50 s) |
| Problems asked by a company (frequency; 30 days, 3 months, 6 months, older, all) | GitHub `liquidslr/leetcode-company-wise-problems` | `leetcode.py company Google --period six-months` |
| Contest difficulty ratings (about 2,700 problems) | GitHub `zerotrac/leetcode_problem_rating` (MIT) | `leetcode.py ratings` |
| Pattern labels, NeetCode 150, Blind 75 | GitHub `neetcode-gh/leetcode` `.problemSiteData.json` (MIT) | `leetcode.py neetcode` |
| The user's own solved/attempted status | GraphQL `problemsetQuestionListV2`, signed in | in the user's Chrome only (see below) |

LeetCode's own company tags on problems need Premium. The liquidslr lists cover the same need for free. That repo
has no licence, so fetch the lists at run time and don't commit copies of them.

## Commands

```bash
S=<skill>/scripts
python3 $S/leetcode.py check-tag facebook          # always check a tag before relying on it
python3 $S/leetcode.py discuss --tag google --since 2026-06-01 --title-regex "interview|onsite|L4|L5" \
    --content --out data/google_posts.jsonl       # resumable: run it again to finish or extend
python3 $S/leetcode.py discuss --keywords "system design" --keywords "LLD" --tag amazon --since 2026-06-01 \
    --content --out data/amazon_design.jsonl      # one query per keyword x tag
python3 $S/leetcode.py problems --out data/problems.json
python3 $S/leetcode.py company --list | head      # folder names, e.g. Google, Amazon, Meta
python3 $S/leetcode.py company Google --period all --out data/google_all.csv
python3 $S/leetcode.py ratings --out data/ratings.json
python3 $S/leetcode.py neetcode --out data/neetcode.json
```

`discuss` prints a summary. Read its `incomplete_queries` field: a query listed there did not reach `--since`
(see the 3,000 cap below).

## The GraphQL API and its traps

- **Endpoint:** `POST https://leetcode.com/graphql/` with JSON `{query, variables, operationName}`.
  - Send a browser user agent and `referer: https://leetcode.com/discuss/`.
- **Discuss list:** `ugcArticleDiscussionArticles(orderBy: MOST_RECENT, keywords: [String]!, tagSlugs: [String!],
  skip, first)`.
  - Returns `totalNum`, `pageInfo.hasNextPage`, and `edges.node {title topicId slug createdAt hitCount tags {slug}}`.
  - Use 50 per page.
- **One post:** `ugcArticleDiscussionArticle(topicId) { content }`. The content is markdown.
  - The post's web page refuses plain HTTP (403), so always use the API.
- **Post URL:** `https://leetcode.com/discuss/post/<topicId>/<slug>/`.
- **Unknown tags are ignored silently.** You get every post, unfiltered. Checked: `meta` and `walmart` do nothing;
  the real tags are `facebook` and `walmart-labs`.
  - Others that work: `google`, `amazon`, `microsoft`, `apple`, `uber`, `cred`, `openai`, `phonepe`, `flipkart`,
    `atlassian`, `salesforce`, `adobe`, `linkedin`, `swiggy`, `zomato`, `razorpay`, `stripe`, `airbnb`,
    `databricks`, `rippling`, `anthropic`.
  - Check any new one with `check-tag`; `discuss` checks automatically.
- **3,000 results per query, at most.** `totalNum` reads 3000 and paging stops there. For Google that reaches back
  only to May 2024. To go further, split the query: one tag, plus one keyword per query (`onsite`, `phone screen`,
  `L4`, `system design`...). Then merge; `discuss` does this, and keeps the union of queries per post.
- **The problem list** (`questionList(categorySlug: "", limit, skip, filters: {})`) returns at most 100 per request,
  whatever `limit` you ask for.
- **Signed-in extras.** In the user's own Chrome on leetcode.com, the page's GraphQL calls include the user's
  status (`SOLVED`, `ATTEMPTED`, `TO_DO`). That is how an earlier ladder marked solved problems.
  - Read it with `evaluate_script` running `fetch('/graphql/', {method: 'POST', headers: {'content-type':
    'application/json'}, body: ...})` in that tab. The tab's cookies and the `csrftoken` cookie (send it as
    `x-csrftoken`) do the rest.
  - Return a compact result, or use `saveAs`.

## Mining interview questions from Discuss (the proven pipeline)

This is how 1,154 posts became 448 design questions and 191 topics, and how 1,086 L4/L5 posts became the coding
ladder.

1. **Collect.** Per company, run the company tag plus keyword queries (`interview`, `onsite`, `system design`,
   `LLD`, `machine coding`...), with `--since` set to the window (for example 6 months) and `--content`.
   - Keep posts whose title looks like an interview report: `--title-regex
     "interview|onsite|phone|screen|round|experience|loop|offer|L[3-7]|E[3-7]|SDE|SWE|design|HLD|LLD"`.
2. **Filter and batch.**

   ```bash
   python3 $S/batch_prep.py data/google_posts.jsonl --text content --keep title,date,url,tags \
       --min-chars 250 --require "asked|question|round|design|implement" --sort date --out-dir work
   ```

3. **Extract with parallel agents.** Run one agent per `work/batch_NN.jsonl`, using the template in
   `extraction-agents.md`.
   - For questions, ask for: `track` (HLD/LLD/MLSD/GenAI/Concepts or a coding pattern), `topic` (from a fixed list
     of canonical names), `q`, `details`, `company`, `level`, `round`, `difficulty` (E/M/H), `focus`, `follow_ups`.
   - For coding posts, also ask for the LeetCode slug when the author links one. `discuss_prep` found links with
     `leetcode\.com/problems/([a-z0-9-]+)` and `\b(?:lc|leetcode)\s*#?\s*(\d{1,4})\b`.
4. **Merge.**

   ```bash
   python3 $S/merge_results.py work --key topic --carry date,title,url --count-by company \
       --require topic,q --stopwords "design,a,an,the,system,service,app" --out data/questions
   ```

   - When the ML/GenAI track is thin, run a second, wider collection: 12 months, any company, ML/AI keywords.
   - For posts that cover several companies, re-check them with a stricter prompt that names the company for each
     round. Those results replace the earlier ones.
5. **Rank.** Order by how often and how recently a topic was asked, then by difficulty (asked twice or more, E/M
   first). Spot-check 5 topics against their source posts.

## Joining the datasets into a ladder

Join everything on the problem slug.
- `problems.json` gives difficulty, the paid flag and topic tags.
- The `company` CSV gives frequency for the company and period.
- `ratings.json` gives a contest rating for about 2,700 problems.
- `neetcode.json` gives the pattern and NeetCode 150 membership.

A ladder that worked:
- Group by pattern (NeetCode's pattern, else the first topic tag).
- Inside a pattern, order by contest rating where one exists, else by difficulty and acceptance.
- Cut rungs at rating bands (for example below 1400, 1400-1700, 1700-2000, above 2000).
- Weight by company frequency to choose what goes into a 30-day sheet.
