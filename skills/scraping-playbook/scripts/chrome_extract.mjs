#!/usr/bin/env node
// Run a browser extractor (scripts/browser/*.js) on PUBLIC pages in a throwaway headless Chrome, for sites that
// need JavaScript but no sign-in. Node built-ins only (no npm). robots.txt is respected and pages of one site are
// spaced out. Signed-in pages (Gmail, LinkedIn...) go through the user's own Chrome with the Chrome DevTools MCP
// instead: see references/chrome-devtools.md.
//
//   node chrome_extract.mjs --url https://example.com --js browser/extract_page.js
//   node chrome_extract.mjs --urls urls.txt --js browser/extract_items.js \
//       --args '{"item": "article.product_pod", "fields": {"title": "h3 a@title", "price": ".price_color"}}' \
//       --delay-ms 2000 --out items.jsonl
//
// Options: --url URL (repeatable), --urls FILE, --js FILE (required), --args JSON (fills __ARGS__),
// --wait-ms N (after the load event, default 1000), --delay-ms N (between pages of one site, default 1500),
// --timeout-ms N (per page, default 45000), --out FILE (JSON Lines, default stdout), --chrome PATH,
// --user-agent UA (robots.txt is matched against it; the browser keeps its own), --load-media (images and fonts
// are blocked by default because extraction does not need them).
import { spawn } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { pathToFileURL } from 'node:url';

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
export const ROBOTS_UA = 'scraping-playbook';

export function defaultChrome() {
  if (process.env.CHROME) return process.env.CHROME;
  const candidates = ['/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', '/usr/bin/google-chrome',
    '/usr/bin/google-chrome-stable', '/usr/bin/chromium', '/usr/bin/chromium-browser'];
  return candidates.find((p) => fs.existsSync(p)) || 'google-chrome';
}

export class CDP {
  static async connect(url) {
    const ws = new WebSocket(url);
    await new Promise((ok, bad) => { ws.onopen = ok; ws.onerror = () => bad(new Error('cannot reach Chrome')); });
    return new CDP(ws);
  }

  constructor(ws) {
    this.ws = ws; this.id = 0; this.pending = new Map(); this.listeners = [];
    ws.onmessage = (ev) => {
      const m = JSON.parse(ev.data);
      if (m.id && this.pending.has(m.id)) {
        const { ok, bad } = this.pending.get(m.id);
        this.pending.delete(m.id);
        if (m.error) bad(new Error(m.error.message)); else ok(m.result);
      } else if (m.method) {
        this.listeners.forEach((f) => f(m));
      }
    };
  }

  send(method, params = {}) {
    const id = ++this.id;
    this.ws.send(JSON.stringify({ id, method, params }));
    return new Promise((ok, bad) => this.pending.set(id, { ok, bad }));
  }

  async evaluate(expression) {
    const r = await this.send('Runtime.evaluate', { expression, awaitPromise: true, returnByValue: true });
    if (r.exceptionDetails) throw new Error('page: ' + (r.exceptionDetails.exception?.description || r.exceptionDetails.text));
    return r.result.value;
  }

  async goto(url, timeoutMs = 45000) {
    let done;
    let timer;
    const loaded = new Promise((ok) => {
      done = (m) => { if (m.method === 'Page.loadEventFired') ok(); };
      this.listeners.push(done);
    });
    try {
      const nav = await this.send('Page.navigate', { url });
      if (nav.errorText) throw new Error(`cannot open ${url}: ${nav.errorText}`);
      const late = new Promise((_, bad) => { timer = setTimeout(() => bad(new Error(`timed out loading ${url}`)), timeoutMs); });
      await Promise.race([loaded, late]);
    } finally {
      clearTimeout(timer); // a pending timer would keep Node alive for the whole timeout
      this.listeners = this.listeners.filter((f) => f !== done);
    }
  }

  async run(code) {
    return this.evaluate(`(${code}\n)()`);
  }
}

