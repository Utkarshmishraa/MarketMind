// T-1601 (part A): the pure pieces both Desks now share for the NIFTY drawer's plan (desk-watch.js sessionPlanView), the
// case file's Market context card (context-panel.js rowSpec, urlFor, chipTexts, hintView, metaText, staleText) and the
// Review sections (desk-review.js summaryView ... mapView: one view, drawn by the old Desk's renderBlocks and the React
// Desk's ReviewBlocks). SIMULATED inputs only; fixed clock.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {test} = require('node:test');
const dash = path.join(__dirname, '../orchestrator/dashboard');
const W = require(path.join(dash, 'desk-watch.js'));
const C = require(path.join(dash, 'context-panel.js'));
const R = require(path.join(dash, 'desk-review.js'));
const M = require(path.join(dash, 'desk-model.js'));

const T0 = Date.parse('2026-10-16T11:30:00+05:30');
const plan = status => ({bias: {value: 'TREND_UP', as_of: '2026-10-16T13:50:00+05:30', stale: status === 'LAPSED'},
  today: {status, set_at_ist: '09:30', window_closes_ist: '15:40', levels: {bullish_above: 25210.5, bearish_below: 25080, upside: [25260, 25300], downside: [25030]},
    contracts: {CE: {label: 'SIMULATED NIFTY 25200 CE', lot_size: 65}}, contract_reasons: {PE: 'no PE contract (SIMULATED)'}},
  history: [{session: '2026-10-01', set_at_ist: '09:30', status: 'LAPSED', window_closes_ist: '15:40', levels: {bullish_above: 25120, bearish_below: 24990}}]});

test('sessionPlanView: set time, window, levels, contracts and history; a stale bias says its age in minute steps', () => {
  const v = W.sessionPlanView(plan('PENDING'), T0);
  const row = k => v.rows.find(r => r[0] === k);
  assert.equal(row('Set')[1], '09:30 IST');
  assert.equal(row('Status')[1], 'window open until 15:40');
  assert.equal(row('Bullish above')[1], '25,210.5 → 25,260 → 25,300');
  assert.equal(row('CE to watch')[1], 'SIMULATED NIFTY 25200 CE (lot 65)');
  assert.deepEqual(row('PE to watch'), ['PE to watch', 'no PE contract (SIMULATED)', 'mute']);
  assert.deepEqual(v.history, ['2026-10-01 · set 09:30 · above 25,120 · below 24,990 · closed 15:40']);
  const late = W.sessionPlanView(plan('LAPSED'), Date.parse('2026-10-16T15:50:00+05:30'));
  assert.equal(late.rows.find(r => r[0] === 'Status')[1], 'window closed 15:40');
  assert.equal(late.rows[0][1], 'TREND_UP · as of 13:50 · STALE · 2 h');
  const none = W.sessionPlanView({reason: 'no NIFTY plan recorded today yet (SIMULATED)'}, T0);
  assert.equal(none.status, 'UNAVAILABLE');
  assert.equal(none.rows.at(-1)[1], 'UNAVAILABLE (no NIFTY plan recorded today yet (SIMULATED))');
  assert.equal(W.errorView('HTTP 503').bias.text, 'NIFTY bias unavailable (HTTP 503)');
});

test('desk-v2.js draws the plan and the context card from the shared builders (no copy left behind)', () => {
  const v2 = fs.readFileSync(path.join(dash, 'desk-v2.js'), 'utf8');
  assert.doesNotMatch(v2, /function sessionPlanRows/);
  assert.match(v2, /MIA_DESK_WATCH[\s\S]*sessionPlanView/);
  assert.match(v2, /CTX\.rowSpec\(row, M\)/);
  assert.doesNotMatch(v2, /const CONTEXT_WAIT_MS/);
  const cp = fs.readFileSync(path.join(dash, 'context-panel.js'), 'utf8');
  assert.match(cp, /const h = hintView\(data\.position_hint\)/);
});

