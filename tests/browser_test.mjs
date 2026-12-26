// Browser tests: every scripts/browser/*.js extractor runs in a real headless Chrome against local stand-in pages
// (a fake Gmail with the same class names, Naukri and LinkedIn pages, an infinite list, the books page), plus the
// chrome_extract.mjs command line with robots.txt. No network, no accounts, no npm.
//
//   node tests/browser_test.mjs            (or: python3 tests/run_all.py)
import http from 'node:http';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { spawn } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { launchChrome, fillArgs, CDP, parseRobots, allowedBy } from '../skills/scraping-playbook/scripts/chrome_extract.mjs';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const SCRIPTS = path.join(HERE, '..', 'skills', 'scraping-playbook', 'scripts');
const WEB = path.join(HERE, 'fixtures', 'web');
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const js = (name) => fs.readFileSync(path.join(SCRIPTS, 'browser', name), 'utf8');
const fixture = (name) => fs.readFileSync(path.join(WEB, name), 'utf8');

function check(cond, message) {
  if (!cond) throw new Error(message);
}
function eq(a, b, message) {
  const sa = JSON.stringify(a);
  const sb = JSON.stringify(b);
  if (sa !== sb) throw new Error(`${message}\n    got:      ${sa}\n    expected: ${sb}`);
}

// ---------------------------------------------------------------- the stand-in web server
const printView = { inflight: 0, max: 0, calls: 0 };
const PAGES = {
  '/books.html': () => fs.readFileSync(path.join(HERE, 'fixtures', 'books.html'), 'utf8'),
  '/private/secret.html': () => '<p>never fetched</p>',
  '/infinite.html': () => fixture('infinite.html'),
  '/freight-forwarding-jobs-in-mumbai': () => fixture('naukri.html'),
  '/freight-forwarding-jobs-in-mumbai-2': () => fixture('naukri.html'),
  '/blocked': () => '<title>Access Denied</title><p>You don\'t have permission to access this server.</p>',
  '/company/acme-logistics/about/': () => fixture('linkedin_about.html'),
  '/company/acme-new/about/': () => fixture('linkedin_about_2026.html'),
  '/jobs/search/': () => fixture('linkedin_jobs.html'),
  '/jobs/search-results/': () => fixture('linkedin_jobs_2026.html'),
  '/search/results/content/': () => fixture('linkedin_posts.html'),
  '/search/results/content/new': () => fixture('linkedin_posts_2026.html'),
  '/in/someone/': () => '<title>Someone | LinkedIn</title><main><h1>Someone</h1><p>Private person</p></main>',
  '/checkpoint/challenge/abc': () => '<title>Security Verification | LinkedIn</title><main>Let\'s do a quick security check</main>',
};

function serve() {
  return new Promise((ok) => {
    const server = http.createServer(async (req, res) => {
      const u = new URL(req.url, 'http://x');
      if (u.pathname === '/robots.txt') {
        res.writeHead(200, { 'content-type': 'text/plain' });
        return res.end('User-agent: *\nDisallow: /private\n');
      }
      if (u.pathname === '/mail/u/0/' && u.searchParams.get('view') === 'pt') {
        printView.calls++;
        printView.inflight++;
        printView.max = Math.max(printView.max, printView.inflight);
        await sleep(120);
        printView.inflight--;
        const th = u.searchParams.get('th');
        check(u.searchParams.get('ik') === 'ik_test_123', 'gmail_threads must send the page key');
        res.writeHead(200, { 'content-type': 'text/html' });
        return res.end(th.startsWith('EMPTY') ? '<html><body>Loading...</body></html>' : fixture('gmail_print.html'));
      }
      if (u.pathname === '/mail/u/0/') {
        res.writeHead(200, { 'content-type': 'text/html' });
        return res.end(fixture('gmail.html'));
      }
      const page = PAGES[u.pathname];
      res.writeHead(page ? 200 : 404, { 'content-type': 'text/html; charset=utf-8' });
      res.end(page ? page() : 'not found');
    });
    server.listen(0, '127.0.0.1', () => ok(server));
  });
}

// ---------------------------------------------------------------- tests
const tests = [];
const test = (name, fn) => tests.push({ name, fn });

