// T-335 / T-278 / T-283 / T-331 / T-333 browser test of the Triggered tab (ideas-view.js) against SIMULATED fixtures
// (no Kite, no orders): current / initial stop labels, the live-quote line and blocked Approve, server acknowledgements
// feeding the badge counts and tab title, the early-exit line (row, detail, dock) and the "N new observed signals" INFO line.
// Serves the real dashboard files plus a fixture API on a spare port; headless Chromium at 1366x768 and 390x844.
// Run (WSL): node tests/e2e/ideas-view-ui.cjs     env: PLAYWRIGHT_MODULE. Exit 0 when every assertion passes.
const http = require('node:http');
const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const DASH = path.resolve(__dirname, '../../mia/orchestrator/dashboard');
const LIB = path.resolve(__dirname, '../../mia/orchestrator/dashboard/vendor/lightweight-charts.js');
const PW = process.env.PLAYWRIGHT_MODULE || '/opt/marketmind/mia/athena/app/client/node_modules/@playwright/test';
const sleep = ms => new Promise(r => setTimeout(r, ms));
const store = new Map(), posts = [];
const NOW = () => new Date().toISOString();
const position = {key: 'p1', name: 'NIFTY 24500 CE', tradingsymbol: 'NIFTY26OCT24500CE', exchange: 'NFO', kind: 'OPTION', side: 'BUY', quantity: 65, lots: 1, lot_size: 65,
  avg_price: 100, ltp: 118, pnl: 1350, pnl_pct: 18, stop: 80, initial_stop: 80, current_stop: 100, trailing_stop: 100, stop_trailed: true, levels_valid: true,
  targets: [120, 140], verdict: {action: 'HOLD', headline: 'Above cost, stop at cost'}, opened_at: NOW(), instrument_token: 4242, quote_age_seconds: 3, source: 'PERSONAL',
  early_exit: {active: [{code: 'MOMENTUM_FADE', reason: 'momentum faded 3 bars in a row'}]}};
const liq = (verdict, extra = {}) => ({verdict, reasons: verdict === 'OK' ? [] : [verdict === 'THIN' ? 'spread 4.10% above the 2.5% limit' : 'one-sided book'], source: 'insight', as_of: NOW(),
  spread_pct: verdict === 'NO_QUOTE' ? null : verdict === 'THIN' ? 4.1 : 1.2, bid: 99, ask: 100, volume_lots: verdict === 'THIN' ? 12 : 480, oi_lots: 5200, lot_size: 65,
  limits: {max_spread_pct: 2.5, min_volume_lots: 50, min_oi_lots: 500}, ...extra});
const qItem = (id, sym, over = {}) => ({event_id: id, status: 'PENDING_APPROVAL', category: 'OPTION_IDEA', segment: 'FNO', title: sym, symbol: sym, event_at: NOW(), message: 'SIMULATED idea ' + sym,
  payload: {symbol: 'NIFTY', event_type: 'NEW_IDEA', price: 100, idea_id: 'i-' + id, contract: {tradingsymbol: sym, option_type: 'CE', lot_size: 65, underlying: 'NIFTY', strike: 24500, expiry: '2026-10-27', instrument_token: 9000},
    detail: {stop: 80, targets: [130, 150], reasons: ['SIMULATED reason']}}, risk_gate: {verdict: 'PASS', checks: [], reasons: []}, ...over});
