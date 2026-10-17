// T-310 / T-311 browser test of the Scanner panel against SIMULATED fixtures (no Kite, no engine, no orders).
// Serves the real dashboard files from mia/orchestrator/dashboard plus a tiny fixture API on a spare port, then drives
// headless Chromium at 1366x768 and 390x844. Run (WSL):
//   node tests/e2e/scanner-ui.cjs            env: PLAYWRIGHT_MODULE (default: the deployed client's @playwright/test)
// Exit 0 when every assertion passes.
const http = require('node:http');
const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const DASH = path.resolve(__dirname, '../../mia/orchestrator/dashboard');
const LIB = path.resolve(__dirname, '../../mia/orchestrator/dashboard/vendor/lightweight-charts.js');
const PW = process.env.PLAYWRIGHT_MODULE || '/opt/marketmind/mia/athena/app/client/node_modules/@playwright/test';
const sleep = ms => new Promise(r => setTimeout(r, ms));
const CTL = {mode: 'ok', shuffle: 0};
let scans = 0;
const SYMS = ['ABC', 'DEF', 'GHI', 'JKL', 'MNO', 'PQR', 'STU', 'VWX', 'YZA', 'BCD', 'EFG', 'HIJ', 'KLM', 'NOP', 'QRS'];
function row(sym, i, dir) {
  const pdc = 100 + i * 7, chg = dir * (3.9 - i * 0.2 + (CTL.shuffle ? Math.sin(scans * 1.7 + i * 2.1) * 1.2 : 0));
  const ltp = +(pdc * (1 + chg / 100)).toFixed(2), pdh = +(pdc * 1.01).toFixed(2), pdl = +(pdc * 0.985).toFixed(2);
  const tag = dir > 0 && ltp > pdh ? 'BREAKOUT_PDH' : dir < 0 && ltp < pdl ? 'BREAKDOWN_PDL' : null;
  return {symbol: sym, instrument_token: 5000 + i, ltp, pdc, change_pct: +chg.toFixed(2), change_abs: +(ltp - pdc).toFixed(2), strong: Math.abs(chg) >= 2,
    gap_pct: i % 4 === 0 ? dir * 1.2 : 0.1, pdh, pdl, day_high: ltp, day_low: ltp, orb: {formed: true, high: pdh, low: pdl}, rel_volume: i % 6 === 5 ? null : 1.2,
    tag, tags: tag ? [tag] : [], prefilter: {ce: dir > 0, pe: dir < 0}, tick_age_s: 1};
}
function scanner() {
  scans += 1;
  const base = {as_of: new Date().toISOString(), session_open: true, mode: 'observe', thresholds: {min_move_pct: 0.5, strong_move_pct: 2, gap_min_pct: 0.5, orb_minutes: 15, confirm_on_close: true, top_n: 15},
    universe: 217, ticking: 214, stale: false, reason: null, context: [{symbol: 'NIFTY 50', ltp: 22450.1, pdc: 22380, change_pct: 0.31, gap_pct: 0.1, tag: 'INSIDE', tags: ['INSIDE']}],
    counts: {rising: 61, falling: 47, flat: 106, breakout: 9, breakdown: 6}, rising: [], falling: [], breakouts: [], breakdowns: []};
  if (CTL.mode === 'unreachable') return {...base, engine: 'UNREACHABLE', stale: true, reason: 'ENGINE_UNREACHABLE', ticking: 0};
  const rising = SYMS.map((s, i) => row(s, i, 1)).sort((a, b) => b.change_pct - a.change_pct);
  const falling = SYMS.map((s, i) => row(s, i, -1)).sort((a, b) => a.change_pct - b.change_pct);
  return {...base, rising, falling};
}
const indicators = sym => ({symbol: sym, as_of: new Date().toISOString(), warm: {'5m': true, '15m': true, '60m': false}, price: {ltp: 101.5, pdc: 98, pdh: 99.5, pdl: 96.8, change_pct: 3.57, gap_pct: 1.2, tag: 'BREAKOUT_PDH'},
  tf: {'5m': {close: 101.4, ema9: 100.9, ema21: 100.2, ema44: 99.7, ema200: 97, rsi14: 62.1, atr14: 0.84, vol_ma20: 18000, vwap: 100.6}, '15m': {close: 101.3}, '60m': {rsi14: null}},
  rules: {ce: {state: 'WATCH', conditions: [{id: 'C1', label: 'price > 200 EMA (15m)', ok: true, value: 101.3}, {id: 'C2', label: 'RSI > 55', ok: false, value: 48}, {id: 'C3', label: 'VWAP', ok: null, value: null}]}, pe: {state: 'IDLE', conditions: []}},
  prefilter: {enabled: true, ce: true, pe: false}, indicator_backend: 'numpy'});
