// T-602: the desk polls /monitor?view=desk, which leaves each entry card's evidence (sizing, card facts, backtest, ...)
// for GET /inbox/{event_id}. The case file must say "loading" while that read is in flight and UNAVAILABLE with the reason
// when it fails, never present the evidence as missing; with the evidence merged it shows the server figures. The three
// desk scripts that read /monitor must poll ONE url (the shared poller keys by url: a second url doubles the requests and
// desk-live-prices' refreshNow(MONITOR_URL) would refresh nothing). SIMULATED fixtures only.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {test} = require('node:test');
const DASH = path.join(__dirname, '../orchestrator/dashboard');
const M = require(path.join(DASH, 'desk-model.js'));

const NOW = Date.parse('2026-10-13T06:00:00Z');   // Tue 13 Oct 2026 11:30 IST (SIMULATED clock)
const iso = minAgo => new Date(NOW - minAgo * 60000).toISOString();
const schedule = {segments: {FO: {continuous: ['09:15', '15:40']}, INDEX: {continuous: ['09:15', '15:15']}}, verified: true, new_alerts_allowed: true};
const contract = {tradingsymbol: 'NIFTY26OCT25100CE', option_type: 'CE', lot_size: 65, underlying: 'NIFTY', strike: 25100, instrument_token: 9100, expiry: '2026-10-27'};
const card = (over = {}) => ({event_id: 'e1', status: 'PENDING_APPROVAL', category: 'OPTION_IDEA', segment: 'FNO', title: 'SIM e1', event_at: iso(5),
  payload: {symbol: 'NIFTY', event_type: 'NEW_IDEA', price: 100, idea_id: 'i-e1', contract, detail: {stop: 80, targets: [130]}},
  risk_gate: {verdict: 'PASS', checks: []}, liquidity: {verdict: 'OK', bid: 101, ask: 101.5, as_of: iso(0.1), lot_size: 65}, ...over});
const SIZING = {fit: 'FITS', lots_that_fit: 1, lots_that_fit_by_risk: 4, text: 'Lots that fit: 1 (by risk 4).', loss_per_lot_at_stop: 1300, unavailable: {}, notes: []};
const BACKTEST = {primary: 'MODELLED', layers: {MODELLED: {symbol: {development: {n: 42, expectancy_rupees: -120}}}}};
// T-900: a loaded GET /family-evidence answer (T-870): without it the Measured line rightly says "loading…"
const FAMILY_EVIDENCE = {families: {STAGED_BREAKOUT: {label: 'Staged breakout', basis: 'SIM previous-day high breakout', source: 'SIM fixture',
  status: 'UNCALIBRATED', edge: {verdict: 'NOT_MEASURED', verdict_reason: 'no study in the SIM fixture'}}}};
const src = (item, extra = {}) => ({session: {mode: 'LIVE', calendar_verified: true, schedule}, limits: {}, budget: {one_r: 6000}, ...extra,
  monitor: {version: 'v1', view: 'desk', config: {}, alerts_policy: {enabled: false}, active: [], waiting: [], queue: {items: [item], blocked: [], held: [], watch: []}, alerts: []}});
const steps = (item, extra) => {
  const s = src(item, extra);
  const d = M.buildDesk(s, {now: NOW});
  const row = d.byKey.get('q:e1');
  assert.ok(row, 'the card is on the desk');
  return M.caseSteps(row, s, {now: NOW});
};
const text = st => JSON.stringify(st);
const step = (all, id) => all.find(s => s.id === id);