test('Market context: what a row asks for, the chips with their basis, the hint, the source line and STALE with why', () => {
  const spec = C.rowSpec({kind: 'position', src: {underlying: 'NIFTY'}}, M);
  assert.equal(spec.symbol, 'NIFTY');
  assert.equal(C.rowSpec({kind: 'watch', src: {}}, M).symbol, 'NIFTY');
  assert.equal(C.rowSpec({kind: 'pick', src: {}, symbol: 'SIMSTK1'}, M).symbol, 'SIMSTK1');
  assert.equal(C.rowSpec({kind: 'position', src: {}}, M), null);
  assert.equal(C.urlFor({symbol: 'NIFTY', side: 'CE', strike: 25150, action: 'BUY'}), '/api/orchestrator/market-context?symbol=NIFTY&side=CE&action=BUY&strike=25150');
  assert.equal(C.urlFor({symbol: 'NIFTY', strike: NaN, action: 'BUY'}), '/api/orchestrator/market-context?symbol=NIFTY');
  const d = {available: true, symbol: 'NIFTY', spot: 25184.3, spot_change_pct: 0.42, pcr: {value: 0.92, band: 'NEUTRAL', bias: 'NEUTRAL', bullish_above: 1.2, bearish_below: 0.8},
    source: 'Insight (SIMULATED)', as_of: new Date(Date.now() - 60000).toISOString(), age_seconds: 60, expiry: '2026-10-13', stale: true, stale_reason: 'not live (SIMULATED)',
    position_hint: {status: 'ALIGNED', action: 'BUY', side: 'CE', strike: 25150, direction: 'BULLISH', reasons: ['SIMULATED reason'], note: 'n'}};
  const chips = C.chipTexts(d);
  assert.equal(chips.spot[0], 'NIFTY 25,184.3 +0.42%');
  assert.equal(chips.spot[1], 'up');
  assert.equal(chips.pcr[0], 'PCR 0.92 neutral');
  assert.deepEqual(C.CHIP_ORDER.filter(k => chips[k]), ['spot', 'pcr']);
  assert.equal(C.hintView(d.position_hint).text, 'long CE 25,150 (bullish) — SIMULATED reason');
  assert.equal(C.hintView({}), null);
  assert.match(C.metaText(d), /^Insight \(SIMULATED\) · \d\d:\d\d today · 1 min ago · exp 2026-10-13 · information only, UNCALIBRATED$/);
  assert.equal(C.staleText(d), 'STALE · not live (SIMULATED)');
  assert.equal(C.usable({available: false}), false);
});