export async function launchChrome({ chrome = defaultChrome(), extraArgs = [], blockMedia = true } = {}) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'scrape-chrome-'));
  const proc = spawn(chrome, ['--headless=new', '--remote-debugging-port=0', `--user-data-dir=${dir}`, '--no-first-run',
    '--no-default-browser-check', '--disable-extensions', '--disable-sync', '--disable-background-networking',
    '--window-size=1366,900', ...extraArgs, 'about:blank'], { stdio: 'ignore' });
  const close = async () => {
    proc.kill();
    await new Promise((r) => { if (proc.exitCode !== null) r(); else { proc.once('exit', r); setTimeout(r, 3000); } });
    fs.rmSync(dir, { recursive: true, force: true, maxRetries: 3 });
  };
  const portFile = path.join(dir, 'DevToolsActivePort');
  for (let i = 0; i < 200; i++) {
    try {
      const port = fs.readFileSync(portFile, 'utf8').split('\n')[0].trim();
      const list = await (await fetch(`http://127.0.0.1:${port}/json/list`)).json();
      const page = list.find((t) => t.type === 'page');
      if (page) {
        const cdp = await CDP.connect(page.webSocketDebuggerUrl);
        await cdp.send('Page.enable');
        if (blockMedia) { // scraping needs the DOM, not pictures and fonts: pages load much faster
          await cdp.send('Network.enable');
          await cdp.send('Network.setBlockedURLs', { urls: ['*.png', '*.jpg', '*.jpeg', '*.gif', '*.webp', '*.avif',
            '*.svg', '*.ico', '*.mp4', '*.webm', '*.woff', '*.woff2', '*.ttf', '*.otf'] });
        }
        return { proc, dir, port: Number(port), cdp, close };
      }
    } catch { /* not up yet */ }
    await sleep(100);
  }
  await close();
  throw new Error(`Chrome did not start (${chrome}); set CHROME=/path/to/chrome`);
}

export function fillArgs(code, args) {
  return args === undefined ? code : code.split('__ARGS__').join(JSON.stringify(args));
}

// ---------------------------------------------------------------- robots.txt (RFC 9309, longest match wins)
const robotsCache = new Map();

