// T-236 / R-082 browser test of the "Session outcomes" panel against SIMULATED fixtures (no Kite, no engine, no orders).
// Serves the real dashboard files from mia/orchestrator/dashboard plus a tiny fixture API on a spare port, then drives
// headless Chromium at 1366x768 and 390x844. Run (WSL):
//   node tests/e2e/outcomes-ui.cjs     env: PLAYWRIGHT_MODULE (default: the deployed client's @playwright/test), SHOTS=dir
// Screenshots go under evidence/private/ui-review/outcomes/. Exit 0 when every assertion passes.
const http = require('node:http');
const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const DASH = path.resolve(__dirname, '../../mia/orchestrator/dashboard');
const LIB = path.resolve(__dirname, '../../mia/orchestrator/dashboard/vendor/lightweight-charts.js');
const PW = process.env.PLAYWRIGHT_MODULE || '/opt/marketmind/mia/athena/app/client/node_modules/@playwright/test';
const SHOTS = process.env.SHOTS || path.resolve(__dirname, '../../evidence/private/ui-review/outcomes');
const sleep = ms => new Promise(r => setTimeout(r, ms));
const CTL = {mode: 'ok', tick: 0, extra: 0};
const calls = [];
const GATE = {verdict: 'HOLD', code: 'NOT_CERTIFIED', mode: 'shadow', reason: 'no certification'};
function row(id, o) {
  return {idea_id: id, symbol: 'NIFTY', tradingsymbol: 'NIFTY26OCT24500CE', kind: 'OPTION', side: 'BUY', family: 'STAGED_BREAKOUT', provenance: 'LIVE', status: 'CLOSED',
    triggered_at: '2026-10-06T10:00:00+05:30', entry_at: '2026-10-06T10:20:00+05:30', entry: 100, stop: 85, targets: [120, 135, 150], lot_size: 75,
    outcome: 'T1_BEFORE_STOP', outcome_at: '2026-10-06T10:40:00+05:30', exit_price: 120, minutes_to_outcome: 20, r_multiple: 1.333, mfe_r: 1.6, mae_r: -0.2,
    gross_rupees_1_lot: 1500, costs_rupees_1_lot: 88.4, net_rupees_1_lot: 1411.6, regime: {market_regime: 'TREND_UP'}, regime_label: 'TREND_UP',
    gates: {backtest: GATE, risk: {verdict: 'PASS', failed: []}}, failure_code: null, failure_reason: null, ...o};
}
function report() {
  const items = [
    row('A', {}),
    row('B', {tradingsymbol: 'RELIANCE26OCT1400CE', symbol: 'RELIANCE', family: 'OPENING_RANGE', outcome: 'STOP_FIRST', r_multiple: -1, exit_price: 85, gross_rupees_1_lot: -1125, costs_rupees_1_lot: 80, net_rupees_1_lot: -1205 + CTL.tick,
      failure_code: 'STOP_HIT', failure_reason: 'stop 14 min after the entry alert; best excursion +0.30R before it', regime_label: null, regime: null, gates: {backtest: null, risk: null}}),
    row('C', {outcome: 'OPEN', outcome_at: null, exit_price: null, r_multiple: null, net_rupees_1_lot: null, gross_rupees_1_lot: null, costs_rupees_1_lot: null, status: 'ACTIVE'}),
    row('D', {outcome: 'EXPIRED', failure_code: 'TIME_EXIT', failure_reason: 'time exit', r_multiple: null, net_rupees_1_lot: null, gross_rupees_1_lot: null, costs_rupees_1_lot: null, lot_size: null}),
    row('E', {outcome: 'NOT_ENTERED', entry_at: null, outcome_at: null, exit_price: null, r_multiple: null, net_rupees_1_lot: null, gross_rupees_1_lot: null, costs_rupees_1_lot: null}),
    row('S', {provenance: 'SIMULATED', family: 'DEMO_FAMILY'})];
  if (CTL.extra) items.push(row('F', {family: 'LATE_FAMILY', entry_at: '2026-10-06T13:00:00+05:30'}));
  const live = items.filter(i => i.provenance === 'LIVE');
  const c = n => live.filter(i => i.outcome === n).length;
  return {schema: 'session_outcomes/1', session: '2026-10-06', as_of: new Date().toISOString(), mode: 'LIVE', note: 'Decision support, not orders.',
    summary: {counts: {t1_before_stop: c('T1_BEFORE_STOP'), stop_first: c('STOP_FIRST'), expired: c('EXPIRED'), open: c('OPEN'), not_entered: c('NOT_ENTERED'), triggered: live.length, entered: live.length - c('NOT_ENTERED')},
      decided: 3, win_rate: 0.3333, net_rupees_1_lot: 206.6, rupees_known: 2,
      by_family: {OPENING_RANGE: {entered: 1, t1: 0, stop_first: 1, expired: 0, open: 0, net_rupees_1_lot: -1205, rupees_known: 1}, STAGED_BREAKOUT: {entered: 3, t1: 1, stop_first: 0, expired: 1, open: 1, net_rupees_1_lot: 1411.6, rupees_known: 1}},
      by_reason: {STOP_HIT: 1, TIME_EXIT: 1}, excluded_from_live: {SIMULATED: 1}},
    items, costs_basis: 'config/costs.yaml, fallback slippage'};
}
const json = (res, body, status = 200) => { res.writeHead(status, {'content-type': 'application/json'}); res.end(JSON.stringify(body)); };
const server = http.createServer((req, res) => {
  const u = new URL(req.url, 'http://x'), p = u.pathname;
  if (p === '/__ctl') { for (const [k, v] of u.searchParams) CTL[k] = /^\d+$/.test(v) ? Number(v) : v; return json(res, CTL); }
  if (p === '/') { res.writeHead(200, {'content-type': 'text/html'}); return res.end(fs.readFileSync(path.join(DASH, 'index.html'))); }
  if (p === '/chart-library.js') { res.writeHead(200, {'content-type': 'text/javascript'}); return res.end(fs.readFileSync(LIB)); }
  const m = /^\/([a-z-]+\.(js|css))$/.exec(p);
  if (m && fs.existsSync(path.join(DASH, m[1]))) { res.writeHead(200, {'content-type': m[2] === 'js' ? 'text/javascript' : 'text/css'}); return res.end(fs.readFileSync(path.join(DASH, m[1]))); }
  if (p === '/api/orchestrator/session-outcomes') {
    calls.push(u.search);
    return CTL.mode === 'missing' ? json(res, {detail: 'Not Found'}, 404) : CTL.mode === 'error' ? json(res, {detail: 'boom'}, 500) : json(res, report());
  }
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
  const poll = page => page.evaluate(() => window.MIA_OUTCOMES.poll());
  const rows = page => page.evaluate(() => [...document.querySelectorAll('#outcomes-panel .oc-item')].map(n => {
    n.__id = n.__id || Math.random(); const d = n.querySelector('.oc-data');
    return {id: n.__id, sym: n.querySelector('.oc-symt').textContent, out: n.querySelector('.oc-chip').textContent, r: n.querySelector('.oc-r').textContent,
      rs: n.querySelector('.oc-rs').textContent, exp: d.getAttribute('aria-expanded'), sim: n.classList.contains('oc-simrow'), top: Math.round(n.getBoundingClientRect().top)};
  }));
  try {
    const page = await (await browser.newContext({viewport: {width: 1366, height: 768}})).newPage();
    wire(page);
    await page.goto(URL0 + '?desk=v1', {waitUntil: 'domcontentloaded'});
    await page.waitForSelector('#outcomes-panel .oc-item', {state: 'attached'});
    // bottom of the page, collapsed by default, headline visible while collapsed
    const place = await page.evaluate(() => { const p = document.getElementById('outcomes-panel'), app = document.getElementById('app');
      return {open: p.open, last: app.lastElementChild === p, head: p.querySelector('.oc-count').textContent, hidden: p.hidden}; });
    assert.equal(place.open, false); assert.ok(place.last && !place.hidden);
    assert.match(place.head, /5 triggered · 1 T1 · 1 stop · 1 open/, 'excludes the SIMULATED row from the headline');
    await page.locator('#outcomes-panel > summary').click();
    await page.locator('#outcomes-panel').scrollIntoViewIfNeeded();
    await sleep(300);
    const first = await rows(page);
    assert.deepEqual(first.map(r => r.sym), ['NIFTY26OCT24500CE', 'RELIANCE26OCT1400CE', 'NIFTY26OCT24500CE', 'NIFTY26OCT24500CE', 'NIFTY26OCT24500CE', 'NIFTY26OCT24500CE']);
    assert.deepEqual(first.map(r => r.out), ['T1 before stop', 'Stop first', 'Open', 'Expired', 'Not entered', 'T1 before stop']);
    assert.equal(first[0].r, '+1.33R'); assert.equal(first[1].rs, '−1,205'); assert.equal(first[2].r, '—'); assert.equal(first[3].rs, '—', 'null rupees are shown as a dash, not 0');
    assert.equal(first[5].sim, true, 'simulated row marked');
    assert.equal(await page.locator('#outcomes-panel .oc-prov:not([hidden])').count(), 1);
    assert.match(await page.locator('#outcomes-panel .oc-sim').textContent(), /1 SIMULATED row\(s\).*NOT live.*excluded/);
    assert.match(await page.locator('#outcomes-panel .oc-totals').textContent(), /5\s*triggered/);
    assert.match(await page.locator('#outcomes-panel .oc-fam').textContent(), /OPENING RANGE: 0 T1 · 1 stop/);
    assert.match(await page.locator('#outcomes-panel .oc-reasons').textContent(), /STOP HIT: 1/);
    await page.screenshot({path: path.join(SHOTS, 'outcomes-desk.png')});
    // expand + in-place patching: same nodes, same tops, expansion survives polls
    await page.locator('#outcomes-panel .oc-data').nth(1).click();
    assert.equal(await page.locator('#outcomes-panel .oc-data').nth(1).getAttribute('aria-expanded'), 'true');
    const det = await page.locator('#outcomes-panel .oc-item').nth(1).locator('.oc-detail').innerText();
    assert.match(det, /Why it failed: STOP HIT/); assert.match(det, /Regime: not recorded/); assert.match(det, /Backtest gate: not recorded/);
    await page.locator('#outcomes-panel .oc-data').nth(0).click();
    assert.match(await page.locator('#outcomes-panel .oc-item').nth(0).locator('.oc-detail').innerText(), /Backtest gate: HOLD NOT CERTIFIED \(shadow\)[\s\S]*Regime: TREND UP|Regime: TREND UP[\s\S]*Backtest gate: HOLD NOT CERTIFIED/);
    await page.screenshot({path: path.join(SHOTS, 'outcomes-desk-expanded.png')});
    const before = await rows(page);
    await ctl('tick=7'); await poll(page); await sleep(150);
    const after = await rows(page);
    assert.ok(after.every((r, k) => r.id === before[k].id && r.top === before[k].top && r.exp === before[k].exp), 'rows keep node, position and expansion');
    assert.equal(after[1].rs, '−1,198', 'value patched in place');
    await ctl('extra=1'); await poll(page); await sleep(150);
    assert.equal((await rows(page)).length, 7, 'a new idea is appended');
    await ctl('extra=0'); await poll(page); await sleep(150);
    assert.equal((await rows(page)).length, 6);
    // tabs: shown on Triggered and Operations, hidden on Markets
    await page.getByRole('button', {name: 'Markets', exact: true}).click(); await sleep(200);
    assert.equal(await page.locator('#outcomes-panel').isVisible(), false, 'hidden on the Markets tab');
    await page.getByRole('button', {name: 'Operations', exact: true}).click(); await sleep(200);
    assert.equal(await page.locator('#outcomes-panel').isVisible(), true, 'visible on the Operations tab');
    await page.getByRole('button', {name: 'Triggered', exact: true}).click(); await sleep(200);
    // date control re-queries; 30 s poll + hidden-tab guard are wired
    const n = calls.length;
    await page.fill('#outcomes-panel .oc-date input', '2026-10-05');
    await page.dispatchEvent('#outcomes-panel .oc-date input', 'change'); await sleep(300);
    assert.ok(calls.length > n && /date=2026-10-05/.test(calls[calls.length - 1]));
    // states
    await ctl('mode=error'); await poll(page); await sleep(200);
    assert.match(await page.locator('#outcomes-panel .oc-status').textContent(), /Could not refresh/);
    assert.equal((await rows(page)).length, 6, 'last data kept on an error');
    await ctl('mode=ok'); await poll(page); await sleep(200);
    // open state persists
    await page.reload({waitUntil: 'domcontentloaded'}); await page.waitForSelector('#outcomes-panel .oc-item', {state: 'attached'});
    assert.equal(await page.evaluate(() => document.getElementById('outcomes-panel').open), true);
    // missing endpoint
    await ctl('mode=missing'); await poll(page); await sleep(200);
    assert.match(await page.locator('#outcomes-panel .oc-status').textContent(), /not available in this build/);
    assert.equal(await page.locator('#outcomes-panel .oc-rows').isVisible(), false);
    await page.screenshot({path: path.join(SHOTS, 'outcomes-desk-missing.png')});
    await ctl('mode=ok'); await poll(page);
    assert.equal(await page.evaluate(() => getComputedStyle(document.querySelector('#outcomes-panel .oc-rows')).display !== 'none'), true, 'recovers');
    // phone
    const phone = await (await browser.newContext({viewport: {width: 390, height: 844}, isMobile: true, hasTouch: true})).newPage();
    wire(phone);
    await phone.goto(URL0 + '?desk=v1', {waitUntil: 'domcontentloaded'});
    await phone.waitForSelector('#outcomes-panel .oc-item', {state: 'attached'});
    assert.equal(await phone.evaluate(() => document.getElementById('outcomes-panel').open), false, 'collapsed on the phone by default');
    await phone.locator('#outcomes-panel > summary').click();
    await phone.locator('#outcomes-panel').scrollIntoViewIfNeeded(); await sleep(300);
    const fit = await phone.evaluate(() => ({sw: document.documentElement.scrollWidth, cw: document.documentElement.clientWidth,
      wide: [...document.querySelectorAll('#outcomes-panel .oc-row')].filter(r => r.scrollWidth > r.clientWidth + 1).length}));
    assert.ok(fit.sw <= fit.cw + 1, `no horizontal page scroll (${fit.sw} vs ${fit.cw})`); assert.equal(fit.wide, 0, 'no row overflows');
    await phone.screenshot({path: path.join(SHOTS, 'outcomes-phone.png')});
    assert.deepEqual(external, [], 'no external requests'); assert.deepEqual(errors, [], 'no page errors');
    console.log('outcomes-ui: all assertions passed; screenshots in', SHOTS);
  } catch (e) { console.error(e); process.exitCode = 1; }
  finally { await browser.close(); server.close(); }
})();
