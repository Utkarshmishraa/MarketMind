// T-389.16 browser test of desk v2 (desk-v2.js + desk-model.js + desk-format.js) against SIMULATED fixtures (no Kite, no
// orders, no live data). Serves the real dashboard files plus a fixture API on a spare port; headless Chromium at 1366x768,
// 1920x1080 and 390x844. Checks: the switch (old layout stays the default), five lanes, fixed 52 px rows, layout shift 0
// across 20 polls, hover freeze, no Approve on watch / pick / observed / TEST / BLOCKED / HELD rows, keys (j/k/a/f/t/Esc,
// none while typing), the chart overlay (no instance and no candle request until opened, then ONE instance), the
// critical banner + Show, the phone read-only layout, and the section-12 budgets that are measurable here.
// Run (WSL): node tests/e2e/desk-v2-ui.cjs     env: PLAYWRIGHT_MODULE, SHOTS (screenshot folder). Exit 0 = all passed.
const http = require('node:http');
const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const DASH = path.resolve(__dirname, '../../mia/orchestrator/dashboard');
const LIB = path.resolve(__dirname, '../../mia/Project insight/lightweight-charts.js');
const PW = process.env.PLAYWRIGHT_MODULE || '/opt/marketmind/mia/athena/app/client/node_modules/@playwright/test';
const SHOTS = process.env.SHOTS || path.join(require('node:os').tmpdir(), 'desk-v2-shots');
const BUDGET = {renderMs: 4, domNodes: 3000};   // section 12: poll diff + patch <= 4 ms for 100 rows; DOM <= 3,000 nodes
const sleep = ms => new Promise(r => setTimeout(r, ms));
const T0 = Date.now();   // fixture times are fixed for the run, so immutable keys stay immutable
const iso = minAgo => new Date(T0 - minAgo * 60000).toISOString();
const posts = [], requests = [];
let tick = 0, acks = new Map(), extra = false;
const contract = (sym, type, extra = {}) => ({tradingsymbol: sym, option_type: type, lot_size: 65, underlying: 'NIFTY', strike: 25200, instrument_token: 9100, expiry: '2026-10-27', ...extra});
const qItem = (id, minAgo, over = {}) => ({event_id: id, status: 'PENDING_APPROVAL', category: 'OPTION_IDEA', segment: 'FNO', title: `SIMULATED ${id}`, event_at: iso(minAgo), message: `SIMULATED idea ${id}`,
  payload: {symbol: 'NIFTY', event_type: 'NEW_IDEA', price: 100, idea_id: `i-${id}`, contract: contract(`NIFTY26OCT${id}CE`, 'CE', {display_name: `NIFTY OCT ${id} CE`}), detail: {stop: 80, targets: [130, 150], reasons: ['SIMULATED reason']}},
  risk_gate: {verdict: 'PASS', checks: [{name: 'premium_chase', label: 'Premium chase', status: 'PASS', limit: 10, unit: 'percent'}]},
  liquidity: {verdict: 'OK', bid: 101, ask: 101.5, as_of: iso(0.05), lot_size: 65, spread_pct: 0.5, volume_lots: 480, oi_lots: 5200, limits: {max_spread_pct: 2.5, min_volume_lots: 50, min_oi_lots: 500}}, ...over});
const pos = (i, minAgo, over = {}) => ({key: `p${i}`, position_id: `p${i}`, name: `SIMULATED NIFTY 13th w OCT ${25000 + i * 50} CE`, tradingsymbol: `NIFTY26O13${25000 + i * 50}CE`, exchange: 'NFO', kind: 'OPTION', side: 'BUY',
  underlying: 'NIFTY', quantity: 65, lots: 1, lot_size: 65, avg_price: 100, ltp: 110, pnl: 650, stop: 90, current_stop: 90, targets: [130], opened_at: iso(minAgo), instrument_token: 4000 + i,
  quote_age_seconds: 3, quote_stale: false, verdict: {action: 'HOLD', headline: 'Hold (SIMULATED)'}, pnl_basis: 'FILLS_FIFO_V1', source: 'PERSONAL', alerts: [], ...over});
