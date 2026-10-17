// T-337 browser test of "Today's game plan" against SIMULATED fixtures (no Kite, no engine, no orders).
// Serves the real dashboard files plus a tiny fixture API on a spare port; drives headless Chromium at 1366x768 and 390x844.
// Run (WSL): node tests/e2e/plan-ui.cjs     env: PLAYWRIGHT_MODULE, SHOTS=dir      Exit 0 when every assertion passes.
const http = require('node:http');
const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const DASH = path.resolve(__dirname, '../../mia/orchestrator/dashboard');
const LIB = path.resolve(__dirname, '../../mia/orchestrator/dashboard/vendor/lightweight-charts.js');
const PW = process.env.PLAYWRIGHT_MODULE || '/opt/marketmind/mia/athena/app/client/node_modules/@playwright/test';
const SHOTS = process.env.SHOTS || path.resolve(__dirname, '../../evidence/private/ui-review/plan');
const sleep = ms => new Promise(r => setTimeout(r, ms));
const CTL = {mode: 'full', session: 'PRE_OPEN', tick: 0};
let planCalls = 0;
const idx = (sym, base, full) => full ? {symbol: sym, spot: base + 60, pdc: base, pdh: base + 150, pdl: base - 200, spot_vs_pdc_pct: 0.24, gap_pct: 0.31, pcr: 1.12, pcr_band: 'BALANCED',
  resistance_wall: {strike: base + 300}, support_wall: {strike: base - 300}, max_pain: base, source: 'KITE_LIVE', as_of: null, stale: false, reasons: {}}
  : {symbol: sym, spot: null, pdc: null, pdh: null, pdl: null, spot_vs_pdc_pct: null, gap_pct: null, pcr: null, pcr_band: null, resistance_wall: null, support_wall: null, max_pain: null,
    source: null, as_of: null, stale: null, reasons: Object.fromEntries(['spot', 'pdc', 'pdh', 'pdl', 'spot_vs_pdc_pct', 'gap_pct', 'pcr', 'max_pain', 'support_wall', 'resistance_wall'].map(k => [k, 'fixture: not held']))};
