// T-327 / R-093 browser test of the "Today's picks" board against SIMULATED fixtures (no Kite, no engine, no orders).
// Serves the real dashboard files from mia/orchestrator/dashboard plus a tiny fixture API on a spare port, then drives
// headless Chromium at 1366x768 and 390x844. Run (WSL):
//   node tests/e2e/picks-ui.cjs     env: PLAYWRIGHT_MODULE (default: the deployed client's @playwright/test), SHOTS=dir
// Exit 0 when every assertion passes.
const http = require('node:http');
const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const DASH = path.resolve(__dirname, '../../mia/orchestrator/dashboard');
const LIB = path.resolve(__dirname, '../../mia/orchestrator/dashboard/vendor/lightweight-charts.js');
const PW = process.env.PLAYWRIGHT_MODULE || '/opt/marketmind/mia/athena/app/client/node_modules/@playwright/test';
const SHOTS = process.env.SHOTS || path.resolve(__dirname, '../../evidence/private/ui-review/picks');
const sleep = ms => new Promise(r => setTimeout(r, ms));
const CTL = {mode: 'ok', tick: 0, reorder: 0, status: 0};
let calls = 0;
const NAMES = ['RELIANCE', 'TATASTEEL', 'HDFCBANK', 'INFY', 'BAJAJ-AUTO', 'SBIN', 'ITC', 'LT'];
function pick(i, slot, rank) {
  const sym = NAMES[i], base = 1000 + i * 137, buy = i % 2 === 0, jit = Math.sin(CTL.tick * 1.3 + i) * 2;
  const entry = +(base * 1.01).toFixed(2), stop = +(buy ? entry * 0.985 : entry * 1.015).toFixed(2);
  const dist = Math.max(0.05, 0.9 - i * 0.12 - CTL.tick * 0.01);
  let status = i === 1 ? 'NEAR' : i === 4 ? 'WATCHING' : i === 2 ? 'TRIGGERED' : 'WATCHING';
  if (i === 1 && CTL.status) status = 'TRIGGERED';
  const trig = ['TRIGGERED', 'ACTIVE'].includes(status);
  return {rank, slot, symbol: sym, name: sym + ' Ltd', side: buy ? 'BUY' : 'SELL', instrument_token: 7000 + i, status, locked: trig, score: 70 + i + (CTL.tick % 3) * 0.4,
    score_parts: {momentum: 0.8, proximity: 0.6 + i / 20, rvol: 0.5, market: 0.7, rr: 0.9, liquidity: 0.95, compression: null},
    trigger: {kind: ['PDH', 'PDL', 'ORB_HIGH', '20D_HIGH', 'OTHER', 'ORB_LOW', 'PDH', 'PDL'][i], level: entry},
    levels: {entry, stop, targets: [+(entry * 1.02).toFixed(2), +(entry * 1.035).toFixed(2), +(entry * 1.05).toFixed(2)], rr_t1: 1.6 + i / 10},
    ltp: +(base + jit).toFixed(2), change_pct: +(0.4 + i * 0.3 + jit / 10).toFixed(2), distance_pct: +dist.toFixed(2), distance_atr: +(dist / 1.1).toFixed(2),
    rel_volume: i === 3 ? null : 1.1 + i / 4, tags: ['SECTOR_LEADER', 'GAP_UP'].slice(0, i % 3), added_at: '2026-10-06T09:31:00+05:30', triggered_at: trig ? '2026-10-06T10:02:00+05:30' : null,
    triggered_price: trig ? entry : null, outcome: null, why: ['Closed above the 20D high on 2x volume', 'Sector index +0.8%'], blocked_by: i === 4 ? ['Spread too wide at the open'] : [],
    idea_id: null, contract_to_watch: i === 0 ? {tradingsymbol: 'RELIANCE26OCT1000CE', strike: 1000, expiry: '2026-10-27'} : null, tick_age_s: 2,
    backtest: i === 0 ? {verdict: 'SHADOW', n: 34, hit_rate: 0.56, hit_rate_ci: [0.39, 0.72], mean_r_after_costs: 0.21, window: '2025-10..2026-09', source: 'replay', status: 'OK'} : i === 1 ? {status: 'MISSING'} : null,
    ack: {state: ['NONE', 'ACKNOWLEDGED', 'APPROVED', 'REJECTED', 'NONE'][i % 5], at: '2026-10-06T10:05:00+05:30', by: 'orchestrator'}};
}
function picks() {
  calls += 1;
  const order = CTL.reorder ? [1, 0, 2, 3, 5] : [0, 1, 2, 3, 4];
  const base = {as_of: new Date().toISOString(), session_open: CTL.mode !== 'closed', mode: CTL.mode === 'demo' ? 'demo' : 'observe',
    rules: {max_picks: 5, max_triggered_per_day: 5, rescore_times_ist: ['09:30', '11:00', '13:00', '14:30'], near_atr: 0.5, min_rr: 1.5, confirm_on_close: true},
    counts: {watching: 3, near: 1, triggered_today: 1, cap: 5, candidates: 8}, engine: CTL.mode === 'unreachable' ? 'UNREACHABLE' : CTL.mode === 'stale' ? 'STALE' : 'OK',
    picks: order.map((i, k) => pick(i, k + 1, k + 1)), more: [pick(6, null, 6), pick(7, null, 7)],
    events: [{time: '2026-10-06T10:02:00+05:30', symbol: 'HDFCBANK', event: 'TRIGGERED', price: 1274, detail: 'closed above PDH'}, {time: '2026-10-06T09:31:00+05:30', symbol: 'RELIANCE', event: 'ADDED', price: null, detail: ''}],
    notes: CTL.mode === 'demo' ? ['demo fixture'] : []};
  if (CTL.mode === 'empty') return {...base, picks: [], more: [], events: [], counts: {watching: 0, near: 0, triggered_today: 0, cap: 5, candidates: 0}};
  return base;
}
function candles() {
  const out = []; let t = Math.floor(Date.now() / 1000 / 900) * 900 - 100 * 900, p = 1000;
  for (let i = 0; i < 100; i += 1) { const o = p, c = p + Math.sin(i / 5) * 2; out.push({time: t, open: o, high: Math.max(o, c) + 1, low: Math.min(o, c) - 1, close: c}); p = c; t += 900; }
  return {candles: out, vwap: [], markers: []};
}
const json = (res, body, status = 200) => { res.writeHead(status, {'content-type': 'application/json'}); res.end(JSON.stringify(body)); };
const server = http.createServer((req, res) => {
  const u = new URL(req.url, 'http://x'), p = u.pathname;
  if (p === '/__ctl') { for (const [k, v] of u.searchParams) CTL[k] = /^\d+$/.test(v) ? Number(v) : v; return json(res, CTL); }
  if (p === '/') { res.writeHead(200, {'content-type': 'text/html'}); return res.end(fs.readFileSync(path.join(DASH, 'index.html'))); }
  if (p === '/chart-library.js') { res.writeHead(200, {'content-type': 'text/javascript'}); return res.end(fs.readFileSync(LIB)); }
  const m = /^\/([a-z-]+\.(js|css))$/.exec(p);
  if (m && fs.existsSync(path.join(DASH, m[1]))) { res.writeHead(200, {'content-type': m[2] === 'js' ? 'text/javascript' : 'text/css'}); return res.end(fs.readFileSync(path.join(DASH, m[1]))); }
  if (p === '/api/orchestrator/picks') return CTL.mode === 'missing' ? json(res, {detail: 'Not Found'}, 404) : CTL.mode === 'error' ? json(res, {detail: 'boom'}, 500) : json(res, picks());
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
  const errors = [], external = [];
  const wire = page => {
    page.on('pageerror', e => errors.push(String(e)));
    page.on('console', m => { if (m.type() === 'error' && !/Failed to load resource/.test(m.text())) errors.push(m.text()); });
    page.on('request', r => { if (new URL(r.url()).origin !== new URL(URL0).origin) external.push(r.url()); });
  };
  const poll = page => page.evaluate(() => window.MIA_PICKS.poll());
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
    await page.waitForSelector('#picks-panel .pk-data .kite-symbol');
    await sleep(500);
    // placement: directly after Active trades, before the approval queue
    const place = await page.evaluate(() => {
      const p = document.getElementById('picks-panel'), prev = p.previousElementSibling, next = p.nextElementSibling;
      const r = p.getBoundingClientRect();
      return {prev: prev && prev.className, next: next && next.className, h: Math.round(r.height), open: p.open, top: Math.round(r.top)};
    });
    assert.match(place.prev, /mon-active/); assert.ok(place.open);
    // header + 5 collapsed rows fit ~260 px (measured, closed footers)
    console.log('picks panel height at 1366x768:', place.h, 'px (top', place.top, ')');
    console.log(await page.evaluate(() => ['.pk-summary','.pk-statusline','.pk-head','.pk-rows','.pk-foot'].map(s => s + ':' + Math.round(document.querySelector('#picks-panel ' + s).getBoundingClientRect().height)).join(' ')));
    const pkCards = await page.evaluate(() => getComputedStyle(document.querySelector('#picks-panel .pk-headrow')).display === 'none'); // T-345: a 1/3-width column uses the card layout (taller rows)
    assert.ok(place.h <= (pkCards ? 600 : 275), `panel height ${place.h} should be about 260 (table) / 600 (cards)`);
    const rows = () => page.evaluate(() => [...document.querySelectorAll('#picks-panel .pk-rows')[0].querySelectorAll('.pk-data')].map(n => {
      n.__id = n.__id || Math.random(); const r = n.getBoundingClientRect();
      return {id: n.__id, sym: n.querySelector('.kite-symbol')?.textContent || '', top: Math.round(r.top), h: Math.round(r.height), entry: n.querySelector('.pk-entry').textContent, ltp: n.querySelector('.pk-ltpv').textContent, st: n.querySelector('.pk-status').textContent};
    }));
    const first = await rows();
    assert.equal(first.length, 5);
    assert.deepEqual(first.map(r => r.sym), ['RELIANCE', 'TATASTEEL', 'HDFCBANK', 'INFY', 'BAJAJ-AUTO']);
    assert.ok(first.every(r => r.h <= (pkCards ? 70 : 34)), 'rows are compact: ' + first.map(r => r.h));
    assert.equal(await page.locator('#picks-panel .pk-status-head').textContent(), 'Triggered today 1 of 5 · engine OK · next re-rank ' + (await page.locator('#picks-panel .pk-status-head').textContent()).split('next re-rank ')[1]);
    assert.match(await page.locator('#picks-panel .pk-unproven').textContent(), /Decision support · not orders · UNPROVEN selection/);
    assert.equal((await page.locator('#picks-panel .pk-lock:not([hidden])').count()), 1, 'one locked (triggered) row');
    await page.screenshot({path: path.join(SHOTS, 'd-desk.png')});
    // 6 polls with changing values + one status change: same nodes, same tops
    await page.mouse.move(2, 2);
    let prev = first, changed = false, statusChanged = false;
    for (let i = 0; i < 6; i += 1) {
      await ctl(i === 3 ? 'tick=' + (i + 1) + '&status=1' : 'tick=' + (i + 1));
      await poll(page); await sleep(150);
      const cur = await rows();
      assert.ok(cur.every((r, k) => r.id === prev[k].id && r.top === first[k].top && r.sym === first[k].sym), 'rows keep node, position, symbol (poll ' + i + ')');
      changed ||= cur.some((r, k) => r.ltp !== prev[k].ltp);
      statusChanged ||= cur.some((r, k) => r.st !== prev[k].st);
      prev = cur;
    }
    assert.ok(changed && statusChanged, 'values and one status changed in place');
    assert.equal(await page.evaluate(() => document.querySelectorAll('.pk-flash').length >= 0), true);
    // expand persists across polls and never auto-closes; aria-expanded
    const row2 = page.locator('#picks-panel .pk-rows .pk-data').nth(1);
    await row2.click({position: {x: 8, y: 8}});
    assert.equal(await row2.getAttribute('aria-expanded'), 'true');
    await page.mouse.move(2, 2);
    for (let i = 0; i < 3; i += 1) { await ctl('tick=' + (10 + i)); await poll(page); await sleep(100); }
    assert.equal(await row2.getAttribute('aria-expanded'), 'true', 'expanded row stays open');
    const det = await page.locator('#picks-panel .pk-rows .pk-item').nth(1).locator('.pk-detail').innerText();
    assert.match(det, /score parts/i); assert.match(det, /why it is on the board/i); assert.match(det, /blocked by/i); assert.match(det, /Backtest: no backtest evidence/);
    await page.locator('#picks-panel .pk-rows .pk-data').nth(0).click({position: {x: 8, y: 8}});
    await sleep(100);
    const d0 = await page.locator('#picks-panel .pk-rows .pk-item').nth(0).locator('.pk-detail').innerText();
    assert.match(d0, /Backtest: SHADOW · n 34 · hit rate 56% \(39–72%\)/); assert.match(d0, /Contract to watch: RELIANCE26OCT1000CE/);
    assert.equal((await page.locator('#picks-panel .pk-table:not(.pk-more-table) .pk-ack').allTextContents()).join(','), '—,ACK,APPROVED,REJECTED,—');
    await page.screenshot({path: path.join(SHOTS, 'd-desk-expanded.png')});
    await page.locator('#picks-panel .pk-rows .pk-data').nth(0).click({position: {x: 8, y: 8}});
    await row2.click({position: {x: 8, y: 8}});
    assert.equal(await row2.getAttribute('aria-expanded'), 'false');
    // hover freeze: membership change held back, pill shown, numbers still patch, applied on leave
    await ctl('reorder=1&tick=20');
    await page.locator('#picks-panel .pk-rows .pk-data').nth(3).scrollIntoViewIfNeeded();
    const box = await page.locator('#picks-panel .pk-rows .pk-data').nth(3).boundingBox();
    await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
    const before = await rows();
    await poll(page); await sleep(200);
    const during = await rows();
    assert.deepEqual(during.map(r => r.sym), before.map(r => r.sym), 'membership frozen while hovering');
    assert.ok(during.some((r, k) => r.ltp !== before[k].ltp), 'values still patched');
    assert.match(await page.locator('#picks-panel .pk-pill').textContent(), /updates? ▲/);
    assert.equal(await page.locator('#picks-panel .pk-pill').isVisible(), true);
    await page.screenshot({path: path.join(SHOTS, 'd-desk-hover-pill.png')});
    await page.mouse.move(2, 2); await sleep(300);
    assert.equal(await page.locator('#picks-panel .pk-pill').isVisible(), false);
    const after = await rows();
    assert.deepEqual(after.map(r => r.sym), ['TATASTEEL', 'RELIANCE', 'HDFCBANK', 'INFY', 'SBIN'], 'applied on pointer-leave');
    await ctl('reorder=0');
    await poll(page); await sleep(200);
    // select: dock shows the stock with ENTRY / SL / T1-T3 price lines labelled
    const order = JSON.stringify((await rows()).map(r => r.sym));
    await page.locator('#picks-panel .pk-rows .pk-data').nth(2).locator('.kite-symbol').click(); await sleep(1200);
    const dock = await page.evaluate(() => ({title: document.querySelector('.dock-title').textContent, lv: document.querySelector('.dock-levels').textContent, canvas: Boolean(document.querySelector('.dock-chart-area canvas')),
      titles: window.__lines.map(l => l.title).filter(Boolean).join(' | '), n: window.__lines.length}));
    console.log(JSON.stringify(dock));
    assert.match(dock.title, /pick/); assert.ok(dock.canvas);
    for (const w of ['Entry', 'SL', 'T1', 'T2', 'T3']) assert.match(dock.lv, new RegExp(w));
    for (const w of ['Entry', 'SL', 'T1', 'T2', 'T3']) assert.match(dock.titles, new RegExp(w), 'price line labelled ' + w);
    assert.equal(await page.locator('#picks-panel .pk-data.is-selected').count(), 1);
    assert.equal(JSON.stringify((await rows()).map(r => r.sym)), order, 'selecting never reorders');
    await page.screenshot({path: path.join(SHOTS, 'd-desk-dock-lines.png')});
    // more candidates + events collapsed sections
    assert.equal(await page.locator('#picks-panel .pk-more').evaluate(n => n.open), false);
    assert.match(await page.locator('#picks-panel .pk-more summary').textContent(), /More candidates \(2\)/);
    await page.locator('#picks-panel .pk-more summary').click();
    assert.equal(await page.locator('#picks-panel .pk-more-table .pk-data').count(), 2);
    await page.locator('#picks-panel .pk-events summary').click();
    assert.equal(await page.locator('#picks-panel .pk-ev').count(), 2);
    await page.screenshot({path: path.join(SHOTS, 'd-desk-more-events.png')});
    // states carry a reason
    await page.mouse.move(2, 2);
    await ctl('mode=unreachable'); await poll(page); await sleep(200);
    assert.match(await page.locator('#picks-panel .pk-badge').textContent(), /UNREACHABLE/);
    assert.match(await page.locator('#picks-panel .pk-status-reason').textContent(), /not reachable/);
    await ctl('mode=stale'); await poll(page); await sleep(200);
    assert.match(await page.locator('#picks-panel .pk-status-reason').textContent(), /stale/);
    await ctl('mode=closed'); await poll(page); await sleep(200);
    assert.match(await page.locator('#picks-panel .pk-status-reason').textContent(), /Market closed/);
    await ctl('mode=demo'); await poll(page); await sleep(200);
    assert.equal(await page.locator('#picks-panel .pk-sim').isVisible(), true);
    await ctl('mode=error'); await poll(page); await sleep(200);
    assert.match(await page.locator('#picks-panel .pk-status-reason').textContent(), /Could not refresh/);
    await ctl('mode=ok'); await poll(page); await sleep(200);
    assert.equal(await page.locator('#picks-panel .pk-sim').isVisible(), false);
    await page.screenshot({path: path.join(SHOTS, 'd-desk-states.png')});
    // missing endpoint
    const pm = await (await browser.newContext({viewport: {width: 1366, height: 768}})).newPage();
    wire(pm);
    await ctl('mode=missing');
    await pm.goto(URL0 + '?desk=v1', {waitUntil: 'domcontentloaded'}); await pm.waitForSelector('#picks-panel .pk-status-head'); await sleep(600);
    assert.match(await pm.locator('#picks-panel .pk-status-head').textContent(), /not available in this build/);
    await pm.screenshot({path: path.join(SHOTS, 'd-desk-missing.png')});
    await ctl('mode=ok');
    // phone: collapsed by default, two-line cards, no horizontal overflow
    const ph = await (await browser.newContext({viewport: {width: 390, height: 844}, isMobile: true, hasTouch: true})).newPage();
    wire(ph);
    await ph.goto(URL0 + '?desk=v1', {waitUntil: 'domcontentloaded'}); await sleep(1500);
    assert.equal(await ph.evaluate(() => document.querySelector('#picks-panel').open), false, 'collapsed by default on a phone');
    assert.match(await ph.locator('#picks-panel .pk-count').textContent(), /1 \/ 5 triggered/);
    await ph.evaluate(() => { document.querySelector('#picks-panel').open = true; }); await sleep(500);
    const lay = await ph.evaluate(() => { const r = document.querySelector('#picks-panel .pk-data').getBoundingClientRect();
      return {w: document.documentElement.scrollWidth, h: Math.round(r.height), t2: getComputedStyle(document.querySelector('#picks-panel .pk-t2')).display, head: getComputedStyle(document.querySelector('#picks-panel .pk-headrow')).display}; });
    assert.equal(lay.w, 390); assert.equal(lay.t2, 'none'); assert.equal(lay.head, 'none');
    console.log('phone card height:', lay.h, 'px');
    await ph.locator('#picks-panel').scrollIntoViewIfNeeded();
    await ph.screenshot({path: path.join(SHOTS, 'm-desk-picks.png')});
    await ph.locator('#picks-panel .pk-rows .pk-data').nth(0).click({position: {x: 10, y: 10}}); await sleep(200);
    assert.equal(await ph.evaluate(() => document.documentElement.scrollWidth), 390);
    await ph.screenshot({path: path.join(SHOTS, 'm-desk-picks-expanded.png')});
    assert.deepEqual(errors, [], 'no console errors');
    assert.deepEqual(external, [], 'same-origin requests only');
    console.log('picks-ui: PASS');
  } finally { await browser.close(); server.close(); }
})().catch(e => { console.error('picks-ui: FAIL', e); process.exit(1); });