const monitor = () => ({version: 'v1', as_of: NOW(), config: {quote_stale_seconds: 30, dedupe_seconds: 300, closed_linger_seconds: 0}, active: [position], waiting: [], closed_today: [],
  queue: {items: [qItem('q-ok', 'NIFTY26OCT24500CE', {liquidity: liq('OK'), sizing: {fit: 'FITS', unit: 'lots', lots_that_fit: 36, lots_that_fit_by_risk: null, lots_that_fit_by_cash: 36, lots_that_fit_by_capital: null, binding: ['cash'], binding_text: 'cash', one_r_available: null, one_lot_notional: 7500, required_reward_risk: 1.4, information_only: true, decides: 'nothing: personal limits are advisory (D-006); this block is information only'}}), qItem('q-thin', 'NIFTY26OCT24600CE', {liquidity: liq('THIN'), blocked_by: ['LIQUIDITY_THIN']}),
    qItem('q-noq', 'NIFTY26OCT24700CE', {liquidity: liq('NO_QUOTE'), blocked_by: ['LIQUIDITY_NO_QUOTE']}), qItem('q-inv', 'NIFTY26OCT24400CE', {blocked_by: ['INVALID_LEVELS'], levels_issue: 'STOP_NOT_BELOW_ENTRY'})],
  blocked: [], held: [], watch: [], backlog: []},
  alerts: [{event_id: 'a-crit', event_at: NOW(), event_type: 'STOP_HIT', tier: 'critical', category: 'PERSONAL_TRADE', position_id: 'p1', title: 'Stop hit', name: 'NIFTY 24500 CE'},
    {event_id: 'a-act', event_at: NOW(), event_type: 'TARGET_HIT', tier: 'action', category: 'PERSONAL_TRADE', position_id: 'p1', title: 'Target hit', name: 'NIFTY 24500 CE'}]});
const idea = {idea_id: 'i1', kind: 'OPTION', symbol: 'NIFTY', side: 'BUY', status: 'ACTIVE', stored_status: 'ACTIVE', contract_state: 'VALID', entry: 100, stop: 100, initial_stop: 80, stop_trailed: true, levels_valid: true,
  levels_issue: null, targets: [120, 140], score: 71, horizon: null, entry_at: NOW(), reasons: ['SIMULATED'], approval: {}, notified: true,
  contract: {tradingsymbol: 'NIFTY26OCT24500CE', option_type: 'CE', lot_size: 65, underlying: 'NIFTY', strike: 24500, expiry: '2026-10-27', expiry_display: '27 Oct', strike_display: '24500'},
  events: [{event_id: 'e1', type: 'ENTRY', at: NOW(), price: 100, detail: {stop: 80, targets: [120, 140]}}]};
