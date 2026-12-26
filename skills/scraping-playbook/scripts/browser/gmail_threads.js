// Read whole Gmail threads by id (from gmail_search.js), read-only, through Gmail's own print view with the
// tab's sign-in: no API key and nothing is marked read or changed. Run in the signed-in Gmail tab.
// ARGS: ids (thread ids, the `th` of search rows; about 300 per call), account (the N in /mail/u/N/),
// concurrency (default 3; do not go higher), maxBody (characters kept per message), retries, retryMs,
// linkPattern (regex for links worth keeping), saveAs (download the result as JSON and return only counts),
// allowAnyHost (tests only).
// Returns [{a, th, subj, msgs: [{fn, fe, d, to, cc, rt, body, links}]}], or {a, th, err} for a thread that would
// not load (run those ids again later). Quoted replies are removed from bodies, so each message is its own text.
async () => {
  const ARGS = Object.assign({ ids: [], account: 0, concurrency: 3, maxBody: 6000, retries: 5, retryMs: 1500,
    linkPattern: 'linkedin\\.com/in/|^tel:|^mailto:|wa\\.me|calendly\\.com', saveAs: null, allowAnyHost: false },
  (typeof __ARGS__ !== 'undefined' ? __ARGS__ : {}));
  if (!ARGS.allowAnyHost && location.hostname !== 'mail.google.com') {
    return { error: 'Open Gmail (mail.google.com) in this tab first.' };
  }
  const ik = typeof GLOBALS !== 'undefined' && Array.isArray(GLOBALS) ? GLOBALS[9] : null;
  if (!ik) return { error: 'Gmail page key not found (GLOBALS[9]). Reload Gmail in this tab and try again.' };
  let policy = null;
  try {
    if (window.trustedTypes) {
      policy = trustedTypes.createPolicy('scrape' + Date.now() + Math.random().toString(36).slice(2), { createHTML: (s) => s });
    }
  } catch (e) { policy = null; }
  const toDoc = (html) => new DOMParser().parseFromString(policy ? policy.createHTML(html) : html, 'text/html');
  const BLOCK = new Set(['DIV', 'P', 'BR', 'TR', 'LI', 'TABLE', 'H1', 'H2', 'H3', 'H4', 'H5', 'H6', 'UL', 'OL', 'HR',
    'BLOCKQUOTE', 'SECTION', 'ARTICLE', 'HEADER', 'FOOTER', 'PRE']);
  const toText = (el) => {
    let out = '';
    const walk = (n) => {
      if (n.nodeType === 3) { out += n.nodeValue; return; }
      if (n.nodeType !== 1) return;
      const t = n.tagName;
      if (t === 'STYLE' || t === 'SCRIPT' || t === 'HEAD') return;
      if (t === 'TD' || t === 'TH') out += ' ';
      if (BLOCK.has(t)) out += '\n';
      for (const c of n.childNodes) walk(c);
      if (BLOCK.has(t)) out += '\n';
    };
    walk(el);
    return out.replace(/\u00a0/g, ' ').replace(/[ \t]+/g, ' ').replace(/\n\s*\n+/g, '\n').trim();
  };
  const parseAddr = (s) => {
    const m = s.match(/^(.*?)\s*<([^>]+)>\s*$/);
    return m ? [m[1].trim(), m[2].trim()] : ['', s.trim()];
  };
  const linkRx = new RegExp(ARGS.linkPattern, 'i');
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  async function one(th) {
    try {
      let html = '';
      let st = 0;
      for (let att = 0; att < ARGS.retries; att++) {
        const res = await fetch(`/mail/u/${ARGS.account}/?ik=${ik}&view=pt&search=all&th=${encodeURIComponent(th)}`,
          { credentials: 'include' });
        st = res.status;
        html = res.ok ? await res.text() : '';
        if (html.includes('class="message"')) break;
        await sleep(ARGS.retryMs * (att + 1));
      }
      if (!html.includes('class="message"')) return { a: ARGS.account, th, err: `EMPTY status ${st} length ${html.length}` };
      const doc = toDoc(html);
      const sb = doc.querySelector('.maincontent font[size="+1"] b') || doc.querySelector('.maincontent b');
      const msgs = [...doc.querySelectorAll('table.message')].map((m) => {
        const rows = [...m.querySelectorAll(':scope > tbody > tr')];
        const head = rows[0] ? [...rows[0].children] : [];
        const [fn, fe] = parseAddr(head[0] ? head[0].innerText || head[0].textContent : '');
        const rec = {};
        m.querySelectorAll('.recipient div').forEach((d) => {
          const t = d.textContent.trim();
          const k = (t.match(/^(To|Cc|Bcc|Reply-To):/i) || [])[1];
          if (k) rec[k.toLowerCase()] = t.slice(k.length + 1).trim();
        });
        const bodyEl = rows[rows.length - 1];
        const links = new Set();
        if (bodyEl) {
          bodyEl.querySelectorAll('a[href]').forEach((a) => {
            const h = a.getAttribute('href') || '';
            if (linkRx.test(h)) links.add(h.slice(0, 200));
          });
          bodyEl.querySelectorAll('.gmail_quote, blockquote, .gmail_extra, #divRplyFwdMsg, div[id^="divRplyFwdMsg"], '
            + '.yahoo_quoted, #appendonsend ~ *').forEach((q) => q.remove());
        }
        return { fn, fe, d: head[1] ? head[1].textContent.trim() : '', to: rec.to || '', cc: rec.cc || '',
          rt: rec['reply-to'] || '', body: bodyEl ? toText(bodyEl).slice(0, ARGS.maxBody) : '', links: [...links].slice(0, 15) };
      });
      return { a: ARGS.account, th, subj: sb ? sb.textContent.trim() : '', msgs };
    } catch (e) {
      return { a: ARGS.account, th, err: String(e).slice(0, 150) };
    }
  }
  const out = new Array(ARGS.ids.length);
  let next = 0;
  const workers = Array.from({ length: Math.max(1, Math.min(ARGS.concurrency, 3)) }, async () => {
    while (next < ARGS.ids.length) {
      const k = next++;
      out[k] = await one(ARGS.ids[k]);
    }
  });
  await Promise.all(workers);
  window.__scrapeLast = out;
  const failed = out.filter((x) => x && x.err).map((x) => x.th);
  if (ARGS.saveAs) {
    const blob = new Blob([JSON.stringify(out)], { type: 'application/json' });
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = ARGS.saveAs;
    document.body.appendChild(a);
    a.click();
    setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 5000);
    return { saved: ARGS.saveAs, bytes: blob.size, threads: out.length, failed };
  }
  return out;
}
