// Run Gmail searches in the signed-in Gmail tab and list the matching threads (read-only: it only changes the
// URL hash, like typing in the search box). Open https://mail.google.com/mail/u/N/ in a tab you opened first.
// ARGS: queries ({key: "gmail search"}, e.g. from scripts/gmail_queries.py), maxPages (pages of up to 50 rows
// per query; keep queries x pages <= ~15 per call, calls time out at about 2 minutes), start (first page),
// saveAs (download the full result as JSON and return only counts), allowAnyHost (tests only).
// Returns {account, results: {key: {q, pages, rows}}, totals, relevanceMode}. Each row: th (thread id for
// gmail_threads.js), pt, s ([[name, email]...] of the people in the thread), sub, snip, d (date), n (count).
// If relevanceMode is true, Gmail is sorting by "most relevant" and drops matches: switch the search results
// sort to "Most recent" once (and tell the user you did), then run again.
async () => {
  const ARGS = Object.assign({ queries: {}, maxPages: 5, start: 1, saveAs: null, allowAnyHost: false },
    (typeof __ARGS__ !== 'undefined' ? __ARGS__ : {}));
  if (!ARGS.allowAnyHost && location.hostname !== 'mail.google.com') {
    return { error: 'Open Gmail (mail.google.com) in this tab first.' };
  }
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const vis = (e) => e && e.offsetParent !== null;
  const rows = () => [...document.querySelectorAll('tr.zA')].filter(vis);
  const ids = () => rows().map((r) => {
    const e = r.querySelector('[data-legacy-thread-id]');
    return e ? e.getAttribute('data-legacy-thread-id') : '';
  }).join(',');
  const label = () => {
    const l = [...document.querySelectorAll('.Dj')].find(vis);
    return l ? l.innerText.replace(/\s+/g, ' ').trim() : '';
  };
  const empty = () => {
    const m = document.querySelector('div[role=main]');
    return !!m && /No (messages|conversations) matched/i.test(m.innerText.slice(0, 3000));
  };
  const state = () => ids() + '|' + label() + '|' + empty();
  // Wait until the list stops changing (and has changed from `before`, unless that takes longer than fallbackMs).
  async function settle(before, fallbackMs) {
    const t0 = Date.now();
    let last = null;
    let since = 0;
    while (Date.now() - t0 < 30000) {
      await sleep(250);
      const has = rows().length > 0 || empty();
      const cur = state();
      if (cur !== last) { last = cur; since = Date.now(); continue; }
      if (has && Date.now() - since > 900 && (cur !== before || Date.now() - t0 > fallbackMs)) return Date.now() - t0;
    }
    return -1;
  }
  async function go(hash, fresh) {
    if (fresh) { // a throwaway search first, so the real one always produces a visible change
      const b = state();
      location.hash = '#search/zzqxjv+nonexistent+8723+qqv';
      await settle(b, 3000);
    }
    const before = state();
    location.hash = hash;
    return settle(before, fresh ? 12000 : 6000);
  }
  const relevance = () => [...document.querySelectorAll('[role=button],button')].some((b) => vis(b)
    && /Showing most relevant|most relevant/i.test(b.innerText || b.getAttribute('aria-label') || ''));
  const scrape = () => rows().map((r) => {
    const idEl = r.querySelector('[data-legacy-thread-id]');
    const dEl = r.querySelector('td.xW span[title]');
    return {
      th: idEl && idEl.getAttribute('data-legacy-thread-id'), pt: idEl && idEl.getAttribute('data-thread-id'),
      s: [...r.querySelectorAll('span[email]')].map((s) => [s.getAttribute('name') || s.innerText, s.getAttribute('email')]),
      sub: (r.querySelector('.bog') || {}).innerText || '', snip: ((r.querySelector('.y2') || {}).innerText || '').slice(0, 220),
      d: dEl ? dEl.getAttribute('title') : '', n: ((r.querySelector('.bx0') || {}).innerText || ''),
    };
  });
  const results = {};
  let relevanceMode = false;
  for (const [key, q] of Object.entries(ARGS.queries)) {
    const base = '#search/' + encodeURIComponent(q).replace(/%20/g, '+');
    const res = { q, pages: [], rows: [] };
    for (let p = ARGS.start; p < ARGS.start + ARGS.maxPages; p++) {
      const ms = await go(p === 1 ? base : base + '/p' + p, p === ARGS.start);
      const lab = label();
      const got = empty() ? [] : scrape();
      const rel = relevance();
      relevanceMode = relevanceMode || rel;
      res.pages.push(`p${p} ${lab} [${ms}ms]${rel ? ' RELEVANCE-MODE' : ''}`);
      res.rows.push(...got);
      const m = lab.match(/([\d,]+)\s*[–-]\s*([\d,]+)\s+of\s+([\d,]+|many)/i);
      if (!got.length || !m || (m[3] !== 'many' && +m[2].replace(/,/g, '') >= +m[3].replace(/,/g, ''))) break;
    }
    results[key] = res;
  }
  const account = (location.pathname.match(/\/mail\/u\/(\d+)/) || [])[1] || '0';
  const totals = Object.fromEntries(Object.entries(results).map(([k, v]) => [k, v.rows.length]));
  const out = { account: Number(account), results, totals, relevanceMode };
  window.__scrapeLast = out;
  if (ARGS.saveAs) {
    const blob = new Blob([JSON.stringify(out)], { type: 'application/json' });
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = ARGS.saveAs;
    document.body.appendChild(a);
    a.click();
    setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 5000);
    return { saved: ARGS.saveAs, bytes: blob.size, account: out.account, totals, relevanceMode };
  }
  return out;
}
