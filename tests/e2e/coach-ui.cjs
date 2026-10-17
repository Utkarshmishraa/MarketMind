// T-340 browser test of the Trade coach against SIMULATED fixtures (no Kite, no engine, no orders): info affordances (hover, tap,
// keyboard, Esc), numbered badges + Learn-mode toggle persistence, the "Before you take it" checklist (PASS / WARN / UNKNOWN from the card's
// own values), the tracking guide, no layout shift, 1366x768 and 390x844. Serves the real dashboard files plus a fixture API on a spare port.
// Run (WSL): node tests/e2e/coach-ui.cjs     env: PLAYWRIGHT_MODULE, SHOTS=dir. Exit 0 when every assertion passes.
const http = require('node:http');
const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const DASH = path.resolve(__dirname, '../../mia/orchestrator/dashboard');
const LIB = path.resolve(__dirname, '../../mia/orchestrator/dashboard/vendor/lightweight-charts.js');
const SHOTS = process.env.SHOTS || path.resolve(__dirname, '../../evidence/private/ui-review/coach');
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
  queue: {items: [qItem('q-ok', 'NIFTY26OCT24500CE', {liquidity: liq('OK'), sizing: {fit: 'FITS', unit: 'lots', lots_that_fit: 2, lots_that_fit_by_risk: 2, lots_that_fit_by_cash: 36, lots_that_fit_by_capital: 3, binding: 'risk', one_r_available: 3000, planned_risk_per_lot: 1342.5, one_lot_notional: 7500, required_reward_risk: 1.4, information_only: true, decides: 'nothing: personal limits are advisory (D-006); this block is information only'}}), qItem('q-thin', 'NIFTY26OCT24600CE', {liquidity: liq('THIN'), blocked_by: ['LIQUIDITY_THIN']}),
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
  const m = /^\/([a-z-]+\.(js|css|json))$/.exec(p);
  if (m && fs.existsSync(path.join(DASH, m[1]))) { res.writeHead(200, {'content-type': {js: 'text/javascript', css: 'text/css', json: 'application/json'}[m[2]]}); return res.end(fs.readFileSync(path.join(DASH, m[1]))); }
  if (p === '/api/orchestrator/picks') return json(res, picks());
  if (p === '/api/orchestrator/ideas/config') return json(res, {config_version: 'x', risk_limits: {min_risk_reward: 1.5, one_r_rupees: 3000, daily_budget_rupees: 9000, limits_enforcement: 'ADVISORY', mode: 'enforce', idea_gate: {mode: 'enforce'}}});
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

// picks fixture (from picks-ui.cjs)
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
(async () => {
  const {chromium} = require(PW);
  fs.mkdirSync(SHOTS, {recursive: true});
  await new Promise(r => server.listen(0, '127.0.0.1', r));
  const URL0 = `http://127.0.0.1:${server.address().port}/`;
  const browser = await chromium.launch({headless: true});
  const errors = [], external = [];
  const box = (page, sel) => page.locator(sel).first().evaluate(n => { const r = n.getBoundingClientRect(); return {w: Math.round(r.width), h: Math.round(r.height), inner: Math.round(n.lastElementChild ? n.lastElementChild.getBoundingClientRect().top - r.top : 0)}; });
  const pseudo = (page, sel, ps) => page.locator(sel).first().evaluate((n, p) => getComputedStyle(n, p).content, ps);
  try {
    for (const vp of [{width: 1366, height: 768}, {width: 390, height: 844, isMobile: true, hasTouch: true}]) {
      const tag = `${vp.width}x${vp.height}`, mobile = Boolean(vp.isMobile);
      const ctx = await browser.newContext({viewport: {width: vp.width, height: vp.height}, isMobile: mobile, hasTouch: mobile});
      const page = await ctx.newPage();
      page.on('pageerror', e => errors.push(`${tag}: ${e}`));
      page.on('crash', () => errors.push(`${tag}: the page crashed (renderer)`));
      page.on('console', m => { if (m.type() === 'error' && !/Failed to load resource/.test(m.text())) errors.push(`${tag}: ${m.text()}`); });
      page.on('request', r => { if (new URL(r.url()).origin !== new URL(URL0).origin) external.push(r.url()); });
      await page.goto(URL0 + '?desk=v1', {waitUntil: 'domcontentloaded'});
      await page.waitForSelector('tr.mon-row'); await page.waitForSelector('.queue-row');
      assert.equal(await page.evaluate(() => window.MIA_COACH.ready()), true, 'content loaded');
      // Learn mode defaults ON for a new user and the toggle is in the header
      assert.equal(await page.evaluate(() => document.body.classList.contains('coach-learn')), true);
      const toggle = page.locator('.topbar-right .coach-toggle');
      assert.match(await toggle.textContent(), /Learn ON/);
      assert.equal(await toggle.getAttribute('aria-pressed'), 'true');
      const hdr = await page.evaluate(() => { const b = document.querySelector('.coach-toggle'); b.style.display = 'none'; const o = document.documentElement.scrollWidth - innerWidth; b.style.display = ''; return [o, document.documentElement.scrollWidth - innerWidth]; });
      console.log(tag, 'page overflow without / with the Learn button (the without part is not the coach):', hdr);
      assert.ok(hdr[1] - hdr[0] <= 100, 'Learn button is compact');
      // T-400: the header (with the Day budget meter) fits the 1366 px desktop; unknown figures are a compact N/A, not UNAVAILABLE x2
      if (!mobile) assert.ok(hdr[1] <= 0, 'top bar fits at 1366 px with the Learn button: overflow ' + hdr[1]);
      // approval card
      const card = page.locator('.queue-row[data-key="q-ok"]');
      await card.locator('summary').click({position: {x: 6, y: 6}});
      await page.waitForSelector('.queue-row[data-key="q-ok"] .coach-strip');
      assert.match(await card.locator('.coach-look').textContent(), /^Look at \(\d\)$/);
      assert.equal(await card.locator('.coach-strip').getAttribute('data-stage'), 'READY_TO_DECIDE');
      const rr = card.locator('[data-coach-id="reward_risk"]');
      assert.equal(await rr.getAttribute('data-coach-n'), '1');
      assert.equal(await rr.getAttribute('tabindex'), '0');
      assert.match(await pseudo(page, '.queue-row[data-key="q-ok"] [data-coach-n="1"]', '::before'), /"1"/, 'badge 1 shown in Learn mode');
      assert.match(await card.locator('.coach-next').textContent(), /Next step: Check Reward:risk, Stop risk, Sizing and Quote/);
      await rr.scrollIntoViewIfNeeded();
      const cardBox0 = await box(page, '.queue-row[data-key="q-ok"] .approval');
      // hover (desktop) / tap (phone)
      // T-883: the desktop tooltip opens on coach.js's 250 ms hover timer and the phone's on the click the browser
      // synthesises after the tap, which can land after tap() returns; a fixed 450 ms sleep (desktop) and no wait at all
      // (phone) lost those races under the gate's load ("tooltip opens" false, T-929 run 1; reproduced 3 in 68 loaded
      // runs), so the test waits for the tooltip itself, never a fixed delay
      const tip = page.locator('#coach-tip');
      if (mobile) {
        // T-969: a press focuses the field before the release, and opening the tooltip on that focus changed the page under
        // the finger: with the field mid-screen the 400+ px tooltip has room neither below nor above, slides over its own
        // field, the release lands on the tooltip, the click goes to <body> and the tooltip closes ("tooltip opens" timed out
        // in gate 65d64f93 when async content left the card at y 412 instead of 377; reproduced 5 in 108 loaded runs).
        // Deterministic: nothing may open while the press is held, the release opens it, and the tap below is made with
        // the field at the screen's middle, the geometry that lost the click.
        const rb = await rr.boundingBox();
        await page.mouse.move(rb.x + rb.width / 2, rb.y + rb.height / 2);
        await page.mouse.down();
        assert.equal(await tip.isVisible(), false, 'a held press opens nothing under the finger');
        await page.mouse.up();
        assert.equal(await tip.isVisible(), true, 'the release (click) opens the tooltip');
        await page.mouse.click(5, 5);
        assert.equal(await tip.isVisible(), false, 'a tap elsewhere closes it');
        await rr.evaluate(n => { const r = n.getBoundingClientRect(); window.scrollBy(0, r.top - (window.innerHeight - r.height) / 2); });
        await rr.tap();
      } else await rr.hover();
      await tip.waitFor({state: 'visible', timeout: 10000}).catch(e => { throw new Error(`tooltip opens: ${e.message.split('\n')[0]}`); });
      assert.equal(await tip.isVisible(), true, 'tooltip opens');
      assert.equal(await tip.getAttribute('role'), 'tooltip');
      assert.equal(await rr.getAttribute('aria-describedby'), 'coach-tip');
      assert.match(await tip.textContent(), /break-even win rate is 1 \/ \(1 \+ reward:risk\)/);
      assert.match(await tip.textContent(), /Education, not advice/);
      const tb = await tip.boundingBox();
      const vw = await page.evaluate(() => visualViewport.width);   // the layout viewport (a phone page may be laid out wider than the device)
            assert.ok(tb.x >= 0 && tb.x + tb.width <= vw + 1 && tb.y >= 0 && tb.y + tb.height <= vp.height + 1, `${tag}: tooltip inside viewport ${JSON.stringify(tb)}`);
      assert.deepEqual(await box(page, '.queue-row[data-key="q-ok"] .approval'), cardBox0, 'tooltip causes no layout shift');
      await page.screenshot({path: path.join(SHOTS, `${tag}-tip.png`)});
      if (mobile) { await page.mouse.click(5, 5); } else { await page.mouse.move(2, 2); await sleep(150); }
      assert.equal(await tip.isVisible(), false, 'tooltip closes');
      assert.equal(await rr.getAttribute('aria-describedby'), null);
      // keyboard: focus shows, Esc closes, Enter pins
      await rr.focus(); await sleep(60);
      assert.equal(await tip.isVisible(), true, 'focus opens the tooltip');
      await page.keyboard.press('Escape');
      assert.equal(await tip.isVisible(), false, 'Esc closes');
      await page.keyboard.press('Enter');
      assert.equal(await tip.isVisible(), true, 'Enter pins the tooltip');
      assert.equal(await card.evaluate(n => n.open), true, 'a coach click never toggles the host card');
      await page.keyboard.press('Escape');
      assert.equal(await tip.isVisible(), false);
      // checklist: PASS / WARN / UNKNOWN from the card's own values; information only
      await card.locator('.coach-btn', {hasText: 'Before you take it'}).click();
      const pop = page.locator('#coach-pop');
      assert.equal(await pop.isVisible(), true);
      assert.equal(await pop.getAttribute('role'), 'dialog');
      const rows = await pop.locator('.coach-check').evaluateAll(ns => ns.map(n => [n.className.replace('coach-check ', ''), n.querySelector('.coach-check-label').textContent]));
      assert.equal(rows.length, 7);   // T-874: the opening quiet-window item is removed (no opening no-trade window)
      const st = Object.fromEntries(rows.map(([c, l]) => [l, c]));
      assert.equal(st['Reward : risk clears the minimum'], 'is-pass');
      assert.equal(st["One lot's all-in loss at the stop is known"], 'is-pass');   // T-924: a fact, no personal 1R
      assert.equal(st['Quote is OK'], 'is-pass');
      assert.equal(st['At least one lot fits'], 'is-pass');
      assert.equal(st['Backtest result is not negative after costs (n at least the minimum)'], 'is-unknown', 'no backtest block on the card means unknown, not pass');
      assert.equal(st['Not in the F&O ban list'], 'is-unknown');
      assert.match(await pop.textContent(), /never blocks or approves anything/);
      assert.equal(await pop.locator('button').count(), 0, 'the checklist has no action button');
      assert.deepEqual(await box(page, '.queue-row[data-key="q-ok"] .approval'), cardBox0, 'popover causes no layout shift');
      await page.screenshot({path: path.join(SHOTS, `${tag}-checklist.png`)});
      await page.keyboard.press('Escape');
      assert.equal(await pop.isVisible(), false);
      // WARN on a missing quote
      const noq = page.locator('.queue-row[data-key="q-noq"]');
      await noq.locator('summary').click({position: {x: 6, y: 6}});
      await noq.locator('.coach-btn', {hasText: 'Before you take it'}).click();
      assert.match(await pop.locator('.coach-check', {hasText: 'Quote is OK'}).getAttribute('class'), /is-warn/);
      await page.keyboard.press('Escape');
      // Learn toggle: badges + next-step go, info affordances stay; persisted across reload
      const h0 = await box(page, '.queue-row[data-key="q-ok"] .approval');
      await toggle.click();
      assert.match(await toggle.textContent(), /Learn OFF/);
      assert.equal(await pseudo(page, '.queue-row[data-key="q-ok"] [data-coach-n="1"]', '::before'), 'none');
      assert.equal(await card.locator('.coach-next').isVisible(), false);
      assert.match(await pseudo(page, '.queue-row[data-key="q-ok"] [data-coach-id="reward_risk"]', '::after'), /"i"/, 'info affordance stays');
      const h1 = await box(page, '.queue-row[data-key="q-ok"] .approval');
      assert.ok(Math.abs(h1.h - h0.h) <= (mobile ? 64 : 56), `${tag}: Learn toggle (only the next-step line may change) changed the card height ${h0.h} -> ${h1.h}`);
      assert.equal(await page.evaluate(() => localStorage.getItem('mia.coach.learn')), '0');
      await page.reload({waitUntil: 'domcontentloaded'});
      // T-883: the gate's attempt 1 of 129c6c56 timed out here once (not reproduced in 68 loaded runs): name the page state
      await page.waitForSelector('tr.mon-row').catch(async e => { throw new Error(`${tag} after the reload: ${e.message.split('\n')[0]} · errors ${JSON.stringify(errors)} · ${await page.evaluate(() => JSON.stringify({rows: document.querySelectorAll('tr.mon-row').length, ready: document.readyState, hidden: document.hidden, host: document.getElementById('triggered-ideas')?.hidden, note: document.querySelector('#triggered-ideas [data-tone]')?.textContent?.slice(0, 160), v2: Boolean(document.getElementById('desk-v2')), url: location.search, globals: Object.keys(window).filter(k => k.startsWith('MIA_'))}))}`); });
      assert.equal(await page.evaluate(() => window.MIA_COACH.ready().then(() => document.body.classList.contains('coach-learn'))), false, 'preference remembered');
      await page.locator('.topbar-right .coach-toggle').click();   // back ON for the remaining checks
      // position: stage follows the early-exit warning; tracking guide
      await page.locator('tr.mon-row .mon-expand').click();
      const det = page.locator('tr.mon-detail');
      await det.locator('.coach-strip').waitFor();
      assert.equal(await det.locator('.coach-strip').getAttribute('data-stage'), 'EXITING');
      assert.equal(await det.locator('[data-coach-id="early_exit"]').count(), 1);
      await det.locator('.coach-btn', {hasText: 'Tracking guide'}).click();
      assert.match(await pop.textContent(), /do not average down, do not widen the stop/i);
      await page.screenshot({path: path.join(SHOTS, `${tag}-position.png`)});
      await page.keyboard.press('Escape');
      // picks: detail strip, stage from the row status
      await page.evaluate(() => { document.querySelector('#picks-panel').open = true; return window.MIA_PICKS.poll(); });
      await page.waitForSelector('.pk-item .pk-row.pk-data');
      const first = page.locator('.pk-item').nth(0);
      await first.locator('.pk-row').click();
      await first.locator('.coach-strip').waitFor();
      assert.equal(await first.locator('.coach-strip').getAttribute('data-stage'), 'WATCHING');
      assert.equal(await first.locator('[data-coach-id="trigger_level"]').count(), 1);
      const third = page.locator('.pk-item').nth(2);   // TRIGGERED in the fixture
      await third.locator('.pk-row').click();
      await third.locator('.coach-strip').waitFor();
      assert.equal(await third.locator('.coach-strip').getAttribute('data-stage'), 'READY_TO_DECIDE');
      await first.scrollIntoViewIfNeeded();
      await page.screenshot({path: path.join(SHOTS, `${tag}-picks.png`)});
      const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
      const wide = overflow > 1 ? await page.evaluate(() => [...document.querySelectorAll('body *')].filter(n => n.getBoundingClientRect().right > innerWidth + 1 && !n.closest('.coach-tip,.coach-pop')).slice(0, 6).map(n => n.tagName + '.' + n.className + ' ' + Math.round(n.getBoundingClientRect().right))) : [];
      assert.ok(overflow <= Math.max(1, hdr[0] + 100), `${tag}: horizontal overflow ${overflow}px ${JSON.stringify(wide)}`);   // hdr[0]: header overflow that exists without the coach
      assert.equal(posts.length, 0, 'the coach never posts anything');
      console.log(`[ok] ${tag}`);
      await ctx.close();
    }
    assert.deepEqual(errors, [], 'page errors: ' + errors.join('\n'));
    assert.deepEqual(external, [], 'no external requests');
    console.log('coach-ui: all assertions passed');
  } finally { await browser.close(); server.close(); }
})().catch(e => { console.error(e); process.exit(1); });
