# Driving the user's Chrome (Chrome DevTools MCP)

The Chrome DevTools MCP tools (`chrome-devtools-*`: `list_pages`, `new_page`, `navigate_page`, `take_snapshot`,
`evaluate_script`, `list_network_requests`, `close_page`...) connect to the user's real Chrome, with its sign-ins.
That is what makes Gmail and LinkedIn readable, and also why the rules here matter. The user prefers their normal
Chrome over incognito, because their sign-ins live there.

If the tools are not loaded yet, search for them (`tool_search_tool` with `chrome-devtools`). If Chrome is not
reachable, ask the user to open it; don't start another browser with their profile.

## When the tools time out ("waiting for the browser connection")

Recent Chrome versions ask the user to approve each debugging connection with an "Allow remote debugging?" prompt.
If nobody clicks it, every call times out. While the prompt is open, Chrome can also refuse to quit ("User
cancelled").

1. **Ask the user to look for the prompt and click Allow.**
2. **If it stays stuck, restart Chrome, but only with the user's go-ahead.**
   - First save the open tabs: AppleScript can list the URL of every tab in every window.
   - Then stop Chrome (`kill <pid>`) and reopen it.
   - Reopen the saved tabs in their windows if Chrome doesn't restore them itself.
   - Sites may ask the user to sign in again afterwards (GitHub two-factor, company portals).
3. **Check that it worked:** a raw WebSocket to the URL in Chrome's `DevToolsActivePort` file should open within
   seconds.

## Tabs

- **Start with `list_pages`** to see what is open, and leave every existing tab alone.
- **Open your own tab** with `new_page`.
  - An `isolatedContext: "<task-name>"` gives the job its own cookie jar. The user signs in there once, and it
    stays separate from their everyday browsing.
  - Without an isolated context, the new tab shares the user's sign-ins.
- **Close your tabs** with `close_page` when the job is done.

## Navigating cheaply

- **Avoid repeated `navigate_page` and `new_page` calls with many tabs open.** Their replies list every open tab,
  about 10 KB each time. Navigate inside your tab with `evaluate_script` instead:
  `() => { location.href = "https://..." ; return true; }`, then wait a moment or call `wait_for`.
- **Use `take_snapshot` once** to learn the page structure (roles, text, uids), and `evaluate_script` for the
  extraction.

## Running the extractors

1. **Fill and trim the script:**
   `python3 <skill>/scripts/fill_template.py <skill>/scripts/browser/extract_items.js --args '{...}' --out work/x.js`.
   It fills `__ARGS__`, removes the header comments and checks the syntax with `node --check`.
2. **Paste it** as the `function` argument of `evaluate_script`. Every script is an `async () => {...}` function.
   - `evaluate_script` also has `sourcePath` (run a file) and `filePath` (save the result), but both only work inside
     the MCP server's configured workspace folders. Outside them you get "Access denied", so pasting is the
     dependable way.
3. **Keep results small:**
   - Return compact JSON.
   - For big results, set `saveAs: "name.json"`. The full result downloads to the browser's download folder and you
     get only a summary.
   - The last full result also stays in `window.__scrapeLast`. Page through it with
     `() => window.__scrapeLast.items.slice(100, 200)`.

## Limits worth knowing

- `evaluate_script` calls time out after about 2 minutes. Split long jobs into calls of 60-90 seconds and keep
  state on disk between calls.
- `evaluate_script` cannot write files (a `filePath` outside the MCP's own folders is refused). Use `saveAs`
  downloads, or return the data.
- The first screenshot after a navigation is often stale; take it again. Calls made in parallel on one page race,
  so do one thing at a time per tab.
- Screenshot and PDF files are written most reliably with the Chrome command line:
  `"/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" --headless=new --screenshot=out.png --window-size=1280,2000 URL`.
- A page that needs a sign-in in an isolated context: ask the user to sign in in that tab, then carry on. Never
  type the user's passwords.

## Finding a page's JSON API

1. Load the page in your tab and run `list_network_requests` (filter by `fetch`/`xhr`).
2. Open the promising requests with `get_network_request`: the URL, method, payload and response.
3. If the API works without the user's cookies, call it from the terminal (`polite_fetch.py --json`, or a small
   script like `leetcode.py`). If it needs them, call it with `fetch()` inside `evaluate_script` in your tab, at
   human pace.