function monitor() {
  const active = Array.from({length: 12}, (_, i) => pos(i, 200 - i * 10));
  if (extra) active.push(pos(20, 0));
  active.forEach(r => { r.ltp = 110 + (tick % 5); r.pnl = (r.ltp - r.avg_price) * 65; r.quote_age_seconds = 2 + (tick % 4); });   // every poll changes figures
  return {version: `v${tick}`, as_of: iso(0), config: {poll_seconds: 15, quote_stale_seconds: 120, closed_linger_seconds: 0},
    active, waiting: [{key: 'w1', link_id: 'L1', idea_id: 'i-w1', tradingsymbol: 'NIFTY26OCT25300CE', approved_at: iso(20), lapse_at: iso(-30), idea: {name: 'SIMULATED NIFTY OCT 25300 CE', entry: 90, stop: 70, targets: [110]}}],
    queue: {items: [qItem('25100', 5), qItem('25150', 15, {liquidity: {verdict: 'OK', bid: 111, ask: 112, as_of: iso(0.05), lot_size: 65}})],
      blocked: [qItem('25200', 10, {blocked_by: ['LIQUIDITY_THIN'], liquidity: {verdict: 'THIN', bid: 99, ask: 104, reasons: ['spread 5% above the 2.5% limit'], lot_size: 65}})],
      held: [qItem('25250', 12, {payload: {...qItem('25250', 12).payload, backtest_hold: {code: 'NEG_EXPECTANCY', reason: 'SIMULATED negative expectancy'}}})],
      watch: [{event_id: 'W1', category: 'INDEX_PLAN', status: 'PENDING_APPROVAL', event_at: iso(200), payload: {symbol: 'NIFTY', event_type: 'WATCHLIST', bullish_above: 25300, bearish_below: 25000}}],
      counts: {pending_by_segment: {FNO: 2, STOCK: 0}}},
    alerts: [{event_id: 'al-crit', event_at: iso(1), event_type: 'STOP_HIT', tier: 'critical', category: 'PERSONAL_TRADE', position_id: 'p3', tradingsymbol: 'NIFTY26O1325150CE', price: 89.5},
      {event_id: 'al-act', event_at: iso(2), event_type: 'TARGET_1_HIT', tier: 'action', category: 'PERSONAL_TRADE', position_id: 'p5', tradingsymbol: 'NIFTY26O1325250CE'}],
    alerts_policy: {enabled: true, group_window_seconds: 300, queue_visible_max: 7, sound_min_gap_seconds: 60, quiet_from: iso(600), quiet_until: iso(590)},
    alert_stats: {level: 'green', current_window: 2, window_minutes: 10, by_tier: {critical: 1, action: 1, info: 0}},
    closed_today: {count: 1, basis: 'gross, FIFO from fills', day: {realised: -1200, unrealised: 7800, basis: 'FILLS_FIFO_V1', entries_today: 13},
      items: [{key: 'x1', name: 'SIMULATED NIFTY 13th w OCT 24900 PE', tradingsymbol: 'NIFTY26O1324900PE', closed_at: iso(7), avg_price: 120, exit_price: 101.5, pnl: -1200}]}};
}
const history = () => ({items: Array.from({length: 80}, (_, i) => ({event_id: `h${i}`, status: i % 2 ? 'REJECTED' : 'LAPSED', category: 'OPTION_IDEA', segment: 'FNO', title: `SIMULATED decided ${i}`,
  event_at: iso(1 + i * 0.01), decided_at: iso(0.5 + i * 0.005), payload: {event_type: 'NEW_IDEA', idea_id: `ih${i}`, contract: contract(`NIFTY26OCTH${i}CE`, 'CE')}}))});
