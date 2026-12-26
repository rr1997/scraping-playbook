// Pull repeated items (cards, rows, results) out of the current page with CSS selectors.
// ARGS: item (CSS selector of one item, required), fields ({name: spec}), scope (CSS selector to search in),
// limit, saveAs (download the full result as JSON and return a summary).
// Field spec, same as scripts/htmlkit.py:  "css" = text of the first match, "css@attr" = an attribute (href and
// src are absolute), "@attr" = the item's own attribute, "css@html" = inner HTML; a name ending in [] = every
// match as a list. Example:
//   {"item": "article.product_pod", "fields": {"title": "h3 a@title", "price": ".price_color",
//    "url": "h3 a@href", "rating": "p.star-rating@class"}}
async () => {
  const ARGS = Object.assign({ item: null, fields: {}, scope: null, limit: 1000, saveAs: null },
    (typeof __ARGS__ !== 'undefined' ? __ARGS__ : {}));
  if (!ARGS.item) return { error: 'ARGS.item (a CSS selector) is required' };
  const clean = (s) => (s || '').replace(/\s+/g, ' ').trim();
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
  const parse = (spec) => {
    const m = String(spec).trim().match(/^(.*?)@([\w:-]+)$/);
    return m ? [m[1].trim(), m[2].toLowerCase()] : [String(spec).trim(), 'text'];
  };
  const value = (el, attr) => {
    if (attr === 'text') return clean(el.innerText || el.textContent);
    if (attr === 'html') return el.innerHTML.slice(0, 5000);
    if ((attr === 'href' || attr === 'src') && el[attr]) return el[attr];
    return el.getAttribute(attr);
  };
  const scope = ARGS.scope ? document.querySelector(ARGS.scope) : document;
  if (!scope) return { error: `scope ${ARGS.scope} not found`, url: location.href };
  const specs = Object.entries(ARGS.fields).map(([name, spec]) => {
    const many = name.endsWith('[]');
    return [many ? name.slice(0, -2) : name, many, ...parse(spec)];
  });
  const nodes = [...scope.querySelectorAll(ARGS.item)];
  const items = nodes.slice(0, ARGS.limit).map((it) => {
    const o = {};
    for (const [name, many, css, attr] of specs) {
      const targets = !css ? [it] : many ? [...it.querySelectorAll(css)] : [it.querySelector(css)].filter(Boolean);
      const vals = targets.map((t) => value(t, attr)).filter((v) => v !== null && v !== '');
      o[name] = many ? vals : (vals.length ? vals[0] : null);
    }
    return o;
  });
  const result = { url: location.href, title: document.title, found: nodes.length, items };
  window.__scrapeLast = result;
  if (ARGS.saveAs) return { ...save(result, ARGS.saveAs), found: nodes.length, returned: items.length };
  return result;
}