test('extract_page.js: title, meta, text, filtered links, tables', async ({ cdp, base }) => {
  await cdp.goto(`${base}/books.html`);
  const r = await cdp.run(fillArgs(js('extract_page.js'), { linkPattern: 'page-2', maxText: 5000 }));
  eq([r.title, r.h1, r.meta['og:title']], ['Travel | Books Fixture', 'Travel', 'Travel books'], 'page basics');
  eq(r.links.map((l) => l.text), ['next', 'same page with a fragment'], 'links matching the pattern');
  eq(r.tables[0][0], ['Book', 'Price'], 'table header');
  eq(r.tables[0].length, 3, 'the outer table has 3 rows (the nested one is separate)');
  check(r.text.includes('Three books') && !r.text.includes('tracking'), 'main text without scripts');
});

test('extract_items.js: fields, attributes, lists, absolute URLs', async ({ cdp, base }) => {
  await cdp.goto(`${base}/books.html`);
  const r = await cdp.run(fillArgs(js('extract_items.js'), { item: 'article.product_pod', fields: {
    title: 'h3 a@title', price: '.price_color', url: 'h3 a@href', id: '@data-id', 'tags[]': 'ul.tags li' } }));
  eq(r.found, 3, 'three items');
  eq(r.items[0], { title: "It's Only the Himalayas", price: '£45.17', url: `${base}/its-only-the-himalayas_981/index.html`,
    id: 'b1', tags: ['travel', 'asia', 'memoir'] }, 'first item');
  eq(r.items[2].tags, [], 'an item without tags');
  const bad = await cdp.run(fillArgs(js('extract_items.js'), {}));
  check(bad.error && bad.error.includes('item'), 'a missing item selector is a clear error');
});

test('saveAs: a big result is downloaded as a file, only a summary comes back', async ({ cdp, base, port }) => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'sp-dl-'));
  const version = await (await fetch(`http://127.0.0.1:${port}/json/version`)).json();
  const browser = await CDP.connect(version.webSocketDebuggerUrl);
  await browser.send('Browser.setDownloadBehavior', { behavior: 'allow', downloadPath: dir });
  await cdp.goto(`${base}/books.html`);
  const r = await cdp.run(fillArgs(js('extract_page.js'), { saveAs: 'books-page.json' }));
  eq([r.saved, typeof r.bytes, r.text], ['books-page.json', 'number', undefined], 'summary only');
  const file = path.join(dir, 'books-page.json');
  for (let i = 0; i < 50 && !fs.existsSync(file); i++) await sleep(100);
  const saved = JSON.parse(fs.readFileSync(file, 'utf8'));
  eq(saved.title, 'Travel | Books Fixture', 'the downloaded JSON is the full result');
  browser.ws.close();
  fs.rmSync(dir, { recursive: true, force: true });
});

test('autoscroll.js: loads an infinite list until nothing new appears', async ({ cdp, base }) => {
  await cdp.goto(`${base}/infinite.html`);
  const r = await cdp.run(fillArgs(js('autoscroll.js'), { itemSelector: '.item', waitMs: 300, maxScrolls: 20 }));
  eq([r.before, r.after, r.stoppedBecause], [10, 30, 'no new content'], 'scroll result');
});

test('naukri_jobs.js: job cards, next page, block pages', async ({ cdp, base }) => {
  await cdp.goto(`${base}/freight-forwarding-jobs-in-mumbai?jobAge=30`);
  const r = await cdp.run(fillArgs(js('naukri_jobs.js'), {}));
  eq(r.jobs.length, 2, 'two cards (not four: wrapper and inner tuple are one card)');
  eq([r.jobs[0].title, r.jobs[0].company, r.jobs[0].location, r.jobs[0].experience, r.jobs[0].tags],
    ['Documentation Executive', 'Acme Logistics', 'Mumbai (Andheri)', '1-3 Yrs', ['B/L', 'Export Documentation']], 'first job');
  eq([r.page, r.nextUrl], [1, `${base}/freight-forwarding-jobs-in-mumbai-2?jobAge=30`], 'pagination');
  await cdp.goto(`${base}/freight-forwarding-jobs-in-mumbai-2?jobAge=30`);
  eq((await cdp.run(js('naukri_jobs.js'))).nextUrl, `${base}/freight-forwarding-jobs-in-mumbai-3?jobAge=30`, 'page 2 -> 3');
  await cdp.goto(`${base}/blocked`);
  eq((await cdp.run(js('naukri_jobs.js'))).blocked, true, 'an Access Denied page stops the run');
});