function candles() {
  const out = []; let t = Math.floor(Date.now() / 1000 / 900) * 900 - 100 * 900, p = 100;
  for (let i = 0; i < 100; i += 1) { const o = p, c = p + Math.sin(i / 5) * 2; out.push({time: t, open: o, high: Math.max(o, c) + 1, low: Math.min(o, c) - 1, close: c}); p = c; t += 900; }
  return {candles: out, vwap: [], markers: []};
}
const json = (res, body, status = 200) => { res.writeHead(status, {'content-type': 'application/json'}); res.end(JSON.stringify(body)); };
const server = http.createServer((req, res) => {
  const u = new URL(req.url, 'http://x'), p = u.pathname;
  if (p === '/__ctl') { for (const [k, v] of u.searchParams) CTL[k] = v; return json(res, CTL); }
  if (p === '/') { res.writeHead(200, {'content-type': 'text/html'}); return res.end(fs.readFileSync(path.join(DASH, 'index.html'))); }
  if (p === '/chart-library.js') { res.writeHead(200, {'content-type': 'text/javascript'}); return res.end(fs.readFileSync(LIB)); }
  const m = /^\/([a-z-]+\.(js|css))$/.exec(p);
  if (m && fs.existsSync(path.join(DASH, m[1]))) { res.writeHead(200, {'content-type': m[2] === 'js' ? 'text/javascript' : 'text/css'}); return res.end(fs.readFileSync(path.join(DASH, m[1]))); }
  if (p === '/api/orchestrator/scanner') return CTL.mode === 'missing' ? json(res, {detail: 'Not Found'}, 404) : json(res, scanner());
  if (p.startsWith('/api/orchestrator/indicators/')) return json(res, indicators(p.split('/').pop()));
  if (p === '/api/orchestrator/watch/chart') return json(res, candles());
  json(res, {detail: 'fixture: not found', items: []}, 404);
});
(async () => {
  const {chromium} = require(PW);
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
  try {
    const page = await (await browser.newContext({viewport: {width: 1366, height: 768}})).newPage();
    wire(page);
    await page.addInitScript(() => { try { localStorage.setItem('scanner-open', '1'); } catch {} });   // T-338: collapsed by default now
    await page.goto(URL0 + '?desk=v1', {waitUntil: 'domcontentloaded'});
    await page.waitForSelector('.scan-rising .scan-row:not(.scan-headrow)');
    const snap = () => page.evaluate(() => [...document.querySelectorAll('.scan-rising .scan-row:not(.scan-headrow)')].map(n => { n.__id = n.__id || Math.random(); return [n.dataset.symbol, n.__id, n.querySelector('.c-chg').textContent]; }));
    assert.equal((await snap()).length, 15);
    // 5 polls with re-ranking: same DOM nodes, values change, order changes (pointer away)
    await ctl('shuffle=1'); await page.mouse.move(2, 2);
    let prev = await snap(), reranked = false, changed = false;
    for (let i = 0; i < 5; i += 1) {
      await page.evaluate(() => window.MIA_SCANNER.poll()); await sleep(300);
      const cur = await snap(), ids = Object.fromEntries(prev.map(r => [r[0], r[1]]));
      assert.ok(cur.every(r => ids[r[0]] === r[1]), 'rows keep their DOM nodes');
      reranked ||= cur.map(r => r[0]).join() !== prev.map(r => r[0]).join();
      changed ||= cur.some(r => (prev.find(x => x[0] === r[0]) || [])[2] !== r[2]);
      prev = cur;
    }
    assert.ok(reranked && changed, 're-ranks and values change on the tick');
    // hover freeze: order fixed, values patched, pill shows, applied on leave
    await page.locator('.scan-rising .scan-row:not(.scan-headrow)').nth(2).scrollIntoViewIfNeeded();   // T-338: layout moved; keep the row inside the viewport
    const box = await page.locator('.scan-rising .scan-row:not(.scan-headrow)').nth(2).boundingBox();
    await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
    const before = await snap();
    for (let i = 0; i < 3; i += 1) { await page.evaluate(() => window.MIA_SCANNER.poll()); await sleep(300); }
    const during = await snap();
    assert.equal(during.map(r => r[0]).join(), before.map(r => r[0]).join(), 'order frozen while hovering');
    assert.ok(during.some((r, i) => r[2] !== before[i][2]), 'values still patched in place');
    assert.match(await page.locator('.scan-pill').textContent(), /updates ▲/);
    await page.mouse.move(2, 2); await sleep(300);
    assert.equal(await page.locator('.scan-pill').isVisible(), false);
    await ctl('shuffle=0');
    // select: dock + indicators, nothing reordered
    const order = JSON.stringify(await snap());
    await page.locator('.scan-rising .scan-row:not(.scan-headrow)').nth(1).click(); await sleep(1000);
    const sel = await page.evaluate(() => ({title: document.querySelector('.dock-title').textContent, canvas: Boolean(document.querySelector('.dock-chart-area canvas')),
      ind: document.querySelector('.scan-ind-title').textContent, ema9: document.querySelectorAll('.scan-ind-table tbody tr')[1].children[1].textContent,
      none: document.querySelectorAll('.scan-ind-table tbody tr')[1].children[2].textContent, conds: [...document.querySelectorAll('.scan-rule')[0].querySelectorAll('.scan-cond')].map(c => c.className.split(' ')[1])}));
    assert.match(sel.title, /scanner/); assert.ok(sel.canvas); assert.match(sel.ind, /Indicators · /);
    assert.equal(sel.ema9, '100.90'); assert.equal(sel.none, '—'); assert.deepEqual(sel.conds, ['cond-ok', 'cond-no', 'cond-unk']);
    assert.equal(JSON.stringify(await snap()), order, 'selecting never reorders');
    // engine states are explained
    await page.mouse.move(2, 2); await ctl('mode=unreachable'); await page.evaluate(() => window.MIA_SCANNER.poll()); await sleep(400);
    assert.match(await page.locator('.scan-badge').textContent(), /UNREACHABLE/);
    assert.match(await page.locator('.scan-rising .scan-empty').textContent(), /not reachable/);
    await ctl('mode=missing'); await page.evaluate(() => window.MIA_SCANNER.poll()); await sleep(400);
    assert.match(await page.locator('.scan-status').textContent(), /not available in this build/);
    await ctl('mode=ok');
    // phone: one list at a time, no horizontal overflow
    const ph = await (await browser.newContext({viewport: {width: 390, height: 844}, isMobile: true, hasTouch: true})).newPage();
    wire(ph);
    await ph.goto(URL0 + '?desk=v1', {waitUntil: 'domcontentloaded'}); await sleep(1500);
    assert.equal(await ph.evaluate(() => document.querySelector('#scanner-panel').open), false, 'collapsed by default on a phone');
    await ph.evaluate(() => { document.querySelector('#scanner-panel').open = true; }); await sleep(600);
    const lay = await ph.evaluate(() => ({w: document.documentElement.scrollWidth, r: getComputedStyle(document.querySelector('.scan-rising')).display, f: getComputedStyle(document.querySelector('.scan-falling')).display}));
    assert.equal(lay.w, 390); assert.equal(lay.f, 'none'); assert.notEqual(lay.r, 'none');
    await ph.locator('.scan-side', {hasText: 'Falling'}).click();
    assert.equal(await ph.evaluate(() => getComputedStyle(document.querySelector('.scan-rising')).display), 'none');
    assert.equal(await ph.evaluate(() => document.documentElement.scrollWidth), 390);
    assert.deepEqual(errors, [], 'no console errors');
    assert.deepEqual(external, [], 'same-origin requests only');
    console.log('scanner-ui: PASS');
  } finally { await browser.close(); server.close(); }
})().catch(e => { console.error('scanner-ui: FAIL', e); process.exit(1); });