test('T-1559 / T-1326: one wait rule for both Desks: an answer, available or not, ends the wait; no answer gives up after the wait', () => {
  const F = require(path.join(dash, 'desk-format.js'));
  assert.deepEqual(C.waitState({available: true, symbol: 'NIFTY'}, 0), {state: 'ok', reason: null, leftMs: 0});
  assert.deepEqual(C.waitState({symbol: 'KALYANKJIL', available: false, reason: 'NO_OPTION_DATA'}, 29), {state: 'none', reason: 'NO_OPTION_DATA', leftMs: 0});
  assert.deepEqual(C.waitState(undefined, 2000), {state: 'loading', reason: null, leftMs: C.CONTEXT_WAIT_MS - 2000});
  assert.deepEqual(C.waitState(undefined, C.CONTEXT_WAIT_MS), {state: 'none', reason: 'NO_ANSWER', leftMs: 0});
  assert.equal(F.contextText('none', 'KALYANKJIL', 'NO_OPTION_DATA'), 'Market context unavailable: Insight returned no context for KALYANKJIL: it has no option data for this symbol. Nothing is inferred.');
  assert.match(F.contextText('none', 'NIFTY', 'HTTP_503'), /: the request failed \(HTTP 503\)\. Nothing is inferred\.$/);
  // the old Desk's card has no give-up timer of its own any more (it restarted on every case-file redraw)
  const v2 = fs.readFileSync(path.join(dash, 'desk-v2.js'), 'utf8');
  assert.doesNotMatch(v2, /setTimeout\([^)]*CONTEXT_WAIT_MS/);
  assert.match(v2, /CTX\.stateOf\(spec\)/);
  assert.match(fs.readFileSync(path.join(__dirname, '../web/components/desk/MarketContextCard.jsx'), 'utf8'), /CTX\.waitState\(/);
});

test('Review views: results by day, why no alert, flaws, alert history, watching, scanner, signal engine and the map as blocks', () => {
  const out = R.outcomesView({session: 'SIMULATED', as_of: '2026-10-16T11:30:00+05:30', note: 'SIMULATED',
    summary: {counts: {triggered: 2, t1_before_stop: 1, entered: 1}, win_rate: 1, excluded_from_live: {SIMULATED: 2}},
    items: [{tradingsymbol: 'NIFTY26OCT25100CE', symbol: 'NIFTY', strike: 25100, option_type: 'CE', family: 'ORB', entry: 100, stop: 80, targets: [130], outcome: 'T1_BEFORE_STOP', entry_at: '2026-10-16T10:00:00+05:30', provenance: 'SIMULATED'},
      {tradingsymbol: 'SIMSTK1', symbol: 'SIMSTK1', outcome: 'NOT_ENTERED', triggered_at: '2026-10-16T10:05:00+05:30'}]}, '2026-10-16');
  assert.match(out.status, /^Session SIMULATED · updated 11:30 IST/);
  assert.equal(out.blocks[0].t, 'banner');
  const list = out.blocks.find(b => b.t === 'rlist');
  assert.equal(list.items[0].summary[1].text, 'NIFTY26OCT25100CE');
  assert.match(list.items[0].summary.find(c => c.href).href, /^\/market-insight\?view=pvo&index=NIFTY/);
  assert.equal(list.items[1].t, 'fold');
  assert.equal(list.items[1].summary, '1 idea never reached an entry (no result)');
  const quiet = R.quietView({families: [{family: 'PULLBACK', ideas: 4, alerted: 1, held: 3, gate: {verdict: 'HOLD'}, verdict: 'held'}], as_of: '2026-10-16T11:30:00+05:30'}, '2026-10-16');
  assert.deepEqual(quiet.blocks[0].rowData, [{family: 'PULLBACK'}]);
  assert.deepEqual(quiet.blocks[0].rows[0].slice(1), ['4', '1', '3', 'HOLD', 'held']);
  assert.equal(R.quietView({state: 'UNAVAILABLE', reason: 'x'}).status, null);
  const flaws = R.flawsView({status: 'OK', label: 'PAPER', sessions: ['2026-10-21'], chains: 5, tags: [{tag: 'WICK_ACTIVATION', kind: 'TUNABLE', meaning: 'm', chains: {TAGGED: 1, CLEAR: 1, UNAVAILABLE: 0}, unavailable_reasons: [{n: 2, reason: 'r'}], tagged: null, untagged: null}], candidates: {}});
  assert.equal(flaws.status, 'PAPER · 2026-10-21 · 5 alerts (repeats counted once)');
  const cards = flaws.blocks[0];
  assert.equal(cards.testid, 'flaw-cards');
  assert.deepEqual(cards.items.map(c => c.testid), ['flaw-WICK_ACTIVATION', 'flaw-candidates']);
  assert.deepEqual(cards.items[0].tag, ['tunable', 'info']);
  assert.equal(cards.items[0].blocks.at(-1).items[0], '2 × r');
  assert.equal(R.flawsView({status: 'EMPTY', reason: 'none yet'}).blocks[0].text, 'Not available yet: none yet');
  const al = R.alertsView({count: 1, by_tier: {critical: 1}, items: [{event_at: '2026-10-16T11:29:00+05:30', tier: 'critical', event_type: 'STOP_HIT', tradingsymbol: 'X', shown: true, capped: true, summary: 's'}]}, 10);
  assert.equal(al.capText, 'Alerts/day cap: 10 (change it in the ? menu; your own-trade alerts are never capped)');
  assert.deepEqual(al.blocks[0].rows[0], ['11:29', 'critical', 'stop hit', 'X', 'shown · capped', 's']);
  assert.equal(R.alertsCsvHref('/api/orchestrator', '2026-10-16'), '/api/orchestrator/alerts/history.csv?date=2026-10-16');
  const w = R.watchingView([{key: 'pick:1', kind: 'pick', name: 'SIMSTK1', sub: 'sub', metric: null, chip: {text: 'WATCHING'}, flags: []}]);
  assert.deepEqual(w.blocks[0].rows[0], ['Pick', {select: 'pick:1', text: 'SIMSTK1'}, 'sub', '—', 'WATCHING']);
  assert.equal(R.watchingView([]).blocks[0].t, 'empty');
  const sc = R.scannerView({as_of: '2026-10-16T11:30:00+05:30', ticking: 2, universe: 2, counts: {rising: 1}, rising: [{symbol: 'S1', ltp: 101, pdh: 100.5, change_pct: 1.2, tag: 'BREAKOUT_PDH'}], falling: []}, 'breakdowns');
  assert.equal(sc.blocks[0].items[0].blocks[0].text, 'Rising · 0');
  assert.equal(R.scannerView({rising: [{symbol: 'S1', ltp: 101, pdh: 100.5, tag: 'BREAKOUT_PDH'}]}, 'all').blocks[0].items[0].blocks[1].rows[0][4], '▲ PDH +0.5%');
  const eng = R.engineView(R.ENGINE_DOWN);
  assert.equal(eng[0].rows[0].v, 'DISABLED · ORCHESTRATOR_UNREACHABLE');
  assert.equal(eng.at(-1).text, 'No signals yet today. No alert is better than a false alarm.');
  const map = R.mapView();
  assert.equal(map.blocks[0].rows.length, R.MAP.length);
  assert.ok(map.blocks[0].rows.some(r => r[1] && r[1].open === 'alerts'));
  assert.equal(R.summaryView({available: false, text: 'available from 15:45 IST'}, '2026-10-16').status, 'available from 15:45 IST');
});

test('lead decision 24 Oct: the done section is "Finished" (it holds expired, target and stop ideas); KPI drawers say the section\'s own empty line', () => {
  assert.equal(M.LANES.find(l => l.id === 'done').title, 'Finished');
  assert.equal(M.FOOTER_SHORT.done, 'Finished');
  assert.equal(M.laneEmpty('decide'), 'Nothing is ready to take now.');
  assert.equal(M.laneEmpty('nope'), '');
  const web = path.join(__dirname, '../web/components/desk/DeskApp.jsx');
  for (const f of [path.join(dash, 'desk-v2.js'), web]) {
    const s = fs.readFileSync(f, 'utf8');
    assert.doesNotMatch(s, /Nothing to decide now|No idea is waiting for its entry\.|'Expired'/, f);
    assert.match(s, /laneEmpty\('decide'\)/, f);
  }
});

test('the old Desk draws every ported section from these views (no inline copy)', () => {
  const src = fs.readFileSync(path.join(dash, 'desk-review.js'), 'utf8');
  for (const v of ['summaryView', 'outcomesView', 'quietView', 'flawsView', 'alertsView', 'watchingView', 'paperView', 'scannerView', 'indicatorsView', 'engineView', 'mapView']) {
    assert.match(src, new RegExp(`renderBlocks\\(\\s*(?:\\w+\\(|v\\.|${v})|${v}\\(`), v);
  }
  assert.equal((src.match(/const FLAW_TITLES = /g) || []).length, 1);
  assert.equal((src.match(/const OUTCOME = /g) || []).length, 1);
});