test('linkedin_page.js: company about, jobs, posts; profiles skipped; security checks stop', async ({ cdp, base }) => {
  const run = async (p) => { await cdp.goto(base + p); return cdp.run(fillArgs(js('linkedin_page.js'), { allowAnyHost: true })); };
  const about = await run('/company/acme-logistics/about/');
  eq([about.type, about.about.Website, about.about['Company size']], ['company-about', 'https://acme.in',
    '51-200 employees | 87 associated members'], 'about fields');
  check(about.overview.startsWith('Freight forwarding'), 'overview');
  const jobs = await run('/jobs/search/?keywords=documentation');
  eq(jobs.jobs.map((j) => [j.id, j.title, j.company, j.location]), [
    ['4100000001', 'Documentation Executive', 'Acme Logistics', 'Mumbai, Maharashtra, India (On-site)'],
    ['4100000002', 'Export Documentation Manager', '', '']], 'job cards');
  eq(jobs.jobs[1].lines, ['Export Documentation Manager', 'Blue Cargo Movers', 'Navi Mumbai'], 'fallback lines when selectors drift');
  const posts = await run('/search/results/content/?keywords=freight');
  eq(posts.posts.map((p) => [p.url, p.author]), [
    ['https://www.linkedin.com/feed/update/urn:li:activity:7300000000000000001/', 'Acme Logistics'],
    ['https://www.linkedin.com/feed/update/urn:li:activity:7300000000000000002/', 'Blue Cargo Movers']], 'posts, deduplicated');
  const profile = await run('/in/someone/');
  check(profile.skipped && !profile.text, 'personal profiles are skipped by default');
  const wall = await run('/checkpoint/challenge/abc');
  eq(wall.blocked, true, 'security check page');
  await cdp.goto(`${base}/books.html`);
  check((await cdp.run(js('linkedin_page.js'))).error, 'refuses to run outside linkedin.com');
});

test('linkedin_page.js on the late-2026 layout: text-label About, componentkey job cards, new post cards', async ({ cdp, base }) => {
  const run = async (p) => { await cdp.goto(base + p); return cdp.run(fillArgs(js('linkedin_page.js'), { allowAnyHost: true })); };
  const about = await run('/company/acme-new/about/');
  eq([about.h1, about.about.Website, about.about.Industry, about.about['Company size'], about.about.Type],
    ['Acme Logistics', 'https://acme.in', 'Freight and Package Transportation', '51-200 employees | 87 associated members',
      'Privately Held'], 'about fields read from label lines');
  check(about.overview.startsWith('Freight forwarding') && !about.about.Locations, 'overview, and nothing after the stop line');
  const jobs = await run('/jobs/search-results/?keywords=documentation%20executive%20mumbai');
  check(jobs.resultsHeader.includes('Greater Mumbai Area'), 'the header shows the location LinkedIn really searched');
  eq(jobs.jobs.map((j) => [j.id, j.title, j.company, j.location, j.posted]), [
    ['4100000003', 'Documentation Executive', 'Acme Logistics', 'Mumbai, Maharashtra', '3 days ago'],
    ['4100000004', 'Export Executive', 'Blue Cargo Movers', 'Navi Mumbai', '1 week ago']], 'job cards');
  const posts = await run('/search/results/content/new?keywords=hiring');
  eq(posts.posts.map((p) => [p.author, p.time, p.text, p.url]), [
    ['Acme Logistics', '10h', 'We are hiring two documentation executives in Mumbai.', null],
    ['Priya Example', '2d', 'Blue Cargo Movers is hiring export documentation staff at Nhava Sheva.', null]],
  'post cards: the degree line "• 3rd+" is not taken for the time');
});

test('gmail_search.js: pages through results, empty searches, relevance warning', async ({ cdp, base }) => {
  await cdp.goto(`${base}/mail/u/0/`);
  const r = await cdp.run(fillArgs(js('gmail_search.js'), { allowAnyHost: true, maxPages: 5,
    queries: { a: 'from:(acme.in) recruiter', none: 'nothing here', rel: 'relevance test' } }));
  eq(r.totals, { a: 120, none: 0, rel: 7 }, 'rows per query');
  eq(r.results.a.pages.length, 3, '50 + 50 + 20 rows: stops after the last page');
  eq(r.results.a.rows[0].s, [['Recruiter 1', 'r1@acme.in']], 'people in the thread');
  eq([r.results.a.rows[119].th, r.results.a.rows[119].sub], ['24x120', 'Subject 120'], 'last row');
  eq([r.relevanceMode, r.account], [true, 0], 'relevance mode is reported');
  await cdp.goto(`${base}/books.html`);
  check((await cdp.run(js('gmail_search.js'))).error, 'refuses to run outside Gmail');
});