export function parseRobots(text, ua = ROBOTS_UA) {
  const groups = [];
  let cur = null;
  let lastWasAgent = false;
  for (const raw of text.split(/\r?\n/)) {
    const line = raw.replace(/#.*/, '').trim();
    const m = line.match(/^([A-Za-z-]+)\s*:\s*(.*)$/);
    if (!m) continue;
    const key = m[1].toLowerCase();
    const val = m[2].trim();
    if (key === 'user-agent') {
      if (!cur || !lastWasAgent) { cur = { agents: [], rules: [] }; groups.push(cur); }
      cur.agents.push(val.toLowerCase());
      lastWasAgent = true;
    } else {
      lastWasAgent = false;
      if (cur && (key === 'allow' || key === 'disallow') && val) cur.rules.push([key === 'allow', val]);
    }
  }
  const token = ua.toLowerCase().split('/')[0];
  const mine = groups.filter((g) => g.agents.some((a) => a !== '*' && token.includes(a)));
  return (mine.length ? mine : groups.filter((g) => g.agents.includes('*'))).flatMap((g) => g.rules);
}

function ruleMatches(p, rule) {
  const anchored = rule.endsWith('$');
  const body = (anchored ? rule.slice(0, -1) : rule).split('*').map((s) => s.replace(/[.+?^${}()|[\]\\]/g, '\\$&')).join('.*');
  return new RegExp('^' + body + (anchored ? '$' : '')).test(p);
}

export function allowedBy(rules, url) {
  if (rules === 'deny') return false;
  const u = new URL(url);
  const p = u.pathname + u.search;
  let best = null;
  for (const [allow, rule] of rules) {
    if (ruleMatches(p, rule) && (!best || rule.length > best[1].length || (rule.length === best[1].length && allow))) best = [allow, rule];
  }
  return !best || best[0];
}

export async function robotsAllowed(url, ua = ROBOTS_UA) {
  const { origin } = new URL(url);
  if (!robotsCache.has(origin)) {
    let rules;
    try {
      const r = await fetch(origin + '/robots.txt', { headers: { 'user-agent': ua }, signal: AbortSignal.timeout(15000) });
      if (r.status >= 500 || r.status === 401 || r.status === 403) rules = 'deny';
      else if (r.status >= 400) rules = [];
      else rules = parseRobots(await r.text(), ua);
    } catch {
      rules = 'deny';
    }
    robotsCache.set(origin, rules);
  }
  return allowedBy(robotsCache.get(origin), url);
}

// ---------------------------------------------------------------- command line
function parseArgs(argv) {
  const o = { url: [], waitMs: 1000, delayMs: 1500, timeoutMs: 45000 };
  for (let i = 0; i < argv.length; i++) {
    const k = argv[i];
    const v = () => { if (i + 1 >= argv.length) throw new Error(`${k} needs a value`); return argv[++i]; };
    if (k === '--url') o.url.push(v());
    else if (k === '--urls') o.urls = v();
    else if (k === '--js') o.js = v();
    else if (k === '--args') o.args = v();
    else if (k === '--wait-ms') o.waitMs = Number(v());
    else if (k === '--delay-ms') o.delayMs = Number(v());
    else if (k === '--timeout-ms') o.timeoutMs = Number(v());
    else if (k === '--out') o.out = v();
    else if (k === '--chrome') o.chrome = v();
    else if (k === '--user-agent') o.ua = v();
    else if (k === '--load-media') o.loadMedia = true;
    else if (k === '-h' || k === '--help') o.help = true;
    else throw new Error(`unknown option ${k}`);
  }
  return o;
}

async function main() {
  let o;
  try { o = parseArgs(process.argv.slice(2)); } catch (e) { console.error(e.message); process.exit(2); }
  const urls = [...o.url];
  if (o.urls) urls.push(...fs.readFileSync(o.urls, 'utf8').split('\n').map((s) => s.trim()).filter((s) => s && !s.startsWith('#')));
  if (o.help || !o.js || !urls.length) {
    console.error('usage: node chrome_extract.mjs --url URL [--url ...|--urls FILE] --js browser/extract_page.js [--args JSON] [--out FILE]');
    process.exit(o.help ? 0 : 2);
  }
  let args;
  if (o.args) args = JSON.parse(o.args.startsWith('@') ? fs.readFileSync(o.args.slice(1), 'utf8') : o.args);
  const code = fillArgs(fs.readFileSync(o.js, 'utf8'), args);
  const out = o.out ? fs.createWriteStream(o.out) : process.stdout;
  const write = (row) => out.write(JSON.stringify(row) + '\n');
  const { cdp, close } = await launchChrome({ chrome: o.chrome || defaultChrome(), blockMedia: !o.loadMedia });
  const last = new Map();
  const stats = { pages: 0, errors: 0, robots: 0 };
  try {
    for (const url of urls) {
      if (!(await robotsAllowed(url, o.ua || ROBOTS_UA))) { stats.robots++; write({ url, skipped: 'disallowed by robots.txt' }); continue; }
      const host = new URL(url).host;
      const gap = last.has(host) ? o.delayMs - (Date.now() - last.get(host)) : 0;
      if (gap > 0) await sleep(gap);
      try {
        await cdp.goto(url, o.timeoutMs);
        await sleep(o.waitMs);
        write({ url, ok: true, result: await cdp.run(code) });
        stats.pages++;
      } catch (e) {
        stats.errors++;
        write({ url, ok: false, error: e.message });
      } finally {
        last.set(host, Date.now());
      }
    }
  } finally {
    await close();
    if (o.out) out.end();
  }
  console.error(JSON.stringify(stats));
}

if (process.argv[1] && import.meta.url === pathToFileURL(path.resolve(process.argv[1])).href) {
  main().catch((e) => { console.error(e.stack || e.message); process.exit(1); });
}