function watchRow(i, side) {
  const e = 1000 + i * 100;
  return {symbol: ['RELIANCE', 'TATASTEEL', 'HDFCBANK', 'INFY', 'SBIN'][i], side, status: 'WATCHING', rank: i + 1, entry: e, stop: side === 'BUY' ? e - 15 : e + 15, targets: [e + 25, e + 40], rr_t1: 1.6, tags: ['GAP_UP'],
    triggers: ['If price trades above ' + e + ' then the setup has triggered: stop ' + (e - 15) + ', first target ' + (e + 25) + '.', 'If price reaches ' + (e + 25) + ' then target 1 is hit: the plan\'s first take-profit level.', 'If price moves below ' + (e - 15) + ' before the entry then the idea is invalid; if after the entry, the stop is hit.']};
}
function scanRow(i, dir) {
  return {symbol: ['SBIN', 'ITC', 'LT', 'TCS', 'AXISBANK'][i], ltp: 800 + i, change_pct: dir === 'up' ? 2 - i * 0.3 : -2 + i * 0.3, pdc: 790, pdh: 810, pdl: 785, tags: ['BREAKOUT_PDH'], banned: i === 1,
    triggers: dir === 'up' ? ['If price trades above PDH 810 then it is a breakout of yesterday\'s high.', 'If price falls back below PDC 790 then the day\'s gain is gone.'] : ['If price trades below PDL 785 then it is a breakdown of yesterday\'s low.']};
}
function plan() {
  planCalls += 1;
  const full = CTL.mode === 'full';
  const chk = full ? [['kite', 'Kite connected', 'OK', 'Kite token state: VALID'], ['go_no_go', 'Morning go/no-go', 'OK', 'GO at 06/10 08:30'], ['engine', 'Engine mode', 'OK', 'engine mode LIVE'], ['session', 'Exchange session', 'OK', 'Pre-open'], ['quiet', 'Alert quiet window', 'INFO', 'New idea alerts are collected silently 09:15-09:30 IST (15 min)']]
    : [['kite', 'Kite connected', 'UNKNOWN', 'token state unknown'], ['go_no_go', 'Morning go/no-go', 'UNKNOWN', 'no go/no-go result is readable'], ['engine', 'Engine mode', 'UNKNOWN', 'signal engine not answering'], ['session', 'Exchange session', 'UNKNOWN', 'session mode unknown'], ['quiet', 'Alert quiet window', 'UNKNOWN', 'quiet window not configured']];
  return {schema: 'premarket_plan/1', label: 'Decision support - not orders', as_of: new Date().toISOString(), session: '2026-10-06', session_mode: full ? CTL.session : null,
    backdrop: {indices: {NIFTY: idx('NIFTY', 24500, full), BANKNIFTY: idx('BANKNIFTY', 52000, full)},
      regime: full ? {canonical: 'TREND_UP', native: 'TRENDING_BULLISH', as_of: 'x', reasons: {}} : {canonical: null, reasons: {canonical: 'no regime snapshot'}},
      india_vix: full ? {value: 13.4 + CTL.tick * 0.01, reasons: {}} : {value: null, reasons: {value: 'India VIX not available'}}},
    // T-882: the server's words state the Kite cash fact; no 1R / daily budget (premarket_plan.risk_block)
    risk: full ? {words: 'Kite start-of-day cash Rs 500,000. No personal risk percent or daily budget: each card shows its rupee loss per lot at the stop (all-in) and the lots your Kite cash allows.', equity: 500000, one_r_rupees: null, reasons: {}}
      : {words: 'Kite start-of-day cash: UNAVAILABLE (Kite margins not read yet). No personal risk percent or daily budget: each card shows its rupee loss per lot at the stop (all-in) and the lots your Kite cash allows.', equity: null, one_r_rupees: null, reasons: {equity: 'equity unknown'}},
    calendar: full ? {events_today: [{kind: 'RBI_POLICY', label: 'RBI policy', symbols: []}], fno_ban: ['IDEA', 'RBLBANK'], holiday_adjacent: ['Tomorrow is an exchange holiday'], reasons: {}}
      : {events_today: [], events_reason: 'none listed', fno_ban: null, holiday_adjacent: null, reasons: {fno_ban: 'ban list not loaded', holiday_adjacent: 'calendar unreadable'}},
    watch: full ? {picks: [0, 1, 2, 3, 4].map(i => watchRow(i, i % 2 ? 'SELL' : 'BUY')), rising: [0, 1, 2, 3, 4].map(i => scanRow(i, 'up')), falling: [0, 1, 2].map(i => scanRow(i, 'down')), reasons: {}}
      : {picks: [], rising: [], falling: [], reasons: {picks: 'the picks board has no picks yet', scanner: 'scanner unavailable'}},
    yesterday: full ? {session: '2026-10-05', counts: {triggered: 3, t1_before_stop: 1, stop_first: 1, open: 0, not_entered: 1}, total_r: 0.5, r_known: 2, reasons: {}}
      : {session: null, counts: null, total_r: null, r_known: 0, reasons: {counts: 'outcomes unavailable'}},
    checklist: chk.map(([id, label, state, detail]) => ({id, label, state, detail})), notes: []};
}
const json = (res, body, status = 200) => { res.writeHead(status, {'content-type': 'application/json'}); res.end(JSON.stringify(body)); };
const server = http.createServer((req, res) => {
  const u = new URL(req.url, 'http://x'), p = u.pathname;
  if (p === '/__ctl') { for (const [k, v] of u.searchParams) CTL[k] = /^\d+$/.test(v) ? Number(v) : v; return json(res, CTL); }
  if (p === '/') { res.writeHead(200, {'content-type': 'text/html'}); return res.end(fs.readFileSync(path.join(DASH, 'index.html'))); }
  if (p === '/chart-library.js') { res.writeHead(200, {'content-type': 'text/javascript'}); return res.end(fs.readFileSync(LIB)); }
  const m = /^\/([a-z-]+\.(js|css))$/.exec(p);
  if (m && fs.existsSync(path.join(DASH, m[1]))) { res.writeHead(200, {'content-type': m[2] === 'js' ? 'text/javascript' : 'text/css'}); return res.end(fs.readFileSync(path.join(DASH, m[1]))); }
  if (p === '/api/orchestrator/premarket-plan') return CTL.mode === 'missing' ? json(res, {detail: 'Not Found'}, 404) : CTL.mode === 'error' ? json(res, {detail: 'boom'}, 500) : json(res, plan());
  if (p === '/api/orchestrator/session/mode') return CTL.session === 'none' ? json(res, {detail: 'nf'}, 404) : json(res, {mode: CTL.session});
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
  try {
    const page = await (await browser.newContext({viewport: {width: 1366, height: 768}})).newPage();
    wire(page);
    await page.goto(URL0 + '?desk=v1', {waitUntil: 'domcontentloaded'});
    await page.waitForSelector('#plan-panel .pl-badge-good');
    await sleep(600);
    const place = await page.evaluate(() => { const p = document.getElementById('plan-panel'), n = p.nextElementSibling, r = p.getBoundingClientRect();
      return {next: n && n.className, open: p.open, top: Math.round(r.top), h: Math.round(r.height)}; });
    assert.match(place.next, /mon-active/, 'plan sits directly above Active trades');
    assert.equal(place.open, true, 'open before 09:15 (PRE_OPEN)');
    console.log('plan panel at 1366x768:', JSON.stringify(place));
    const text = await page.locator('#plan-panel').innerText();
    for (const s of ['Decision support - not orders', 'Regime TREND UP', 'India VIX 13.4', 'Kite start-of-day cash Rs 500,000', 'RBI_POLICY', 'IDEA, RBLBANK', 'Tomorrow is an exchange holiday', '3 triggered', 'Total +0.5R', 'Kite connected', 'F&O BAN'])
      assert.ok(text.includes(s), 'missing text: ' + s);
    // T-882: the risk line is the server's words verbatim (the Kite cash fact), and no 1R / daily budget anywhere
    assert.ok(text.includes('Kite start-of-day cash Rs 500,000. No personal risk percent or daily budget: each card shows its rupee loss per lot at the stop (all-in) and the lots your Kite cash allows.'), 'risk words verbatim');
    assert.doesNotMatch(text, /1R|Daily budget Rs/);
    assert.doesNotMatch(text, /1R = /);   // T-882: no personal 1R (the plan states the Kite cash fact)
    assert.doesNotMatch(text, /Personal guardrails|1,500|2,500/, 'no old guardrail prefix or fixed Rs 1,500 / 2,500 ceilings');
    assert.equal(await page.locator('#plan-panel .pl-w:visible').count(), 5 + 3 + 3);
    await page.screenshot({path: path.join(SHOTS, 'd-open-full.png')});
    // stability: a refresh patches in place - same DOM nodes, same positions, no layout shift
    const snap = () => page.evaluate(() => [...document.querySelectorAll('#plan-panel .pl-w')].map(n => { n.__id = n.__id || Math.random(); const r = n.getBoundingClientRect(); return [n.__id, Math.round(r.top), Math.round(r.height)]; }));
    const before = await snap(), calls0 = planCalls;
    await ctl('tick=7'); await page.evaluate(() => window.MIA_PLAN.poll()); await sleep(300);
    assert.ok(planCalls > calls0);
    assert.deepEqual(await snap(), before, 'rows keep node identity and position across a refresh');
    assert.match(await page.locator('#plan-panel').innerText(), /India VIX 13\.47/);
    // user toggle survives a refresh
    await page.locator('#plan-panel > summary').click(); await page.evaluate(() => window.MIA_PLAN.poll()); await sleep(300);
    assert.equal(await page.evaluate(() => document.getElementById('plan-panel').open), false);
    // all-unknown state: dashes with reasons, no invented numbers
    await ctl('mode=unknown'); await page.evaluate(() => { document.getElementById('plan-panel').open = true; return window.MIA_PLAN.poll(); }); await sleep(400);
    const unk = await page.locator('#plan-panel').innerText();
    // T-882: no 1R / daily budget lines; the Kite cash fact is UNAVAILABLE with its reason
    assert.match(unk, /Kite start-of-day cash: UNAVAILABLE/); assert.doesNotMatch(unk, /1R|Daily budget/); assert.match(unk, /Equity unknown/);
    assert.doesNotMatch(unk, /Personal guardrails|1,500|2,500/, 'unknown risk is UNAVAILABLE, never an invented figure'); assert.match(unk, /F&O ban list: unknown/); assert.match(unk, /none right now|picks board has no picks/);
    assert.equal(await page.locator('#plan-panel .pl-w:visible').count(), 0);
    assert.ok((await page.locator('#plan-panel .pl-null').count()) > 10);
    assert.match(await page.locator('#plan-panel .pl-idx .pl-null').first().getAttribute('title'), /fixture: not held/);
    await page.screenshot({path: path.join(SHOTS, 'd-open-unknown.png')});
    // collapsed by default once the market is open (LIVE) and when the mode endpoint is missing after 09:15 handled by the clock
    await ctl('mode=full&session=LIVE');
    await page.reload({waitUntil: 'domcontentloaded'}); await page.waitForSelector('#plan-panel .pl-badge-good'); await sleep(600);
    assert.equal(await page.evaluate(() => document.getElementById('plan-panel').open), false, 'collapsed while LIVE');
    await page.screenshot({path: path.join(SHOTS, 'd-collapsed-live.png')});
    // missing endpoint
    await ctl('mode=missing&session=PRE_OPEN');
    await page.reload({waitUntil: 'domcontentloaded'}); await page.waitForSelector('#plan-panel .pl-badge-na, #plan-panel .pl-badge-error, #plan-panel .pl-status:not([hidden])'); await sleep(600);
    assert.match(await page.locator('#plan-panel .pl-status').textContent(), /not available in this build/);
    await page.screenshot({path: path.join(SHOTS, 'd-missing.png')});
    // phone: no horizontal overflow, readable layout
    await ctl('mode=full&session=PRE_OPEN');
    const ph = await (await browser.newContext({viewport: {width: 390, height: 844}, isMobile: true, hasTouch: true})).newPage();
    wire(ph);
    await ph.goto(URL0 + '?desk=v1', {waitUntil: 'domcontentloaded'}); await ph.waitForSelector('#plan-panel .pl-badge-good'); await sleep(600);
    assert.equal(await ph.evaluate(() => document.documentElement.scrollWidth), 390, 'no horizontal overflow on the phone');
    await ph.locator('#plan-panel').scrollIntoViewIfNeeded();
    await ph.screenshot({path: path.join(SHOTS, 'm-open.png')});
    assert.deepEqual(errors, [], 'no console errors');
    assert.deepEqual(external, [], 'same-origin requests only');
    console.log('plan-ui: PASS');
  } finally { await browser.close(); server.close(); }
})().catch(e => { console.error('plan-ui: FAIL', e); process.exit(1); });