test('gmail_threads.js: print view, quotes removed, links kept, failures reported, 3 at a time', async ({ cdp, base }) => {
  await cdp.goto(`${base}/mail/u/0/`);
  const ids = ['t1', 't2', 't3', 't4', 't5', 't6', 'EMPTY1'];
  const r = await cdp.run(fillArgs(js('gmail_threads.js'), { allowAnyHost: true, ids, retries: 2, retryMs: 20 }));
  eq(r.length, 7, 'one result per id');
  const t = r[0];
  eq([t.th, t.subj, t.msgs.length], ['t1', 'Interview for SDE-2 at Acme', 2], 'thread');
  eq([t.msgs[0].fn, t.msgs[0].fe, t.msgs[0].cc], ['Recruiter One', 'r1@acme.in', 'hr@acme.in'], 'sender and cc');
  check(t.msgs[0].body.includes('+91 98765 43210') && !t.msgs[0].body.includes('OLD QUOTED TEXT'), 'body without the quote');
  eq(t.msgs[0].links, ['https://www.linkedin.com/in/recruiter-one'], 'only the links worth keeping');
  eq([t.msgs[1].rt, t.msgs[1].links], ['me+jobs@example.com', ['tel:+919876543210']], 'reply-to and tel link');
  check(!t.msgs[1].body.includes('quoted again'), 'blockquotes removed');
  check(r[6].err && r[6].err.startsWith('EMPTY'), 'a thread that never loads is reported, not silently dropped');
  check(printView.max >= 2 && printView.max <= 3, `concurrency must be 2-3, was ${printView.max}`);
});

test('chrome_extract.mjs command line: items from a page, robots.txt respected', async ({ base }) => {
  const out = path.join(os.tmpdir(), `sp-cli-${process.pid}.jsonl`);
  const args = [path.join(SCRIPTS, 'chrome_extract.mjs'), '--url', `${base}/books.html`, '--url', `${base}/private/secret.html`,
    '--js', path.join(SCRIPTS, 'browser', 'extract_items.js'), '--args', '{"item": "article.product_pod", "fields": {"t": "h3 a@title"}}',
    '--delay-ms', '0', '--wait-ms', '0', '--out', out];
  const code = await new Promise((ok) => spawn(process.execPath, args, { stdio: 'ignore' }).on('close', ok));
  eq(code, 0, 'exit code');
  const rows = fs.readFileSync(out, 'utf8').trim().split('\n').map((l) => JSON.parse(l));
  eq(rows.map((r) => r.ok ? r.result.found : r.skipped), [3, 'disallowed by robots.txt'], 'rows');
  fs.rmSync(out, { force: true });
});

test('robots.txt rules: longest match wins, Allow beats Disallow, wildcards and $', async () => {
  const rules = parseRobots('User-agent: *\nDisallow: /search\nAllow: /search/about\nDisallow: /*.pdf$\n\n'
    + 'User-agent: scraping-playbook\nDisallow: /nope\n', 'scraping-playbook/1.0');
  eq(rules, [[false, '/nope']], 'our own group replaces the * group');
  const star = parseRobots('User-agent: *\nDisallow: /search\nAllow: /search/about\nDisallow: /*.pdf$\n', 'other');
  eq(['/search?q=1', '/search/about', '/a/b.pdf', '/a/b.pdf?x', '/ok'].map((p) => allowedBy(star, 'https://x.y' + p)),
    [false, true, false, true, true], 'decisions');
  eq(allowedBy('deny', 'https://x.y/'), false, 'unreachable robots.txt');
});

// ---------------------------------------------------------------- runner
const server = await serve();
const base = `http://127.0.0.1:${server.address().port}`;
const chrome = await launchChrome({ blockMedia: false });
let failed = 0;
const t0 = Date.now();
try {
  for (const t of tests) {
    const s = Date.now();
    try {
      await t.fn({ cdp: chrome.cdp, base, port: chrome.port });
      console.log(`ok    ${t.name}  (${Date.now() - s} ms)`);
    } catch (e) {
      failed++;
      console.log(`FAIL  ${t.name}\n      ${e.message}`);
    }
  }
} finally {
  await chrome.close();
  server.close();
}
console.log(`\n${tests.length - failed}/${tests.length} browser tests passed in ${((Date.now() - t0) / 1000).toFixed(1)} s`);
process.exit(failed ? 1 : 0);