const schedule = {segments: {FO: {continuous: ['09:15', '15:40']}, INDEX: {continuous: ['09:15', '15:15']}}, verified: true, new_alerts_allowed: true};
const candles = () => {
  const out = []; let t = Math.floor(Date.now() / 1000 / 300) * 300 - 80 * 300, p = 100;
  for (let i = 0; i < 80; i += 1) { const o = p, c = p + Math.sin(i / 5); out.push({time: t, open: o, high: Math.max(o, c) + 0.5, low: Math.min(o, c) - 0.5, close: c}); p = c; t += 300; }
  return {candles: out, vwap: [], markers: []};
};
const json = (res, body, status = 200) => { res.writeHead(status, {'content-type': 'application/json'}); res.end(JSON.stringify(body)); };
const server = http.createServer((req, res) => {
  const u = new URL(req.url, 'http://x'), p = u.pathname;
  requests.push(p + u.search);
  if (p === '/') { res.writeHead(200, {'content-type': 'text/html'}); return res.end(fs.readFileSync(path.join(DASH, 'index.html'))); }
  if (p === '/chart-library.js') { res.writeHead(200, {'content-type': 'text/javascript'}); return res.end(fs.readFileSync(LIB)); }
  const m = /^\/([a-z0-9-]+\.(js|css|json))$/.exec(p);
  if (m && fs.existsSync(path.join(DASH, m[1]))) { res.writeHead(200, {'content-type': m[2] === 'js' ? 'text/javascript' : m[2] === 'css' ? 'text/css' : 'application/json'}); return res.end(fs.readFileSync(path.join(DASH, m[1]))); }
  if (p === '/__fixture/extra') { extra = u.searchParams.get('on') === '1'; return json(res, {extra}); }
  if (p === '/api/orchestrator/monitor') { tick += 1; return json(res, monitor()); }
  if (p === '/api/orchestrator/picks') return json(res, {picks: [1, 2, 3, 4, 5].map(s => ({slot: s, symbol: `SIMSTK${s}`, side: 'BUY', status: 'WATCHING', trigger: {kind: '20D_HIGH', level: 100 + s}, levels: {entry: 101 + s, stop: 95, targets: [110]}, distance_pct: 0.4 * s}))});
  if (p === '/api/orchestrator/observed-signals') return json(res, {family_status: 'UNPROVEN', counts: {total: 2}, signals: [{signal_id: 'o1', symbol: 'NIFTY', side: 'CE', state: 'RUNNING', triggered_at: iso(40), entry: 25150, stop: 25100, targets: [25200]}]});
  if (p === '/api/orchestrator/premarket-plan') return json(res, {session: 'SIMULATED', as_of: iso(300), backdrop: {indices: {NIFTY: {spot: 25184.3}}, regime: {canonical: 'TREND_UP', confidence: 'MODERATE'}, india_vix: {value: 12.84}}, calendar: {fno_ban: []}, checklist: [], risk: {words: '1R = Rs 6,000 (SIMULATED)'}});
  if (p === '/api/orchestrator/session/mode') return json(res, {mode: 'LIVE', label: 'In session', session: 'ACTIVE', calendar_verified: true, closes_in_seconds: 3 * 3600, schedule});
  if (p === '/api/orchestrator/risk-budget') return json(res, {one_r: 6000, risk_pct: 2, equity: 300000, effective_per_trade: 6000, max_capital_per_trade_rupees: 12000, max_capital_per_trade_pct: 4, confirmed: true});
  if (p === '/api/orchestrator/ideas') return json(res, {items: []});
  if (p === '/api/orchestrator/ideas/config') return json(res, {risk_limits: {mode: 'SHADOW', idea_gate: {mode: 'enforce', min_override_chars: 10, non_overridable_checks: ['fo_ban']}}, backtest_gate: {mode: 'shadow', allow_override: false}});
  if (p === '/api/orchestrator/inbox') return json(res, u.searchParams.get('view') === 'queue' ? {forwarding_enabled: false, items: u.searchParams.get('mode') === 'replay' ? [qItem('T1', 3, {test: true, received_at: iso(3)})] : []} : history());
  if (p === '/api/orchestrator/test-mode') return json(res, {enabled: true, active: true, label: 'TEST / HISTORICAL REPLAY (SIMULATED)', replay: {default_sessions: ['2026-10-05']}});
  if (p === '/api/orchestrator/alerts/acks') return json(res, {as_of: iso(0), snooze_minutes: [5, 15], acks: [...acks.values()]});
  if (p === '/api/orchestrator/alerts/ack' || p === '/api/orchestrator/alerts/snooze' || /\/inbox\/.+\/(approve|reject)$/.test(p)) {
    let body = ''; req.on('data', c => { body += c; });
    req.on('end', () => { const b = JSON.parse(body || '{}'); posts.push({path: p, ...b}); if (p.endsWith('/ack')) acks.set(b.key, {key: b.key, kind: b.kind, acked: true, snoozed: false}); json(res, {ok: true, status: 'APPROVED'}); });
    return;
  }
  // the old layout's auto-watch and personal charts: in v2 they must not start any candle request
  if (p === '/api/orchestrator/watch/catalogue') return json(res, {indices: [{symbol: 'NIFTY 50', instrument_token: 256265}], stocks: [], option_underlyings: ['NIFTY'], membership: {quality: 'SIMULATED'}});
  if (p === '/api/orchestrator/personal/positions') return json(res, {items: [{id: 'p0', instrument_token: 4000, tradingsymbol: 'NIFTY26O1325000CE', side: 'BUY', quantity: 65, avg_price: 100}]});
  if (p === '/api/orchestrator/watch/chart' || p.endsWith('/chart')) return json(res, candles());
  json(res, {detail: 'fixture: not found', items: []}, 404);
});