test('loading: evidence and risk say "loading", never "not in this payload" or "no server sizing"', () => {
  const all = steps(card({_detail: 'loading'}));
  const ev = text(step(all, 'evidence')), risk = step(all, 'risk');
  assert.match(ev, /loading this card's evidence/);
  assert.doesNotMatch(ev, /"Backtest","v":"UNAVAILABLE: not in this payload/);   // the pre-T-602 text for a stripped row
  assert.equal(risk.chip.text, 'LOADING');
  assert.match(text(risk), /Loading this card's sizing/);
  assert.doesNotMatch(text(all), /no server sizing/);
});

test('failed read: UNAVAILABLE with the reason, on the backtest line and in the risk notes', () => {
  const all = steps(card({_detail: 'error', _detail_reason: 'HTTP 503'}));
  assert.match(text(step(all, 'evidence')), /UNAVAILABLE: the evidence read failed \(HTTP 503\)/);
  assert.match(text(step(all, 'risk')), /evidence read failed \(HTTP 503\)/);
});

test('evidence merged: the server sizing and the backtest show; no loading or failure text', () => {
  const merged = card({_detail: 'ok', sizing: SIZING, backtest: BACKTEST});
  merged.payload = {...merged.payload, family: 'STAGED_BREAKOUT'};
  const all = steps(merged, {familyEvidence: FAMILY_EVIDENCE});
  const ev = text(step(all, 'evidence')), risk = text(step(all, 'risk'));
  assert.match(ev, /n 42/);
  // T-900: the separate family-evidence source is loaded too, so its line states the result, not "loading"
  assert.match(ev, /"k":"Rule basis","v":"SIM previous-day high breakout"/);
  assert.match(ev, /"k":"Measured","v":"not measured"/);
  assert.match(risk, /Lots that fit: 1/);
  assert.doesNotMatch(ev + risk, /loading|evidence read failed/i);
});

test('T-495: events and India VIX show in Evidence as context; unknown says UNAVAILABLE with the reason', () => {
  const ok = text(step(steps(card({_detail: 'ok', sizing: SIZING,
    event_check: {state: 'EVENT_IN_WINDOW', flag: 'EVENT_IN_WINDOW', detail: 'RBI policy 4 Dec in the window'},
    vix: {state: 'OK', close: 15.4, session: '2026-10-14', change_pct: 10, percentile_1y: 81.7, n: 252}})), 'evidence'));
  assert.match(ok, /"Events","v":"RBI policy 4 Dec in the window · information only","tone":"act"/);
  assert.match(ok, /"India VIX","v":"15\.40 \(close 2026-10-14\) · \+10\.00 % 1-day · 1-year percentile 82 \(n 252\) · context only"/);
  const un = text(step(steps(card({_detail: 'ok', vix: {state: 'UNAVAILABLE', reason: 'no India VIX history stored yet'}})), 'evidence'));
  assert.match(un, /"India VIX","v":"UNAVAILABLE: no India VIX history stored yet","tone":"act"/);
});

test('T-826: with the quote feed UNAVAILABLE a no-quote option idea says NO QUOTE · KITE SESSION (not BLOCKED), still not approvable', () => {
  const noQuote = card({liquidity: {verdict: 'NO_QUOTE', reasons: ['Insight has no quote']}, risk_gate: {verdict: 'BLOCK', checks: [{name: 'bid_ask_spread', status: 'UNAVAILABLE'}]}});
  const s = src(noQuote);
  s.monitor.quote_feed = {state: 'UNAVAILABLE', detail: 'Kite session expired: log in to Kite again after 07:35 IST'};
  const row = M.buildDesk(s, {now: NOW}).byKey.get('q:e1');
  assert.equal(row.chip.text, 'NO QUOTE · KITE SESSION');
  assert.equal(row.approval.mode, 'none');
  assert.match(row.approval.reason, /Kite session expired: log in to Kite again after 07:35 IST/);
  delete s.monitor.quote_feed;   // without the feed state the old behaviour stands (no guess about the cause)
  assert.notEqual(M.buildDesk(s, {now: NOW}).byKey.get('q:e1').chip.text, 'NO QUOTE · KITE SESSION');
});

test('a full row (no view=desk, e.g. replay) is unchanged: no loading state without _detail', () => {
  const all = steps(card({sizing: SIZING}));
  assert.doesNotMatch(text(all), /loading this card|evidence read failed/i);
  assert.match(text(step(all, 'risk')), /Lots that fit: 1/);
});

test('desk-v2, alerts-fx and desk-live-prices poll ONE /monitor url with view=desk', () => {
  const read = f => fs.readFileSync(path.join(DASH, f), 'utf8');
  // T-1574: desk-v2.js reads the Desk's sources from desk-model.js SOURCES (shared with the React Desk)
  assert.match(read('desk-v2.js'), /Object\.entries\(M\.SOURCES\)/);
  assert.equal(M.SOURCES.monitor.url, '/api/orchestrator/monitor?mode=live&view=desk');
  const urls = ['desk-model.js', 'alerts-fx.js', 'desk-live-prices.js'].map(f => {
    const found = [...read(f).matchAll(/\/monitor\?mode=live[^'`"\s)]*/g)].map(m => m[0]);
    assert.ok(found.length, `${f} reads /monitor`);
    return [f, [...new Set(found)]];
  });
  for (const [f, list] of urls) assert.deepEqual(list, ['/monitor?mode=live&view=desk'], `${f}: ${JSON.stringify(list)}`);
});

test('T-501: an unlinked fill with no stop names the approved idea stop, labelled not yours', () => {
  assert.equal(M.ideaStopText({idea_stop: {stop: 84.5}}), 'NO STOP · idea stop 84.50 (not yours)');
  assert.equal(M.ideaStopText({}), 'NO STOP');
});
