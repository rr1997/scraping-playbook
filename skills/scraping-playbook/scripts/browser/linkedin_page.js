// Read the LinkedIn page that is open in a tab you opened, read-only: company pages, job searches and job ads,
// post searches and posts. It never clicks, likes, follows, connects or messages.
// It stops at security checks and sign-in walls (blocked: true): tell the user and do not try to get around them.
// Personal profiles and people searches are skipped unless ARGS.allowProfile is true, which is only for one
// named person the user asked about.
// ARGS: maxText, limit (cards/posts), allowProfile, saveAs, allowAnyHost (tests only).
// Returns {type, url, title, h1, ...type-specific fields, text, links}. Selectors on LinkedIn change often, so
// every card also carries `lines` (its visible text, line by line) to fall back on.
async () => {
  const ARGS = Object.assign({ maxText: 12000, limit: 100, allowProfile: false, saveAs: null, allowAnyHost: false },
    (typeof __ARGS__ !== 'undefined' ? __ARGS__ : {}));
  const u = new URL(location.href);
  if (!ARGS.allowAnyHost && !/(^|\.)linkedin\.com$/.test(u.hostname)) return { error: 'Open a linkedin.com page in this tab first.' };
  const clean = (s) => (s || '').replace(/\u00a0/g, ' ').replace(/[ \t]+/g, ' ').replace(/\n\s*\n+/g, '\n').trim();
  const txt = (el) => (el ? clean(el.innerText || el.textContent) : '');
  const lines = (el, n = 8) => txt(el).split('\n').map((s) => s.trim()).filter(Boolean).slice(0, n);
  const first = (root, sels) => { for (const s of sels) { const e = root.querySelector(s); if (e && txt(e)) return e; } return null; };
  const path = u.pathname;
  const type = /^\/in\//.test(path) ? 'profile'
    : /^\/company\/[^/]+\/about/.test(path) ? 'company-about'
      : /^\/company\/[^/]+\/jobs/.test(path) ? 'company-jobs'
        : /^\/company\/[^/]+\/(posts|updates)/.test(path) ? 'company-posts'
          : /^\/company\//.test(path) ? 'company'
            : /^\/jobs\/view\//.test(path) ? 'job'
              : /^\/jobs\/(search|collections)/.test(path) ? 'job-search'
                : /^\/search\/results\/content/.test(path) ? 'post-search'
                  : /^\/search\/results\/companies/.test(path) ? 'company-search'
                    : /^\/search\/results\/(people|all)/.test(path) ? 'people-search'
                      : /^\/(posts|feed\/update)\//.test(path) ? 'post' : 'other';
  const bodyText = document.body ? document.body.innerText.slice(0, 3000) : '';
  if (/\/(checkpoint|authwall|uas\/login|login|signup)(\/|$)/.test(path)
    || /security verification|security check|sign in|sign up|log in|captcha/i.test(document.title)
    || /let.s do a quick security check|verify you.re a human/i.test(bodyText)) {
    return { type, url: location.href, blocked: true,
      stop: 'LinkedIn is showing a security check or sign-in wall. Stop, tell the user, and do not try to get around it.' };
  }
  if ((type === 'profile' || type === 'people-search') && !ARGS.allowProfile) {
    return { type, url: location.href, skipped: 'Personal profiles are not collected by default (privacy, and '
      + 'LinkedIn restricts accounts that read many profiles). Use allowProfile only for one person the user named.' };
  }
  const main = document.querySelector('main') || document.body;
  const heading = document.querySelector('main h1') || [...document.querySelectorAll('main h2')]
    .find((h) => txt(h) && !/notification/i.test(txt(h)));
  const out = { type, url: location.href, title: document.title, h1: txt(heading),
    name: clean(document.title.split(/[:|]/)[0]) };

  if (type === 'company-about' || type === 'company') {
    const about = {};
    main.querySelectorAll('dl').forEach((dl) => {
      let key = null;
      for (const el of dl.children) {
        if (el.tagName === 'DT') key = txt(el);
        else if (el.tagName === 'DD' && key) { about[key] = about[key] ? about[key] + ' | ' + txt(el) : txt(el); }
      }
    });
    // Since late 2026 the About page has no <dl>: each field is a label line followed by value lines.
    const all = clean(main.innerText).split('\n').map((s) => s.trim()).filter(Boolean);
    const start = all.indexOf('Overview');
    if (!Object.keys(about).length && start >= 0) {
      const LABELS = ['Website', 'Phone', 'Verified page', 'Industry', 'Company size', 'Headquarters', 'Type',
        'Founded', 'Specialties'];
      const STOP = /^(Interested in working with us|Locations|Affiliated pages|Show all|Ad Options)/i;
      let key = null;
      const overview = [];
      for (const line of all.slice(start + 1)) {
        if (STOP.test(line)) break;
        if (LABELS.includes(line)) { key = line; continue; }
        if (key) about[key] = about[key] ? about[key] + ' | ' + line : line;
        else overview.push(line);
      }
      if (overview.length) out.overview = overview.join(' ').slice(0, 3000);
    }
    out.about = about;
    const ov = [...main.querySelectorAll('section')].find((s) => /^\s*Overview/i.test(txt(s)));
    if (ov && !out.overview) out.overview = txt(ov.querySelector('p') || ov).slice(0, 3000);
  }
  if (type === 'job-search' || type === 'company-jobs') {
    const seen = new Set();
    out.jobs = [];
    // Late-2026 layout (/jobs/search-results/): each card is [componentkey="job-card-component-ref-<id>"] and its
    // lines are title, company, location, ..., "Posted N days ago". The AI search may ignore the location in the
    // URL, so the header (what LinkedIn actually searched) is returned too.
    const header = main.querySelector('[componentkey="searchResultsHeaderComponent"]');
    if (header) out.resultsHeader = lines(header, 3).join(' | ');
    for (const c of main.querySelectorAll('[componentkey^="job-card-component-ref-"]')) {
      const id = c.getAttribute('componentkey').replace('job-card-component-ref-', '');
      if (!id || seen.has(id)) continue;
      seen.add(id);
      const ls = lines(c, 12).map((l) => l.replace(/^Selected,\s*/, '').replace(/\s*\(Verified job\)$/, ''))
        .filter((l, i, all) => l && l !== all[i - 1]);
      out.jobs.push({ id, url: `https://www.linkedin.com/jobs/view/${id}/`, title: ls[0] || '', company: ls[1] || '',
        location: ls[2] || '', posted: (ls.find((l) => /^Posted /.test(l)) || '').replace(/^Posted /, ''), lines: ls.slice(0, 8) });
      if (out.jobs.length >= ARGS.limit) break;
    }
    for (const c of out.jobs.length ? [] : main.querySelectorAll('[data-job-id], [data-occludable-job-id], .job-card-container, li.jobs-search-results__list-item')) {
      const a = c.querySelector('a[href*="/jobs/view/"]');
      const id = c.getAttribute('data-job-id') || c.getAttribute('data-occludable-job-id')
        || (a && (a.href.match(/\/jobs\/view\/(\d+)/) || [])[1]);
      if (!id || seen.has(id)) continue;
      seen.add(id);
      out.jobs.push({ id, url: `https://www.linkedin.com/jobs/view/${id}/`,
        title: txt(first(c, ['.job-card-list__title--link strong', '.job-card-list__title', 'a[href*="/jobs/view/"]'])),
        company: txt(first(c, ['.artdeco-entity-lockup__subtitle', '.job-card-container__primary-description', '.job-card-container__company-name'])),
        location: txt(first(c, ['.artdeco-entity-lockup__caption', '.job-card-container__metadata-item', '.job-card-container__metadata-wrapper'])),
        lines: lines(c) });
      if (out.jobs.length >= ARGS.limit) break;
    }
  }
  if (type === 'job') {
    out.job = { title: out.h1,
      company: txt(first(main, ['.job-details-jobs-unified-top-card__company-name', 'a[href*="/company/"]'])),
      details: txt(first(main, ['.job-details-jobs-unified-top-card__primary-description-container', '.job-details-jobs-unified-top-card__tertiary-description-container'])),
      description: txt(first(main, ['#job-details', '.jobs-description__content', '.jobs-box__html-content'])).slice(0, 8000) };
  }
  if (type === 'post-search' || type === 'company-posts' || type === 'post') {
    const seen = new Set();
    out.posts = [];
    // Late-2026 search layout: cards are [componentkey^="expanded"][componentkey$="FeedType_FLAGSHIP_SEARCH"] and do
    // not carry the post's URN, so url stays null; keep the search URL as the source with author and time.
    for (const p of main.querySelectorAll('[componentkey^="expanded"][componentkey$="FeedType_FLAGSHIP_SEARCH"]')) {
      const ls = lines(p, 40);
      const t = ls.findIndex((l) => /^\d+\s?(s|m|h|d|w|mo|y|yr)s?\b/.test(l)); // "14h •", "3d • Edited •"; not "• 3rd+"
      const body = ls.slice(t >= 0 ? t + 1 : 1).filter((l) => !/^(Follow|Following|Connect|Message|Visit my website|View my services)$/.test(l));
      out.posts.push({ urn: null, url: null, source: location.href, author: ls[0] || '', time: t >= 0 ? ls[t].replace(/\s*•.*$/, '') : '',
        text: body.join('\n').slice(0, 1500), lines: ls.slice(0, 6) });
      if (out.posts.length >= ARGS.limit) break;
    }
    for (const p of out.posts.length ? [] : main.querySelectorAll('[data-urn*="urn:li:activity"], [data-id*="urn:li:activity"], .feed-shared-update-v2')) {
      const urn = (p.getAttribute('data-urn') || p.getAttribute('data-id') || '').match(/urn:li:activity:\d+/);
      const key = urn ? urn[0] : txt(p).slice(0, 80);
      if (!key || seen.has(key)) continue;
      seen.add(key);
      out.posts.push({ urn: urn ? urn[0] : null, url: urn ? `https://www.linkedin.com/feed/update/${urn[0]}/` : null,
        author: txt(first(p, ['.update-components-actor__title', '.update-components-actor__name', '.feed-shared-actor__name'])).split('\n')[0],
        time: txt(first(p, ['.update-components-actor__sub-description', '.feed-shared-actor__sub-description'])).split('\n')[0],
        text: txt(first(p, ['.update-components-text', '.feed-shared-update-v2__description', '.feed-shared-text'])).slice(0, 1500),
        lines: lines(p, 6) });
      if (out.posts.length >= ARGS.limit) break;
    }
  }
  if (type === 'company-search') {
    out.companies = [...main.querySelectorAll('a[href*="/company/"]')].map((a) => ({ name: txt(a).split('\n')[0],
      url: a.href.split('?')[0] })).filter((c, i, all) => c.name && all.findIndex((x) => x.url === c.url) === i).slice(0, ARGS.limit);
  }
  out.text = clean(main.innerText).slice(0, ARGS.maxText);
  const seen = new Set();
  out.links = [...main.querySelectorAll('a[href]')].map((a) => a.href.split('?')[0])
    .filter((h) => /linkedin\.com\/(company|jobs\/view|posts|feed\/update)\//.test(h) && !seen.has(h) && seen.add(h)).slice(0, 200);
  window.__scrapeLast = out;
  if (ARGS.saveAs) {
    const blob = new Blob([JSON.stringify(out)], { type: 'application/json' });
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = ARGS.saveAs;
    document.body.appendChild(a);
    a.click();
    setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 5000);
    return { saved: ARGS.saveAs, bytes: blob.size, type, jobs: (out.jobs || []).length, posts: (out.posts || []).length };
  }
  return out;
}