(async () => {
  const {chromium} = require(PW);
  fs.mkdirSync(SHOTS, {recursive: true});
  await new Promise(r => server.listen(0, '127.0.0.1', r));
  const BASE = `http://127.0.0.1:${server.address().port}/`;
  const browser = await chromium.launch({headless: true});
  const errors = [], external = [], measures = {};
  try {
    // 1) the switch: the current layout stays the default and keeps working
    {
      const page = await (await browser.newContext({viewport: {width: 1366, height: 768}, timezoneId: 'Asia/Kolkata'})).newPage();
      page.on('pageerror', e => errors.push(`default: ${e}`));
      await page.goto(BASE, {waitUntil: 'domcontentloaded'});
      await page.waitForSelector('tr.mon-row');
      assert.equal(await page.locator('#desk-v2').count(), 0, 'v2 is off by default');
      assert.equal(await page.locator('#triggered-ideas').isVisible(), true);
      await page.waitForSelector('#dv-try');
      await page.screenshot({path: path.join(SHOTS, 'default-old-layout-1366.png')});
      await Promise.all([page.waitForURL(/desk=v2/), page.locator('#dv-try').click()]);   // remembered choice
      await page.waitForSelector('#desk-v2 .dv-row', {timeout: 60000});
      await page.goto(BASE, {waitUntil: 'domcontentloaded'});
      await page.waitForSelector('#desk-v2 .dv-row');                           // still v2 without the query
      await page.goto(BASE + '?desk=v1', {waitUntil: 'domcontentloaded'});
      await page.waitForSelector('tr.mon-row');
      assert.equal(await page.locator('#desk-v2').count(), 0, '?desk=v1 returns to the current layout');
      await page.context().close();
      console.log('[ok] switch');
    }
    for (const vp of [{width: 1366, height: 768}, {width: 1920, height: 1080}, {width: 390, height: 844}]) {
      const tag = `${vp.width}x${vp.height}`, phone = vp.width <= 700;
      acks = new Map(); posts.length = 0;
      const ctx = await browser.newContext({viewport: vp, timezoneId: 'Asia/Kolkata'});
      const page = await ctx.newPage();
      page.on('pageerror', e => errors.push(`${tag}: ${e}`));
      page.on('console', m => { if (m.type() === 'error' && !/Failed to load resource/.test(m.text())) errors.push(`${tag}: ${m.text()}`); });
      page.on('request', r => { if (new URL(r.url()).origin !== new URL(BASE).origin) external.push(r.url()); });
      await page.addInitScript(() => {
        window.__cls = 0;
        try { new PerformanceObserver(l => { for (const e of l.getEntries()) if (!e.hadRecentInput) window.__cls += e.value; }).observe({type: 'layout-shift', buffered: true}); } catch { /* no API */ }
      });
      requests.length = 0;
      await page.goto(BASE + '?desk=v2', {waitUntil: 'domcontentloaded'});
      await page.waitForSelector('#desk-v2 .dv-row');
      await sleep(1200);
      // lanes, one row per subject, fixed row height
      const lanes = await page.locator('.dv-lane').evaluateAll(ns => ns.map(n => n.dataset.lane));
      assert.deepEqual(lanes, ['mine', 'waiting', 'approve', 'watching', 'done']);
      const keys = await page.locator('.dv-row').evaluateAll(ns => ns.map(n => n.dataset.key));
      assert.equal(new Set(keys).size, keys.length, 'one row per subject');
      assert.equal(await page.locator('#app').isVisible(), false, 'the old layout is hidden in v2');
      // no chart instance and no candle request before the chart is opened (user 7 Oct)
      assert.deepEqual(requests.filter(r => /^\/api\/.*chart/.test(r) && !/catalogue/.test(r)), [], 'no candle request before the chart is opened');
      assert.equal(await page.evaluate(() => window.MIA_DESK_V2.stats.chartInstances), 0);
      assert.equal(await page.locator('.dv-chartarea').count(), 0);
      const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
      assert.ok(overflow <= 1, `${tag}: horizontal overflow ${overflow}px`);
      if (!phone) {
        const heights = await page.locator('.dv-lane[data-lane="mine"] .dv-row').evaluateAll(ns => ns.map(n => Math.round(n.getBoundingClientRect().height)));
        assert.ok(heights.every(h => h === 52), `${tag}: fixed 52 px rows ${heights}`);
        // critical banner, selected on load; Show needs a click
        assert.match(await page.locator('.dv-banner.is-crit').first().textContent(), /CRITICAL.*stop hit/i);
        assert.equal(await page.evaluate(() => window.MIA_DESK_V2.state.selected), 'pos:p3', 'first unacknowledged CRITICAL row is selected on load');
        await page.locator('.dv-row[data-key="pos:p0"]').click();
        assert.equal(await page.evaluate(() => window.MIA_DESK_V2.state.selected), 'pos:p0');
        await page.locator('.dv-banner.is-crit button', {hasText: 'Show'}).click();
        assert.equal(await page.evaluate(() => window.MIA_DESK_V2.state.selected), 'pos:p3');
        // seven steps, N/A held in place on a personal trade
        const steps = await page.locator('.dv-step').evaluateAll(ns => ns.map(n => `${n.dataset.step}:${n.dataset.state}`));
        assert.deepEqual(steps.map(s => s.split(':')[0]), ['alert', 'idea', 'evidence', 'risk', 'decision', 'trade', 'outcome']);
        assert.ok(steps.includes('idea:na') && steps.includes('evidence:na'), steps.join());
        assert.match(await page.locator('.dv-casehead .dv-sym').textContent(), /^NIFTY26O1325150CE$/, 'Kite symbol printed beside Copy');
        assert.equal(await page.locator('.dv-step[data-step="alert"] button', {hasText: /snooze/i}).count(), 0, 'CRITICAL is never snoozable');
        // teaching pattern 1: "why?" opens one sentence from the rule behind the state, with its source; nothing opens by itself
        assert.equal(await page.locator('.dv-whytext').isHidden(), true);
        await page.locator('.dv-whybtn').click();
        assert.match(await page.locator('.dv-whytext').textContent(), /reached the rule stop, so it is CRITICAL.*Source: alerts\.yaml tiers\.critical/);
        await page.screenshot({path: path.join(SHOTS, `v2-${tag}-critical.png`)});
        // layout shift 0 across 20 polls (every poll changes LTP / P&L / ages) and rows never move
        const before = await page.locator('.dv-row').evaluateAll(ns => ns.map(n => n.dataset.key).join());
        await page.mouse.move(vp.width - 5, vp.height - 5);
        await page.evaluate(() => { window.__cls = 0; });
        for (let i = 0; i < 20; i += 1) { await page.evaluate(() => window.MIA_DESK_POLL.refreshNow('/api/orchestrator/monitor?mode=live')); await sleep(60); }
        await sleep(300);
        const cls = await page.evaluate(() => window.__cls);
        assert.equal(await page.locator('.dv-row').evaluateAll(ns => ns.map(n => n.dataset.key).join()), before, 'rows keep their order across polls');
        assert.ok(cls < 0.001, `${tag}: CLS ${cls} across 20 polls`);
        measures[`${tag} CLS(20 polls)`] = cls;
        // an unchanged poll writes nothing in the list except age labels (the second line of a row carries the quote age)
        const writes = await page.evaluate(async () => {
          let n = 0; const seen = []; const mo = new MutationObserver(l => { const real = l.filter(m => !(m.target.closest ? m.target.closest(".dv-rsub") : m.target.parentNode?.closest(".dv-rsub"))); n += real.length; real.slice(0, 3).forEach(m => seen.push(m.type + ":" + (m.target.className || m.target.parentNode?.className) + ":" + (m.attributeName || "") + ":" + String(m.target.textContent).slice(0, 30))); }); mo.observe(document.querySelector(".dv-list"), {subtree: true, childList: true, characterData: true, attributes: true});
          window.MIA_DESK_V2.render(false); await new Promise(r => setTimeout(r, 50)); mo.disconnect(); return {n, seen: seen.slice(0, 8)};
        });
        assert.equal(writes.n, 0, `${tag}: an unchanged render wrote ${writes.n} DOM mutations in the list: ${JSON.stringify(writes.seen)}`);
        // budgets: render time, DOM size
        const st = await page.evaluate(() => { const s = window.MIA_DESK_V2.stats; const rows = window.MIA_DESK_V2.model().rows.length; const t = []; for (let i = 0; i < 15; i += 1) { const a = performance.now(); window.MIA_DESK_V2.render(false); t.push(performance.now() - a); } t.sort((x, y) => x - y); return {median: t[7], rows, nodes: document.getElementsByTagName('*').length, max: s.maxRenderMs}; });
        measures[`${tag} render median ms (${st.rows} rows)`] = Number(st.median.toFixed(2));
        measures[`${tag} DOM nodes`] = st.nodes;
        assert.ok(st.rows >= 100, `fixture has ${st.rows} rows`);
        assert.ok(st.median <= BUDGET.renderMs, `${tag}: render median ${st.median.toFixed(2)} ms > ${BUDGET.renderMs}`);
        assert.ok(st.nodes <= BUDGET.domNodes, `${tag}: ${st.nodes} DOM nodes`);
        // hover freeze: a new row never lands under the pointer; the pill shows it
        await page.locator('.dv-row[data-key="pos:p5"]').hover();
        await page.evaluate(async () => { await fetch('/__fixture/extra?on=1'); await window.MIA_DESK_POLL.refreshNow('/api/orchestrator/monitor?mode=live'); });
        await sleep(300);
        assert.equal(await page.locator('.dv-row[data-key="pos:p20"]').count(), 0, 'no new row lands under the pointer');
        assert.match(await page.locator('.dv-newpill').textContent(), /1 new/);
        await page.mouse.move(vp.width - 5, vp.height - 5);
        await sleep(300);
        assert.equal(await page.locator('.dv-row[data-key="pos:p20"]').count(), 1, 'the new row appears when the pointer leaves');
        assert.equal(await page.locator('.dv-newpill').isHidden(), true);
        await page.evaluate(() => fetch('/__fixture/extra?on=0'));
        // keyboard: j / k move the selection, typing in a field never triggers keys
        await page.locator('.dv-row[data-key="pos:p11"]').click();
        await page.locator('.dv-list').focus();
        await page.keyboard.press('j');
        assert.equal(await page.evaluate(() => window.MIA_DESK_V2.state.selected), 'pos:p10');
        await page.keyboard.press('k');
        assert.equal(await page.evaluate(() => window.MIA_DESK_V2.state.selected), 'pos:p11');
        await page.keyboard.press('t');
        assert.equal(await page.evaluate(() => window.MIA_DESK_V2.state.filter), 'critical', 't cycles the tier filter');
        assert.equal(await page.locator('.dv-overlay').isHidden(), true, 'the filter key never opens the chart');
        await page.keyboard.press('Escape');
        assert.equal(await page.evaluate(() => window.MIA_DESK_V2.state.filter), 'all');
        // ideas: Approve only on a DECIDE row, never on BLOCKED / HELD / watch / pick / observed
        await page.locator('.dv-row[data-key="q:25100"]').click();
        const approveCount = () => page.locator('.dv-step[data-step="decision"] button', {hasText: /^Approve/}).count();
        assert.equal(await approveCount(), 1);
        assert.match(await page.locator('.dv-row[data-key="q:25150"] .dv-rsub').textContent(), /now 112\.00 \(\+12\.0%\)/);
        assert.match(await page.locator('.dv-row[data-key="q:25150"] .dv-tags').textContent(), /CHASE/);
        assert.match(await page.locator('.dv-step[data-step="idea"]').textContent(), /SL 80\.00 \(−20\.00 = −₹1,300\/lot, −0\.22 R\)/);
        assert.match(await page.locator('.dv-step[data-step="risk"]').textContent(), /by capital 1 → fits 1/);
        assert.match(await page.locator('.dv-step[data-step="evidence"]').textContent(), /bid 101\.00 \/ ask 101\.50/);
        assert.match(await page.locator('.dv-casehead').textContent(), /exp 27th Oct/, 'monthly name carries the expiry date');
        await page.screenshot({path: path.join(SHOTS, `v2-${tag}-idea.png`)});
        for (const key of ['q:25200', 'q:25250', 'watch:W1', 'pick:1', 'obs:o1', 'plan:today']) {
          await page.locator(`.dv-row[data-key="${key}"]`).click();
          assert.equal(await approveCount(), 0, `${key}: no Approve`);
          assert.equal(await page.locator('.dv-case button', {hasText: /anyway/i}).count(), 0, `${key}: no Approve anyway`);
        }
        // typing in an input never fires a desk key
        await page.locator('.dv-row[data-key="q:25100"]').click();
        await page.evaluate(() => { const i = document.createElement('input'); i.id = 'probe'; document.querySelector('.dv-case').appendChild(i); });
        await page.locator('#probe').focus();
        await page.keyboard.type('jkf');
        assert.equal(await page.evaluate(() => window.MIA_DESK_V2.state.selected), 'q:25100');
        assert.equal(await page.locator('.dv-overlay').isHidden(), true);
        // chart overlay: f opens it (one instance), selection follows with setData, Esc closes
        await page.locator('.dv-row[data-key="pos:p0"]').click();
        await page.locator('.dv-list').focus();
        await page.keyboard.press('f');
        await page.waitForFunction(() => window.MIA_DESK_V2.stats.chartInstances === 1);
        const box = await page.locator('.dv-chartbox').boundingBox();
        measures[`${tag} chart overlay`] = `${Math.round(box.width)}x${Math.round(box.height)}`;
        if (vp.width >= 1366) assert.ok(box.width >= 1000 && box.width <= 1100 + 2, `${tag}: overlay width ${box.width}`);
        await sleep(400);
        await page.screenshot({path: path.join(SHOTS, `v2-${tag}-chart.png`)});
        await page.evaluate(() => window.MIA_DESK_V2.select('pos:p1'));
        await sleep(400);
        assert.equal(await page.evaluate(() => window.MIA_DESK_V2.stats.chartInstances), 1, 'one chart instance');
        await page.keyboard.press('Escape');
        assert.equal(await page.locator('.dv-overlay').isHidden(), true);
        // a: acknowledge the selected row's CRITICAL (fixture ack store only; never live data)
        await page.evaluate(() => window.MIA_DESK_V2.select('pos:p3'));
        await page.locator('.dv-list').focus();
        await page.keyboard.press('a');
        await sleep(500);
        assert.ok(posts.some(b => b.path.endsWith('/alerts/ack') && b.key === 'al-crit' && b.tier === 'critical'), JSON.stringify(posts));
        assert.equal(await page.locator('.dv-banner.is-crit').count(), 0, 'acknowledged CRITICAL leaves the banner');
        // TEST data: hatched banner, rows never approvable
        await page.locator('.dv-seg button', {hasText: 'TEST data'}).click();
        await page.waitForSelector('.dv-row.is-test');
        await page.locator('.dv-row.is-test').first().click();
        assert.equal(await approveCount(), 0, 'TEST rows are never approvable');
        assert.match(await page.locator('.dv-banner.is-test').textContent(), /TEST DATA/);
        await page.screenshot({path: path.join(SHOTS, `v2-${tag}-test.png`)});
        await page.locator('.dv-seg button', {hasText: 'Live'}).click();
        // virtualisation: Done today with 80 rows renders a window only
        await page.locator('.dv-lane[data-lane="done"] .dv-more').click();
        await sleep(200);
        const done = await page.evaluate(() => ({rendered: document.querySelectorAll('.dv-lane[data-lane="done"] .dv-row').length, virtual: document.querySelector('.dv-lane[data-lane="done"] .dv-lanerows').classList.contains('is-virtual')}));
        assert.ok(done.virtual && done.rendered < 81, `virtualised Done lane renders ${done.rendered}`);
        measures[`${tag} Done rows rendered of 81`] = done.rendered;
        // one /monitor request per poll period with two consumers (alerts-fx + desk v2), none while hidden
        const n0 = requests.filter(r => r.startsWith('/api/orchestrator/monitor')).length;
        await page.evaluate(() => { Object.defineProperty(document, 'hidden', {configurable: true, get: () => true}); document.dispatchEvent(new Event('visibilitychange')); });
        const pollStats = await page.evaluate(() => window.MIA_DESK_POLL.stats()['/api/orchestrator/monitor?mode=live']);
        measures[`${tag} monitor subscribers`] = pollStats?.subscribers;
        await sleep(16500);
        const n1 = requests.filter(r => r.startsWith('/api/orchestrator/monitor')).length;
        measures[`${tag} /monitor requests while hidden 16.5 s`] = n1 - n0;
        await page.evaluate(() => { Object.defineProperty(document, 'hidden', {configurable: true, get: () => false}); document.dispatchEvent(new Event('visibilitychange')); });
        await sleep(16500);
        const n2 = requests.filter(r => r.startsWith('/api/orchestrator/monitor')).length;
        measures[`${tag} /monitor requests visible 16.5 s`] = n2 - n1;
        assert.ok(n2 - n1 <= 3, `${tag}: ${n2 - n1} /monitor requests in one 15 s period with ${pollStats?.subscribers} subscribers (expect 1 + the return refresh)`);
      } else {
        // phone: read-only cards, no write control rendered, Copy still offered, full-screen case file
        assert.equal(await page.locator('.dv-tabs').isVisible(), true);
        assert.equal(await page.locator('#desk-v2 button', {hasText: /^(Approve|Reject|Acknowledge|Snooze)/}).count(), 0, 'no write control on the phone');
        await page.screenshot({path: path.join(SHOTS, `v2-${tag}-list.png`), fullPage: true});
        await page.locator('.dv-row[data-key="pos:p3"]').click();
        assert.equal(await page.locator('.dv-case').isVisible(), true);
        assert.equal(await page.locator('.dv-step[data-state="na"]').first().isVisible(), false, 'N/A steps hidden on the phone');
        assert.equal(await page.locator('.dv-case button', {hasText: 'Copy'}).count(), 1, 'Copy works on the phone');
        assert.equal(await page.locator('#desk-v2 button', {hasText: /^(Approve|Reject|Acknowledge|Snooze)/}).count(), 0);
        const ov = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
        assert.ok(ov <= 1, `phone case file overflow ${ov}`);
        await page.screenshot({path: path.join(SHOTS, `v2-${tag}-case.png`), fullPage: true});
        await page.locator('.dv-case button', {hasText: 'Back'}).click();
        await page.locator('.dv-tabs button', {hasText: 'Ideas'}).click();
        await page.locator('.dv-row[data-key="q:25100"]').click();
        assert.match(await page.locator('.dv-step[data-step="decision"]').textContent(), /Read-only here/);
        assert.equal(posts.length, 0, 'the phone never posts');
      }
      console.log(`[ok] ${tag}`);
      await ctx.close();
    }
    assert.deepEqual(errors, [], 'page errors: ' + errors.join('\n'));
    assert.deepEqual(external, [], 'no external requests');
    console.log('measures:', JSON.stringify(measures));
    console.log(`desk-v2-ui: all assertions passed; screenshots in ${SHOTS}`);
  } finally { await browser.close(); server.close(); }
})().catch(e => { console.error(e); process.exit(1); });
