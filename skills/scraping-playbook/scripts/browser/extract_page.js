// Read the current page: title, meta tags, main text, links and tables.
// Use: paste as the `function` of the Chrome DevTools MCP tool evaluate_script, or fill __ARGS__ with
// scripts/fill_template.py, or run on public pages with scripts/chrome_extract.mjs.
// ARGS: root (CSS selector of the part to read; default <main> or the body), maxText, linkPattern (regex
// string), maxLinks, tables, maxTables, maxRows, saveAs (a file name: download the full result as JSON to the
// browser's download folder and return only a summary).
async () => {
  const ARGS = Object.assign({ root: null, maxText: 15000, linkPattern: null, maxLinks: 300, tables: true,
    maxTables: 20, maxRows: 300, saveAs: null }, (typeof __ARGS__ !== 'undefined' ? __ARGS__ : {}));
  const clean = (s) => (s || '').replace(/\u00a0/g, ' ').replace(/[ \t]+/g, ' ').replace(/\n\s*\n+/g, '\n').trim();
  const save = (data, name) => {
    const blob = new Blob([JSON.stringify(data)], { type: 'application/json' });
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = name;
    document.body.appendChild(a);
    a.click();
    setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 5000);
    return { saved: name, bytes: blob.size, where: "the browser's download folder (usually ~/Downloads)" };
  };
  const root = (ARGS.root && document.querySelector(ARGS.root)) || document.querySelector('main, [role=main]')
    || document.body;
  const meta = {};
  for (const m of document.querySelectorAll('meta[content]')) {
    const k = (m.getAttribute('name') || m.getAttribute('property') || '').toLowerCase();
    if (['description', 'og:title', 'og:description', 'og:type', 'og:site_name'].includes(k) && !(k in meta)) {
      meta[k] = m.content.trim();
    }
  }
  const rx = ARGS.linkPattern ? new RegExp(ARGS.linkPattern) : null;
  const seen = new Set();
  const links = [];
  for (const a of root.querySelectorAll('a[href]')) {
    const href = a.href;
    if (!href || href.startsWith('javascript:') || seen.has(href) || (rx && !rx.test(href))) continue;
    seen.add(href);
    links.push({ text: clean(a.innerText).slice(0, 200), href });
    if (links.length >= ARGS.maxLinks) break;
  }
  const tables = !ARGS.tables ? [] : [...root.querySelectorAll('table')].slice(0, ARGS.maxTables)
    .map((t) => [...t.rows].slice(0, ARGS.maxRows).map((r) => [...r.cells].map((c) => clean(c.innerText))))
    .filter((t) => t.length);
  const text = clean(root.innerText);
  const canon = document.querySelector('link[rel=canonical]');
  const result = { url: location.href, title: document.title, canonical: canon ? canon.href : null, meta,
    h1: clean((document.querySelector('h1') || {}).innerText || ''), text: text.slice(0, ARGS.maxText),
    textLength: text.length, links, tables };
  window.__scrapeLast = result;
  if (ARGS.saveAs) return { ...save(result, ARGS.saveAs), links: links.length, tables: tables.length, textLength: text.length };
  return result;
}
