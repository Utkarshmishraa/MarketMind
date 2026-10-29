// T-1515 (owner 23 Oct 2026 22:45: "response time of each page is too slow"). The post-deploy smoke timed each page
// with Playwright's 'networkidle' (no request for 500 ms) and a 15 s cap. The Desk (/orchestrator) and Charts (/chart)
// hold long-lived event streams open by design (GET /api/orchestrator/events, /api/zerodha/prices/stream), so they never
// went idle and were reported as "15.1 s / 15.2 s, network still busy" on every deploy, hiding their real load time.
// Here a page is SETTLED when no request other than a stream has been in flight for QUIET_MS; the streams that stay
// open are named, never waited for. The first useful content is the first fresh card showing data (not its loading
// text), a Desk list row or the drawn chart, in the page or its Desk frame.
const QUIET_MS = 500;
const CAP_MS = 15000;
// T-2110: the one stream rule, shared with the in-app beacon (mia/web/lib/page-timing.js)
const {isStreamPath} = require('../mia/web/lib/stream-paths.cjs');
// T-2008: the one poll-repeat rule, shared with the in-app beacon (a path polling again after its answer is not loading)
const {pollRepeats} = require('../mia/web/lib/poll-repeat.cjs');

const pathOf = request => { try { return new URL(String(request.url())).pathname; } catch { return String(request.url()); } };

/** A long-lived stream: an EventSource or WebSocket, or one of the app's SSE URLs read with fetch (the price stream,
 * the decisions event stream). /api/shell/stream is NOT one: a plain GET of the WebSocket's health that ends. */
function isStream(request) {
  let type = '';
  try { type = request.resourceType(); } catch { /* a fake request in tests */ }
  if (type === 'eventsource' || type === 'websocket') return true;
  let path = '';
  try { path = new URL(String(request.url())).pathname; } catch { return false; }
  return isStreamPath(path);
}

/** Start tracking a page's requests at once (before goto). wait() resolves {settledMs, timedOut, busy, streams}.
 * T-1661: `counts(request)` picks the requests that keep the page busy (default every one; the smoke and the perf probe
 * pass the app's own /api and /mia-backend reads, so a slow font or image never counts as a data read in flight). */
function trackQuiet(page, {quietMs = QUIET_MS, capMs = CAP_MS, now = Date.now, setTimer = setTimeout, counts = () => true} = {}) {
  const t0 = now();
  const inflight = new Set();
  const streams = new Set();
  const polls = pollRepeats();
  let lastActivity = t0;
  const start = r => {
    if (isStream(r)) { streams.add(String(r.url()).replace(/\?.*$/, '')); return; }
    if (!counts(r) || polls.isRepeat(pathOf(r))) return;   // T-2008: a 1 s price poll repeating is not loading
    inflight.add(r); lastActivity = now();
  };
  const end = r => { if (inflight.delete(r)) { lastActivity = now(); polls.answered(pathOf(r)); } };
  page.on('request', start);
  page.on('requestfinished', end);
  page.on('requestfailed', end);
  function wait() {
    return new Promise(resolve => {
      const check = () => {
        const t = now();
        if (!inflight.size && t - lastActivity >= quietMs) {
          resolve({settledMs: lastActivity - t0, timedOut: false, busy: [], streams: [...streams]});
          return;
        }
        if (t - t0 >= capMs) {
          resolve({settledMs: capMs, timedOut: true, busy: [...inflight].map(r => String(r.url())).slice(0, 5), streams: [...streams]});
          return;
        }
        setTimer(check, 50);
      };
      setTimer(check, 0);
    });
  }
  return {wait};
}

/** In the page: true once it shows real data. A web card that is fresh (data-state ok) and says more than its title and
 * no "loading", a Desk list row (the React Desk's; T-1758: the framed old Desk's selector is gone), or
 * the drawn chart. Shared by the smoke and its node test (a fake document). */
function hasDataShown(doc, minChars = 40) {
  if (doc.querySelector('[data-testid="react-desk"] [data-testid="desk-row"], [data-testid="chart"] canvas')) return true;
  return [...doc.querySelectorAll('[data-card][data-state="ok"]')].some(card => {
    const text = (card.innerText || card.textContent || '').trim();
    return text.length > minChars && !/loading|waiting for data/i.test(text);
  });
}

/** ms from t0 until the page or one of its frames (the Desk) shows real data (hasDataShown); null within the cap. */
async function firstContentMs(page, t0, {capMs = CAP_MS} = {}) {
  const probe = `(${hasDataShown.toString()})(document)`;
  while (Date.now() - t0 < capMs) {
    for (const frame of page.frames()) {
      try {
        if (await frame.evaluate(probe)) return Date.now() - t0;
      } catch { /* a frame that navigated away */ }
    }
    await page.waitForTimeout(50);
  }
  return null;
}

module.exports = {QUIET_MS, CAP_MS, isStream, trackQuiet, hasDataShown, firstContentMs};
