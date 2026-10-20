// T-333 / R-098 browser test of the "Observed signals (observe-only)" board against SIMULATED fixtures (no Kite, no engine, no orders).
// Serves the real dashboard files from mia/orchestrator/dashboard plus a tiny fixture API on a spare port, then drives
// headless Chromium at 1366x768 and 390x844. Run (WSL):
//   node tests/e2e/observed-ui.cjs     env: PLAYWRIGHT_MODULE (default: the deployed client's @playwright/test), SHOTS=dir
// Exit 0 when every assertion passes.
const http = require('node:http');
const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const DASH = path.resolve(__dirname, '../../mia/orchestrator/dashboard');
const LIB = path.resolve(__dirname, '../../mia/orchestrator/dashboard/vendor/lightweight-charts.js');
const PW = process.env.PLAYWRIGHT_MODULE || '/opt/marketmind/mia/athena/app/client/node_modules/@playwright/test';
const SHOTS = process.env.SHOTS || path.resolve(__dirname, '../../evidence/private/ui-review/observed');
const sleep = ms => new Promise(r => setTimeout(r, ms));
const CTL = {mode: 'ok', tick: 0, extra: 0};
const LABEL = 'UNPROVEN · watch only · not proven yet';   // T-1048 (AT-14 wording)
function sig(id, symbol, side, hhmm, entry, risk, status, closed, r, extra = {}) {
  const sign = side === 'CE' ? 1 : -1, stop = entry - sign * risk;
  const jit = status === 'RUNNING' ? Math.sin(CTL.tick * 1.1) * 0.2 : 0, rr = typeof r === 'number' ? +(r + jit).toFixed(2) : null;
  const tracking = CTL.mode === 'unreachable' || r === null ? null : {status, closed, stopped: status === 'STOP', price_now: +(entry + sign * rr * risk).toFixed(2), price_at: new Date().toISOString(),
    r_so_far: rr, r_now: rr, mae_r: 0.3, mfe_r: 1.2, minutes_since_signal: 42 + CTL.tick, source: 'LTP_SAMPLES', samples: 40, partial: id === 'e2e00004', note: 'Sampled prices.'};
  return {id, symbol, label: symbol, side, direction: side === 'CE' ? 'bullish underlying (CE)' : 'bearish underlying (PE)', token: 256265, signal_at: `2026-10-06T${hhmm}:00+05:30`,
    entry, stop, risk_points: risk, target_1r: +(entry + sign * risk).toFixed(2), target_1_5r: +(entry + sign * risk * 1.5).toFixed(2), time_exit_at: '2026-10-06T14:30:00+05:30',
    family: 'INTRADAY_44EMA_PULLBACK', family_status: 'UNPROVEN', label_text: LABEL, approvable: false, why: '5m close above 15m EMA200; 1H RSI above 50; volume above its 20-bar average (+1 more)',
    config_hash: 'c41d', status: CTL.mode === 'unreachable' ? 'UNTRACKED' : status, closed: CTL.mode === 'unreachable' ? false : closed, tracking,
    tracking_reason: CTL.mode === 'unreachable' ? 'ENGINE_UNREACHABLE' : null, ...extra};
}
function payload() {
  const list = [sig('e2e00004', 'NIFTY', 'CE', '11:35', 24550, 40, 'RUNNING', false, 0.4),
    sig('e2e00003', 'BANKNIFTY', 'PE', '11:05', 55200, 90, 'R1_HIT', false, 1.2),
    sig('e2e00002', 'NIFTY', 'CE', '10:25', 24500, 35, 'STOP', true, -1.0),
    sig('e2e00001', 'BANKNIFTY', 'PE', '09:50', 55400, 80, 'TIME_EXIT', true, 0.3)];
  if (CTL.extra) list.unshift(sig('e2e00005', 'NIFTY', 'PE', '12:15', 24480, 30, 'WATCHING', false, null, {tracking_reason: 'NO_SAMPLES_YET'}));
  const run = list.filter(s => !s.closed).length;
  return {session: '2026-10-06', as_of: new Date().toISOString(), family: 'INTRADAY_44EMA_PULLBACK', family_status: 'UNPROVEN', label: LABEL, approvable: false, mode: 'observe',
    notice: LABEL + '. Shown so you can watch what the engine would have recommended; nothing here is an alert, an approval or an order.',
    engine: CTL.mode === 'unreachable' ? 'UNREACHABLE' : 'OK', session_live: true, time_exit_at: '2026-10-06T14:30:00+05:30',
    counts: {total: list.length, running: run, closed: list.length - run}, signals: list};
}
function candles() {
  const out = []; let t = Math.floor(Date.now() / 1000 / 900) * 900 - 100 * 900, p = 24500;
  for (let i = 0; i < 100; i += 1) { const o = p, c = p + Math.sin(i / 5) * 20; out.push({time: t, open: o, high: Math.max(o, c) + 8, low: Math.min(o, c) - 8, close: c}); p = c; t += 900; }
  return {candles: out, vwap: [], markers: []};
}
const json = (res, body, status = 200) => { res.writeHead(status, {'content-type': 'application/json'}); res.end(JSON.stringify(body)); };
const server = http.createServer((req, res) => {
  const u = new URL(req.url, 'http://x'), p = u.pathname;
  if (req.method !== 'GET') return json(res, {detail: 'fixture: GET only'}, 405);
  if (p === '/__ctl') { for (const [k, v] of u.searchParams) CTL[k] = /^\d+$/.test(v) ? Number(v) : v; return json(res, CTL); }
  if (p === '/') { res.writeHead(200, {'content-type': 'text/html'}); return res.end(fs.readFileSync(path.join(DASH, 'index.html'))); }
  if (p === '/chart-library.js') { res.writeHead(200, {'content-type': 'text/javascript'}); return res.end(fs.readFileSync(LIB)); }
  const m = /^\/([a-z-]+\.(js|css))$/.exec(p);
  if (m && fs.existsSync(path.join(DASH, m[1]))) { res.writeHead(200, {'content-type': m[2] === 'js' ? 'text/javascript' : 'text/css'}); return res.end(fs.readFileSync(path.join(DASH, m[1]))); }
  if (p === '/api/orchestrator/observed-signals') return CTL.mode === 'missing' ? json(res, {detail: 'Not Found'}, 404) : CTL.mode === 'error' ? json(res, {detail: 'boom'}, 500) : json(res, payload());
  if (p === '/api/orchestrator/watch/chart') return json(res, candles());
  json(res, {detail: 'fixture: not found', items: []}, 404);
});
(async () => {
  const {chromium} = require(PW);
  fs.mkdirSync(SHOTS, {recursive: true});
  await new Promise(r => server.listen(0, '127.0.0.1', r));
  const URL0 = `http://127.0.0.1:${server.address().port}/`;
  const ctl = q => fetch(URL0 + '__ctl?' + q);
  const browser = await chromium.launch({headless: true});
  const errors = [], external = [], nonGet = [];
  const wire = page => {
    page.on('pageerror', e => errors.push(String(e)));
    page.on('console', m => { if (m.type() === 'error' && !/Failed to load resource/.test(m.text())) errors.push(m.text()); });
    page.on('request', r => { if (new URL(r.url()).origin !== new URL(URL0).origin) external.push(r.url()); if (r.method() !== 'GET' && /observed/.test(r.url())) nonGet.push(r.method() + ' ' + r.url()); });
  };
  const poll = page => page.evaluate(() => window.MIA_OBSERVED.poll());
  try {
    const page = await (await browser.newContext({viewport: {width: 1366, height: 768}})).newPage();
    wire(page);
    await page.addInitScript(() => {   // record every price line the dock draws
      window.__lines = [];
      let lib; Object.defineProperty(window, 'LightweightCharts', {configurable: true, get: () => lib, set: v => {
        const orig = v.createChart; lib = {...v, createChart(...a) { const c = orig.apply(v, a); const add = c.addCandlestickSeries.bind(c);
          c.addCandlestickSeries = (...x) => { const sr = add(...x); const cp = sr.createPriceLine.bind(sr); sr.createPriceLine = o => { window.__lines.push(o); return cp(o); }; return sr; }; return c; }};}});
    });
    await page.goto(URL0 + '?desk=v1', {waitUntil: 'domcontentloaded'});
    await page.waitForSelector('#observed-panel .ob-count');
    await sleep(600);
    const place = await page.evaluate(() => {
      const p = document.getElementById('observed-panel'), prev = p.previousElementSibling;
      return {prevId: prev && prev.id, open: p.open, hidden: p.hidden, parent: p.parentElement.className};
    });
    assert.equal(place.prevId, 'picks-panel', 'directly under Today\'s picks'); assert.equal(place.open, false, 'collapsed by default'); assert.equal(place.hidden, false);
    assert.match(place.parent, /desk-left/);
    assert.match(await page.locator('#observed-panel .ob-title').textContent(), /Observed signals \(watch only\)/);
    assert.equal(await page.locator('#observed-panel .ob-unproven').textContent(), LABEL);
    assert.match(await page.locator('#observed-panel .ob-count').textContent(), /4 signals · 2 running/);
    await page.screenshot({path: path.join(SHOTS, 'd-collapsed.png')});
    await page.locator('#observed-panel .ob-summary').click();
    await sleep(200);
    const rows = () => page.evaluate(() => [...document.querySelectorAll('#observed-panel .ob-rows .ob-data')].map(n => {
      n.__id = n.__id || Math.random(); const r = n.getBoundingClientRect();
      return {id: n.__id, key: n.dataset.id, sym: n.querySelector('.ob-sym').textContent, top: Math.round(r.top), h: Math.round(r.height), r: n.querySelector('.ob-rv').textContent, st: n.querySelector('.ob-status').textContent, side: n.querySelector('.ob-side').textContent};
    }));
    const first = await rows();
    assert.deepEqual(first.map(r => r.key), ['e2e00004', 'e2e00003', 'e2e00002', 'e2e00001'], 'newest first');
    assert.deepEqual(first.map(r => r.st), ['RUNNING', '1R HIT', 'STOP', 'TIME EXIT']);
    assert.deepEqual(first.map(r => r.side), ['CE', 'PE', 'CE', 'PE']);
    const cardsLayout = await page.evaluate(() => getComputedStyle(document.querySelector('#observed-panel .ob-headrow')).display === 'none'); // T-345: narrow columns use the card layout
    assert.ok(first.every(r => r.h <= (cardsLayout ? 100 : 34)), 'rows compact: ' + first.map(r => r.h));
    const txt = await page.locator('#observed-panel').innerText();
    assert.match(txt, /MAE .* MFE/); assert.match(txt, /5m close above 15m EMA200/); assert.match(txt, /not proven yet/); assert.match(txt, /sampled, not tick-by-tick/);
    // no approve / reject / act control anywhere in the panel; only the three filter chips + the (hidden) updates pill are buttons
    const buttons = await page.locator('#observed-panel button').allTextContents();
    assert.deepEqual(buttons.filter(Boolean), ['All', 'Running', 'Closed']);
    assert.equal(await page.locator('#observed-panel :text-matches("Approve|Reject|Take trade", "i")').count(), 0);
    await page.screenshot({path: path.join(SHOTS, 'd-open.png')});
    // 5 polls: same nodes, same positions, values patched in place
    await page.mouse.move(2, 2);
    let prev = first, changed = false;
    for (let i = 1; i <= 5; i += 1) {
      await ctl('tick=' + i); await poll(page); await sleep(120);
      const cur = await rows();
      assert.ok(cur.every((r, k) => r.id === prev[k].id && r.top === first[k].top && r.key === first[k].key), 'rows keep node + position (poll ' + i + ')');
      changed ||= cur.some((r, k) => r.r !== prev[k].r);
      prev = cur;
    }
    assert.ok(changed, 'R so far patched in place');
    // filters
    await page.locator('#observed-panel .ob-filter', {hasText: 'Running'}).click();
    assert.deepEqual((await rows()).map(r => r.key), ['e2e00004', 'e2e00003']);
    await page.locator('#observed-panel .ob-filter', {hasText: 'Closed'}).click();
    assert.deepEqual((await rows()).map(r => r.key), ['e2e00002', 'e2e00001']);
    assert.equal(await page.locator('#observed-panel .ob-filter[aria-pressed="true"]').textContent(), 'Closed');
    await page.screenshot({path: path.join(SHOTS, 'd-filter-closed.png')});
    await page.locator('#observed-panel .ob-filter', {hasText: 'All'}).click();
    // hover freeze: a new signal arrives while the pointer is over the panel -> pill, no row jump; applied on leave
    await page.locator('#observed-panel .ob-rows .ob-data').nth(1).scrollIntoViewIfNeeded();
    const box = await page.locator('#observed-panel .ob-rows .ob-data').nth(1).boundingBox();
    await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
    await ctl('extra=1&tick=7');
    const before = await rows();
    await poll(page); await sleep(200);
    const during = await rows();
    assert.deepEqual(during.map(r => r.key), before.map(r => r.key), 'membership frozen while hovering');
    assert.ok(during.every((r, k) => r.top === before[k].top), 'tops ' + JSON.stringify([before.map(r => r.top), during.map(r => r.top)]));
    assert.match(await page.locator('#observed-panel .ob-pill').textContent(), /1 update ▲/);
    assert.equal(await page.locator('#observed-panel .ob-pill').isVisible(), true);
    await page.screenshot({path: path.join(SHOTS, 'd-hover-pill.png')});
    await page.mouse.move(2, 2); await sleep(300);
    assert.equal(await page.locator('#observed-panel .ob-pill').isVisible(), false);
    assert.deepEqual((await rows()).map(r => r.key), ['e2e00005', 'e2e00004', 'e2e00003', 'e2e00002', 'e2e00001'], 'applied on pointer-leave, newest first');
    assert.equal((await rows())[0].st, 'WATCHING');
    // select: the dock shows entry / stop / 1R / 1.5R lines; selecting never reorders
    const order = JSON.stringify((await rows()).map(r => r.key));
    await page.locator('#observed-panel .ob-rows .ob-data').nth(1).click(); await sleep(1300);
    const dock = await page.evaluate(() => ({title: document.querySelector('.dock-title').textContent, sub: document.querySelector('.dock-sub')?.textContent || '', lv: document.querySelector('.dock-levels').textContent,
      canvas: Boolean(document.querySelector('.dock-chart-area canvas')), titles: window.__lines.map(l => l.title).filter(Boolean).join(' | ')}));
    console.log(JSON.stringify(dock));
    assert.match(dock.title, /observed/i); assert.ok(dock.canvas); assert.match(dock.sub, /not proven yet/);
    for (const w of ['Entry', 'SL', 'T1', 'T2']) { assert.match(dock.lv, new RegExp(w)); assert.match(dock.titles, new RegExp(w), 'price line labelled ' + w); }
    assert.equal(await page.locator('#observed-panel .ob-data.is-selected').count(), 1);
    assert.equal(JSON.stringify((await rows()).map(r => r.key)), order, 'selecting never reorders');
    await page.screenshot({path: path.join(SHOTS, 'd-dock-lines.png')});
    // states carry a reason: engine unreachable -> rows are NOT TRACKED with no invented numbers
    await page.mouse.move(2, 2);
    await ctl('mode=unreachable'); await poll(page); await sleep(250);
    assert.match(await page.locator('#observed-panel .ob-badge').textContent(), /UNREACHABLE/);
    assert.match(await page.locator('#observed-panel .ob-statusline').textContent(), /not reachable/);
    assert.deepEqual([...new Set((await rows()).map(r => r.st))], ['NOT TRACKED']);
    assert.deepEqual([...new Set((await rows()).map(r => r.r))], ['—']);
    await page.screenshot({path: path.join(SHOTS, 'd-unreachable.png')});
    await ctl('mode=error'); await poll(page); await sleep(250);
    assert.match(await page.locator('#observed-panel .ob-statusline').textContent(), /Could not refresh/);
    await ctl('mode=ok'); await poll(page); await sleep(250);
    // missing endpoint
    const pm = await (await browser.newContext({viewport: {width: 1366, height: 768}})).newPage();
    wire(pm);
    await ctl('mode=missing');
    await pm.goto(URL0 + '?desk=v1', {waitUntil: 'domcontentloaded'}); await pm.waitForSelector('#observed-panel .ob-statusline', {state: 'attached'}); await sleep(600);
    assert.match(await pm.locator('#observed-panel .ob-badge').textContent(), /NOT AVAILABLE/);
    assert.match(await pm.locator('#observed-panel .ob-statusline').textContent(), /not available in this build/);
    await ctl('mode=ok');
    // phone: collapsed by default, no horizontal overflow
    const ph = await (await browser.newContext({viewport: {width: 390, height: 844}, isMobile: true, hasTouch: true})).newPage();
    wire(ph);
    await ph.goto(URL0 + '?desk=v1', {waitUntil: 'domcontentloaded'}); await sleep(1500);
    assert.equal(await ph.evaluate(() => document.querySelector('#observed-panel').open), false, 'collapsed on a phone');
    await ph.evaluate(() => { document.querySelector('#observed-panel').open = true; }); await sleep(500);
    const lay = await ph.evaluate(() => { const r = document.querySelector('#observed-panel .ob-data').getBoundingClientRect();
      return {w: document.documentElement.scrollWidth, h: Math.round(r.height), tt: getComputedStyle(document.querySelector('#observed-panel .ob-c-tt')).display, head: getComputedStyle(document.querySelector('#observed-panel .ob-headrow')).display}; });
    assert.equal(lay.w, 390); assert.equal(lay.tt, 'none'); assert.equal(lay.head, 'none');
    console.log('phone row height:', lay.h, 'px');
    await ph.locator('#observed-panel').scrollIntoViewIfNeeded();
    await ph.screenshot({path: path.join(SHOTS, 'm-open.png')});
    await ph.locator('#observed-panel .ob-filter', {hasText: 'Running'}).click(); await sleep(150);
    assert.equal(await ph.evaluate(() => document.documentElement.scrollWidth), 390);
    await ph.screenshot({path: path.join(SHOTS, 'm-running.png')});
    assert.deepEqual(errors, [], 'no console errors');
    assert.deepEqual(external, [], 'same-origin requests only');
    assert.deepEqual(nonGet, [], 'the board never sends anything but GET');
    console.log('observed-ui: PASS');
  } finally { await browser.close(); server.close(); }
})().catch(e => { console.error('observed-ui: FAIL', e); process.exit(1); });
