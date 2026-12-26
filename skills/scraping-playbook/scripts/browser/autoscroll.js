// Load more of an infinite-scroll page, within limits, before extracting. Stops when nothing new appears
// (stopAfterNoGrowth rounds in a row), after maxScrolls, or after maxSeconds (evaluate_script calls time out at
// about 2 minutes, so keep maxSeconds under 100 and call again if you need more).
// ARGS: itemSelector (count these to see growth; default: page height), container (CSS selector of a scrolling
// box; default: the window), maxScrolls, waitMs, stopAfterNoGrowth, maxSeconds, clickMore (CSS selector of a
// "Show more" button to press each round; only for buttons that just load more results).
async () => {
  const ARGS = Object.assign({ itemSelector: null, container: null, maxScrolls: 15, waitMs: 1500,
    stopAfterNoGrowth: 2, maxSeconds: 90, clickMore: null }, (typeof __ARGS__ !== 'undefined' ? __ARGS__ : {}));
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const box = ARGS.container ? document.querySelector(ARGS.container) : null;
  if (ARGS.container && !box) return { error: `container ${ARGS.container} not found` };
  const measure = () => (ARGS.itemSelector ? document.querySelectorAll(ARGS.itemSelector).length
    : (box ? box.scrollHeight : document.documentElement.scrollHeight));
  const start = measure();
  let last = start;
  let still = 0;
  let scrolls = 0;
  let why = 'maxScrolls';
  const t0 = Date.now();
  while (scrolls < ARGS.maxScrolls) {
    if (Date.now() - t0 > ARGS.maxSeconds * 1000) { why = 'maxSeconds'; break; }
    if (ARGS.clickMore) {
      const b = document.querySelector(ARGS.clickMore);
      if (b && b.offsetParent !== null && !b.disabled) b.click();
    }
    if (box) box.scrollTop = box.scrollHeight; else window.scrollTo(0, document.documentElement.scrollHeight);
    scrolls += 1;
    await sleep(ARGS.waitMs);
    const now = measure();
    if (now > last) { last = now; still = 0; } else if (++still >= ARGS.stopAfterNoGrowth) { why = 'no new content'; break; }
  }
  return { scrolls, before: start, after: measure(), counted: ARGS.itemSelector ? 'items' : 'page height',
    stoppedBecause: why, seconds: Math.round((Date.now() - t0) / 1000) };
}
