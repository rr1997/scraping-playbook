// Read the job cards on a Naukri search results page (public; no sign-in needed). Open a search URL first:
//   https://www.naukri.com/{keyword}-jobs-in-{city}?jobAge=30      page N: .../{keyword}-jobs-in-{city}-N?jobAge=30
// ARGS: limit, saveAs. Returns {url, page, jobs: [...], nextUrl, blocked}. Wait 5-10 seconds between pages.
// Recruitment agencies post many ads for unnamed clients: filter them out by company name afterwards.
async () => {
  const ARGS = Object.assign({ limit: 100, saveAs: null }, (typeof __ARGS__ !== 'undefined' ? __ARGS__ : {}));
  const txt = (el) => (el ? (el.innerText || el.textContent || '').replace(/\s+/g, ' ').trim() : '');
  const body = document.body ? document.body.innerText.slice(0, 4000) : '';
  if (/access denied|verify you are (a )?human|captcha|unusual traffic/i.test(document.title + ' ' + body)) {
    return { url: location.href, blocked: true, stop: 'The site is showing a block or check page. Stop and tell the user.' };
  }
  const cards = [...document.querySelectorAll('.srp-jobtuple-wrapper, article.jobTuple, .cust-job-tuple')];
  const seen = new Set();
  const jobs = [];
  for (const c of cards) {
    const card = c.closest('.srp-jobtuple-wrapper') || c;
    if (seen.has(card)) continue;
    seen.add(card);
    const t = card.querySelector('a.title');
    jobs.push({
      title: txt(t), url: t ? t.href : null, jobId: card.getAttribute('data-job-id'),
      company: txt(card.querySelector('.comp-name, a.subTitle')),
      location: txt(card.querySelector('.locWdth, .loc-wrap, .location, .loc')),
      experience: txt(card.querySelector('.expwdth, .exp-wrap, .experience, .exp')),
      salary: txt(card.querySelector('.sal-wrap, .salary, .sal')),
      posted: txt(card.querySelector('.job-post-day, .postedDate, .job-post-day-ago')),
      description: txt(card.querySelector('.job-desc, .job-description, .ellipsis.job-desc')),
      tags: [...card.querySelectorAll('.tags-gt li, ul.tags li, .tag-li')].map(txt).filter(Boolean),
    });
    if (jobs.length >= ARGS.limit) break;
  }
  const u = new URL(location.href);
  const m = u.pathname.match(/^(.*?)(?:-(\d+))?$/);
  const page = m && m[2] ? Number(m[2]) : 1;
  u.pathname = `${m[1]}-${page + 1}`;
  const result = { url: location.href, page, jobs, nextUrl: jobs.length ? u.href : null, blocked: false };
  if (!jobs.length) result.note = 'No job cards found: the layout may have changed. Look with take_snapshot, then use extract_items.js.';
  window.__scrapeLast = result;
  if (ARGS.saveAs) {
    const blob = new Blob([JSON.stringify(result)], { type: 'application/json' });
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = ARGS.saveAs;
    document.body.appendChild(a);
    a.click();
    setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 5000);
    return { saved: ARGS.saveAs, bytes: blob.size, jobs: jobs.length, nextUrl: result.nextUrl };
  }
  return result;
}