const candles = () => {
  const out = []; let t = Math.floor(Date.now() / 1000 / 300) * 300 - 80 * 300, p = 100;
  for (let i = 0; i < 80; i += 1) { const o = p, c = p + Math.sin(i / 5); out.push({time: t, open: o, high: Math.max(o, c) + 0.5, low: Math.min(o, c) - 0.5, close: c}); p = c; t += 300; }
  return {candles: out, vwap: [], markers: []};
};
const byIdLot = (page, id) => page.locator('.queue-row[data-key="' + id + '"] .idea-lot').first().textContent();
const json = (res, body, status = 200) => { res.writeHead(status, {'content-type': 'application/json'}); res.end(JSON.stringify(body)); };
const server = http.createServer((req, res) => {
  const u = new URL(req.url, 'http://x'), p = u.pathname;
  if (p === '/') { res.writeHead(200, {'content-type': 'text/html'}); return res.end(fs.readFileSync(path.join(DASH, 'index.html'))); }
  if (p === '/chart-library.js') { res.writeHead(200, {'content-type': 'text/javascript'}); return res.end(fs.readFileSync(LIB)); }
  const m = /^\/([a-z-]+\.(js|css))$/.exec(p);
  if (m && fs.existsSync(path.join(DASH, m[1]))) { res.writeHead(200, {'content-type': m[2] === 'js' ? 'text/javascript' : 'text/css'}); return res.end(fs.readFileSync(path.join(DASH, m[1]))); }
  if (p === '/api/orchestrator/monitor') return json(res, monitor());
  if (p === '/api/orchestrator/ideas') return json(res, {items: [idea]});
  if (p === '/api/orchestrator/test-mode') return json(res, {enabled: false});
  if (p === '/api/orchestrator/session/mode') return json(res, {mode: 'LIVE', session: 'ACTIVE', calendar_verified: true});
  if (p === '/api/orchestrator/observed-signals') return json(res, {session: 'ACTIVE', as_of: NOW(), engine: 'OK', session_live: true, notice: 'SIMULATED', counts: {total: 3, running: 2, closed: 1}, signals: []});
  if (p === '/api/orchestrator/alerts/acks') return json(res, {as_of: NOW(), snooze_minutes: [5, 15], acks: [...store.values()]});
  if (p === '/api/orchestrator/alerts/ack') {
    let body = '';
    req.on('data', c => { body += c; });
    req.on('end', () => { const b = JSON.parse(body); posts.push(b); store.set(b.key, {key: b.key, symbol: b.symbol, kind: b.kind, acked: true, snoozed: false}); json(res, {ok: true}); });
    return;
  }
  if (p === '/api/orchestrator/watch/chart' || p.endsWith('/chart')) return json(res, candles());
  json(res, {detail: 'fixture: not found', items: []}, 404);
});
(async () => {
  const {chromium} = require(PW);
  await new Promise(r => server.listen(0, '127.0.0.1', r));
  const URL0 = `http://127.0.0.1:${server.address().port}/`;
  const browser = await chromium.launch({headless: true});
  const errors = [], external = [];
  try {
    for (const vp of [{width: 1366, height: 768}, {width: 390, height: 844}]) {
      store.clear(); posts.length = 0;
      const tag = `${vp.width}x${vp.height}`;
      const page = await (await browser.newContext({viewport: vp})).newPage();
      page.on('pageerror', e => errors.push(`${tag}: ${e}`));
      page.on('console', m => { if (m.type() === 'error' && !/Failed to load resource/.test(m.text())) errors.push(`${tag}: ${m.text()}`); });
      page.on('request', r => { if (new URL(r.url()).origin !== new URL(URL0).origin) external.push(r.url()); });
      await page.goto(URL0 + '?desk=v1', {waitUntil: 'domcontentloaded'});
      await page.waitForSelector('tr.mon-row');
      await page.waitForSelector('.queue-row');
      await sleep(600);
      // T-335: labels. The header and the stop cell say "Current stop"; the initial stop is shown when it trailed.
      assert.match(await page.locator('th.col-sl').textContent(), /Current stop/);
      const slTip = await page.locator('tr.mon-row td.col-sl').getAttribute('title');
      assert.match(slTip, /Current stop 100\.00/); assert.match(slTip, /Initial stop 80\.00/);
      // lot size from the payload (65 in this fixture; never hardcoded in the UI)
      assert.match(await page.locator('tr.mon-row td.col-qty').textContent(), /(1 lot × 65)/);
      assert.match(await byIdLot(page, 'q-ok'), /Lot 65/);
      // T-331: the early-exit line on the row, in the detail and in the dock
      const verdict = await page.locator('tr.mon-row .verdict-text').textContent();
      assert.match(verdict, /Early-exit warning: review the position \(not a stop; uncalibrated\): momentum faded 3 bars in a row/);
      await page.locator('tr.mon-row .mon-expand').click();
      assert.match(await page.locator('tr.mon-detail .early-exit-line').textContent(), /Early-exit warning: review the position \(not a stop; uncalibrated\): momentum faded/);
      assert.match(await page.locator('tr.mon-detail .mon-facts').first().textContent(), /Initial stop 80\.00/);
      await page.locator('tr.mon-row .mon-name').click();
      await sleep(300);
      const dock = await page.locator('.dock-detail, .mon-dock').evaluateAll(ns => ns.map(n => n.textContent).join(' | '));
      assert.match(dock, /Early-exit warning: review the position \(not a stop; uncalibrated\): momentum faded/, 'dock panel shows the early-exit line');
      assert.match(dock, /Lots*65/, 'dock shows the lot size');
      assert.match(dock, /Current stop/); assert.match(dock, /Initial stop/);
      // T-278 / T-318: quote line, disabled Approve with the reason
      assert.equal(await page.locator('.queue-row').count(), 4);
      const byId = id => page.locator(`.queue-row[data-key="${id}"]`);
      assert.equal(await byId('q-ok').locator('.q-actions button.btn-primary').first().isDisabled(), false);
      for (const id of ['q-thin', 'q-noq', 'q-inv']) {
        const btn = byId(id).locator('.q-actions button.btn-primary').first();
        assert.equal(await btn.isDisabled(), true, id + ' Approve disabled');
        assert.match(await btn.getAttribute('title'), /Cannot approve/);
      }
      assert.match(await byId('q-inv').locator('.q-actions button.btn-primary').first().getAttribute('title'), /Invalid levels: stop not below entry/);
      assert.match(await byId('q-thin').locator('.quote-chip').first().textContent(), /Quote THIN/);
      await byId('q-ok').locator('summary').click({position: {x: 6, y: 6}});
      const quote = await byId('q-ok').locator('.approval-quote').textContent();
      assert.match(quote, /Quote OK/); assert.match(quote, /spread 1\.20%/); assert.match(quote, /volume 480 lots/); assert.match(quote, /OI 5,200 lots/);
      const sizing = byId('q-ok').locator('.approval-sizing');
      // T-882 / T-924: lots that fit come from the Kite live cash only; no "by risk", "by capital" or "1R available" wording
      const sizingTxt = await sizing.textContent();
      assert.ok(sizingTxt.startsWith('Sizing (info): 36 lots (by cash 36 · binding cash) · one lot ₹7,500'), sizingTxt);
      assert.doesNotMatch(sizingTxt, /1R|by risk|by capital/);
      const sizingTip = await sizing.getAttribute('title');
      assert.match(sizingTip, /Information only \(D-006\)/); assert.match(sizingTip, /never tightened and nothing is enforced/);
      await byId('q-thin').locator('summary').click({position: {x: 6, y: 6}});
      assert.match(await byId('q-thin').locator('.approval-blocked').textContent(), /Cannot be approved: Quote too thin: spread 4\.10% above/);
      await byId('q-inv').locator('summary').click({position: {x: 6, y: 6}});
      assert.match(await byId('q-inv').locator('.approval-blocked').textContent(), /Invalid levels/);
      // T-283: title counts the unacknowledged CRITICAL; ack posts the real group id + event type; a reload keeps it acknowledged
      assert.match(await page.title(), /^\(1\) /);
      await page.locator('.alert-row.tier-critical .alert-ack').click();
      await sleep(400);
      const ack = posts.find(b => b.key === 'a-crit');
      assert.ok(ack, 'ack posted with the group id as key: ' + JSON.stringify(posts));
      assert.equal(ack.kind, 'STOP_HIT'); assert.equal(ack.tier, 'critical'); assert.equal(ack.symbol, 'NIFTY 24500 CE');
      assert.equal(posts.filter(b => b.key === 'a-crit').length, 1, 'no double post');
      assert.doesNotMatch(await page.title(), /^\(1\) /);
      await page.evaluate(() => localStorage.removeItem('alert-acks'));
      await page.reload({waitUntil: 'domcontentloaded'});
      await page.waitForSelector('.alert-row');
      await sleep(900);
      assert.doesNotMatch(await page.title(), /^\(\d+\) /, 'server ack survives a reload on a device with no local ack');
      assert.doesNotMatch(await page.locator('.mon-alerts > summary').textContent(), /critical unacknowledged/);
      // T-333: collapsed INFO line from the observed-signals counts; observation only
      const line = page.locator('.observed-line');
      await page.mouse.move(2, 2);   // hover-freeze: the line never appears or leaves under the pointer
      await page.evaluate(() => window.MIA_OBSERVED.poll());
      await sleep(300);
      assert.equal(await line.isVisible(), true);
      assert.match(await line.locator('summary').textContent(), /^3 new observed signals$/);
      assert.equal(await line.evaluate(n => n.open), false);
      assert.equal(await line.locator('button', {hasText: /approve/i}).count(), 0);
      await line.locator('summary').click();
      await page.mouse.move(2, 2);
      await page.evaluate(() => window.MIA_OBSERVED.poll());
      await sleep(300);
      assert.equal(await line.isHidden(), true, 'seen signals leave the line');
      const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
      assert.ok(overflow <= 1, `${tag}: horizontal overflow ${overflow}px`);
      console.log(`[ok] ${tag}`);
      await page.context().close();
    }
    assert.deepEqual(errors, [], 'page errors: ' + errors.join('\n'));
    assert.deepEqual(external, [], 'no external requests');
    console.log('ideas-view-ui: all assertions passed');
  } finally { await browser.close(); server.close(); }
})().catch(e => { console.error(e); process.exit(1); });
