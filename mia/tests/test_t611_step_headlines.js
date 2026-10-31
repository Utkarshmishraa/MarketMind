// T-611.1 (user 9 Oct ~19:30: "space utilisation is high and information visible is low"; expert review
// docs/reviews/2026-10/postsession-2026-10-09/T-612-desk-ia.md section 3.2): every case-file step carries a pure `headline`
// of at most 4 facts {k, v, tone} picked from what the step already shows, plus `chipOnly` / `chipText` for a step shown as
// a chip (N/A, or nothing to show yet). No new number is computed; labels (UNPROVEN, premium vs price, gross / with charges)
// are kept; a missing value reads UNKNOWN / UNAVAILABLE, never 0. SIMULATED fixtures only (no market or account evidence).
const assert = require('node:assert/strict');
const path = require('node:path');
const {test} = require('node:test');
const M = require(path.join(__dirname, '../web/lib/desk-logic/desk-model.js'));

const NOW = Date.parse('2026-10-13T06:00:00Z');   // Tue 13 Oct 2026 11:30 IST (SIMULATED clock)
const iso = minAgo => new Date(NOW - minAgo * 60000).toISOString();
const schedule = {segments: {FO: {continuous: ['09:15', '15:40']}, INDEX: {continuous: ['09:15', '15:15']}}, verified: true, new_alerts_allowed: true};
const budget = {one_r: 6000, risk_pct: 2, equity: 300000, live_cash: 285000, max_capital_per_trade_rupees: 12000, confirmed: true};
const riskDay = {daily_budget: 18000, daily_limit_r: 3, one_r: 6000, realised_net: -1260.5, open_risk: 1724.28, used: 2984.78, remaining: 15015.22, used_pct: 16.6, unavailable: {}, legs: []};
// T-882: the server sizing has no lots by risk or capital and no R figures; the Kite cash binds
const sizing = {fit: 'FITS', lots_that_fit: 43, lots_that_fit_by_cash: 43, binding: ['cash'], loss_per_lot_at_stop: 1300, costs_per_lot: 62.7,
  slippage_per_lot: 70.2, loss_per_lot_all_in: 1432.9, worst_case_per_lot: 6512.4, unavailable: {}, notes: []};
const contract = sym => ({tradingsymbol: sym, option_type: 'CE', lot_size: 65, underlying: 'NIFTY', strike: 25100, instrument_token: 9100, expiry: '2026-10-27'});
const idea = (id, over = {}) => ({event_id: id, status: 'PENDING_APPROVAL', category: 'OPTION_IDEA', segment: 'FNO', title: id, event_at: iso(5), message: 'SIMULATED',
  payload: {symbol: 'NIFTY', event_type: 'NEW_IDEA', price: 100, idea_id: `i-${id}`, contract: contract(`NIFTY26OCT${id}CE`), detail: {stop: 80, targets: [130, 150], reasons: ['SIMULATED']}},
  risk_gate: {verdict: 'PASS', checks: [{name: 'premium_chase', status: 'PASS', limit: 10, unit: 'percent'}]}, desk_action: 'TAKE',
  backtest: {primary: 'MODELLED', layers: {MODELLED: {symbol: {development: {n: 101, expectancy_rupees: -128}}}}},
  liquidity: {verdict: 'OK', bid: 101, ask: 101.5, as_of: iso(0.05), lot_size: 65, spread_pct: 0.5, volume_lots: 480, oi_lots: 5200, limits: {max_spread_pct: 2.5}},
  sizing, risk_day: riskDay, ...over});
const pos = (key, over = {}) => ({key, position_id: key, name: `SIM ${key}`, tradingsymbol: `NIFTY26O13${key}CE`, exchange: 'NFO', kind: 'OPTION', side: 'BUY', quantity: 65, lots: 1, lot_size: 65,
  avg_price: 100, ltp: 110, pnl: 650, stop: 90, current_stop: 90, targets: [130, 150], r_multiple_now: 1, opened_at: iso(30), quote_age_seconds: 3, quote_stale: false, verdict: {action: 'HOLD'}, alerts: [], source: 'PERSONAL', ...over, ...withLevels(over)});
const DEFAULT_TARGETS = [130, 150];
// T-1529: the Tracker always sends level_sources (personal_trades.py: mia = the row's current stop and its targets)
const withLevels = over => ('level_sources' in over ? {} : {level_sources: {mia: {source: 'MIA_RULE',
  stop: 'current_stop' in over ? over.current_stop : 'stop' in over ? over.stop : 90, targets: over.targets || DEFAULT_TARGETS}}});
const linked = pos('25500', {source: 'MIA_IDEA', link: {link_id: 'L9', idea_id: 'i-L', entered_at: iso(28)}, idea: {idea_id: 'i-L', name: 'SIM 25500 CE', entry: 100, stop: 80, targets: [130, 150], contract: contract('NIFTY26O1325500CE')}});
const src = () => ({session: {mode: 'LIVE', calendar_verified: true, schedule}, budget, riskDay, limits: {idea_gate: {mode: 'enforce', min_override_chars: 10}},
  monitor: {version: 'v1', config: {}, alerts_policy: {enabled: false}, active: [pos('25100'), linked],
    waiting: [{key: 'w1', link_id: 'L1', idea_id: 'i-w1', tradingsymbol: 'NIFTY26OCT25300CE', approved_at: iso(20), lapse_at: iso(-30), idea: {name: 'SIM 25300 CE', entry: 90, stop: 70, targets: [110], contract: contract('NIFTY26OCT25300CE')}}],
    queue: {items: [idea('25000')], blocked: [idea('25200', {blocked_by: ['LIQUIDITY_THIN'], liquidity: {verdict: 'THIN', reasons: ['spread wide'], lot_size: 65}, desk_action: 'WATCH', watch_reason: 'Hard to exit: spread wide'})], held: [], watch: [
      {event_id: 'W1', category: 'INDEX_PLAN', status: 'PENDING_APPROVAL', event_at: iso(200), payload: {symbol: 'NIFTY', event_type: 'WATCHLIST', bullish_above: 25300, bearish_below: 25000}}]},
    alerts: [{event_id: 'al1', event_at: iso(1), event_type: 'STOP_HIT', tier: 'critical', category: 'PERSONAL_TRADE', position_id: '25100', tradingsymbol: 'NIFTY26O1325100CE', price: 89.5}],
    closed_today: {items: [{key: 'x1', name: 'SIM CLOSED', tradingsymbol: 'X', closed_at: iso(60), avg_price: 100, exit_price: 90, pnl: -650}]}},
  history: [{event_id: 'h1', status: 'LAPSED', category: 'OPTION_IDEA', segment: 'FNO', title: 'SIM decided', event_at: iso(40), decided_at: iso(10), decision_note: 'lapsed: approval window passed',
    payload: {event_type: 'NEW_IDEA', idea_id: 'i-h1', contract: contract('NIFTY26OCTH1CE')}}],
  picks: {picks: [{slot: 1, symbol: 'SBIN', side: 'BUY', status: 'WATCHING', trigger: {kind: '20D_HIGH', level: 880}, levels: {entry: 881, stop: 870, targets: [900]}}]},
  observed: {family_status: 'UNPROVEN', signals: [{signal_id: 'o1', symbol: 'NIFTY', side: 'CE', state: 'RUNNING', triggered_at: iso(40), entry: 25150, stop: 25100, targets: [25250]}]},
  plan: {session: '2026-10-13', as_of: iso(180), backdrop: {indices: {NIFTY: {spot: 25184}}, regime: {canonical: 'TREND_UP'}}, checklist: []},
  ideas: [{idea_id: 'i-ap', status: 'APPROACHING', kind: 'OPTION', symbol: 'NIFTY', entry: 95, contract: contract('NIFTY26OCT25400CE'), events: [{type: 'APPROACHING', at: iso(15)}]}]});
const desk = M.buildDesk(src(), {now: NOW});
const steps = key => {
  const row = desk.byKey.get(key) || desk.rows.find(r => r.key === key);
  assert.ok(row, `fixture row ${key}`);
  return M.caseSteps(row, src(), {now: NOW});
};
const by = (st, id) => st.find(s => s.id === id);
const fact = (s, k) => (s.headline.find(h => h.k === k) || {}).v;
const ALL_KEYS = () => [...desk.rows, ...desk.reviewRows].map(r => r.key);   // T-1348: plan / picks / observed open from Review › Watching

test('every step of every row kind: at most 4 headline facts, each a {k, v} pair; never a 0 for a missing value', () => {
  const kinds = new Set();
  for (const key of ALL_KEYS()) {
    const row = desk.byKey.get(key);
    kinds.add(row.kind);
    for (const st of M.caseSteps(row, src(), {now: NOW})) {
      assert.ok(Array.isArray(st.headline) && st.headline.length <= 4, `${key} step ${st.id}: ${st.headline.length} facts`);
      for (const h of st.headline) {
        assert.equal(typeof h.k, 'string'); assert.equal(typeof h.v, 'string');
        assert.notEqual(h.v.trim(), '', `${key} ${st.id} ${h.k}: blank`);
        assert.notEqual(h.v, '—', `${key} ${st.id} ${h.k}: a dash where UNKNOWN is meant`);
      }
      assert.equal(typeof st.chipText, 'string');
      if (st.na) { assert.equal(st.chipOnly, true); assert.equal(st.headline.length, 0); assert.match(st.chipText, new RegExp(`^${st.title} · `)); }
    }
  }
  // T-2486: Today's plan left the Desk, so the fixture's plan read builds no row
  for (const k of ['position', 'waiting', 'idea', 'watch', 'pick', 'observed', 'approaching']) assert.ok(kinds.has(k), `fixture covers ${k}`);
  assert.ok(!kinds.has('plan'), 'no plan row on the Desk (T-2486)');
});

test('idea to approve: Checks PASS, Backtest n= with UNPROVEN, 1 lot loses ... R all-in; premium unit kept; My trade and Outcome are chips', () => {
  const st = steps('q:25000');
  assert.match(fact(by(st, 'evidence'), 'Checks'), /^PASS 1\/1$/);
  // T-1119: the card names the backtest's scope (symbol or idea family)
  assert.match(fact(by(st, 'evidence'), 'Backtest'), /^symbol · n 101 · −₹128(\.00)?\/lot · UNPROVEN$/);
  assert.equal(by(st, 'evidence').headline.find(h => h.k === 'Backtest').tone, 'crit', 'a losing backtest is toned crit');
  // T-882: rupees all-in, no R; the Kite cash binds; no day-budget headline, the Kite cash instead
  assert.match(fact(by(st, 'risk'), '1 lot loses'), /^₹1,432\.90? all-in$/);
  assert.equal(fact(by(st, 'risk'), 'Lots that fit'), '43 · cash');
  assert.equal(fact(by(st, 'risk'), 'Day budget'), undefined);
  assert.equal(fact(by(st, 'risk'), 'Kite cash'), '₹2,85,000');
  assert.match(fact(by(st, 'risk'), 'Worst case'), /premium to 0/);
  assert.equal(fact(by(st, 'idea'), 'Entry'), 'premium above 100.00', 'the unit is part of the fact');
  assert.match(fact(by(st, 'idea'), 'Stop'), /^80\.00 · −₹1,300(\.00)?\/lot$/);   // T-887: no R against a personal 1R
  assert.equal(fact(by(st, 'idea'), 'Targets'), 'T1 130.00 · T2 150.00');
  assert.deepEqual(by(st, 'idea').ladder, {unit: 'premium', entry: 100, stop: 80, targets: [130, 150], ltp: null, ltpLabel: null});
  assert.equal(fact(by(st, 'decision'), 'Status'), 'YOUR DECISION');
  assert.equal(by(st, 'decision').actions.map(a => a.id).join(), 'approve,reject', 'the decision buttons stay on step 5 (the header mirrors them)');
  assert.equal(by(st, 'trade').chipOnly, true); assert.equal(by(st, 'trade').chipText, 'My trade · not entered');
  assert.equal(by(st, 'outcome').chipOnly, true); assert.equal(by(st, 'outcome').chipText, 'Outcome · written at the close');
});

test('a BLOCKED idea: step 5 says why in a short fact (watch only, T-2111); a waiting row: approved time and the lapse', () => {
  const b = steps('q:25200');
  assert.equal(fact(by(b, 'decision'), 'Status'), 'BLOCKED');
  assert.equal(fact(by(b, 'decision'), 'Why'), 'watch only: Hard to exit: spread wide');
  const w = steps('wait:w1');
  assert.equal(fact(by(w, 'decision'), 'Approved'), '11:10');
  assert.equal(fact(by(w, 'trade'), 'Status'), 'NOT ENTERED');
  assert.match(fact(by(w, 'trade'), 'Lapses'), /^lapses 12:00/);
  assert.deepEqual(by(w, 'trade').actions.map(a => a.id), ['took', 'skip'], 'I took this / Skip stay on the box');
});

test('open positions: the stop alert, risk at the current stop, fills / LTP age / stop / targets; never a P&L figure in the headline', () => {
  const p = steps('pos:25100');
  assert.equal(fact(by(p, 'alert'), 'Event'), 'Stop hit'); assert.equal(by(p, 'alert').headline[0].tone, 'crit');   // T-2172: event codes read as sentences
  assert.ok(by(p, 'alert').actions.some(a => a.id === 'ack'), 'Acknowledge stays on box 1');
  assert.match(fact(by(p, 'risk'), 'At current stop'), /^−₹650(\.00)? \(gross\)$/);   // T-887: no R against a personal 1R
  assert.equal(fact(by(p, 'risk'), 'Trade R now'), '+1.00 R');
  assert.equal(fact(by(p, 'trade'), 'Fills'), 'BUY 65 (1 lot) @ 100.00');
  // T-959: the one age format (desk-format ageLabel, same as the client's) is "3 s", not the old "3s"
  assert.match(fact(by(p, 'trade'), 'LTP'), /^110\.00$/);   // T-1445: a fresh LTP shows no age counter
  for (const st of p) for (const h of st.headline) assert.doesNotMatch(`${h.k} ${h.v}`, /P&L|\+₹650/, `${st.id}: no P&L in a headline`);
  assert.equal(by(p, 'idea').chipText, 'Idea · personal trade, no MIA idea');
  assert.equal(by(p, 'evidence').chipText, 'Evidence · no gate (your own trade)');
  assert.equal(by(p, 'outcome').chipOnly, true, 'an open trade has no outcome yet: a chip, not an empty box');
  const l = steps('pos:25500');
  assert.equal(by(l, 'idea').chip.text, 'AS APPROVED');
  assert.equal(by(l, 'idea').ladder.ltp, null, 'box 2 shows the plan as approved');
  assert.deepEqual(by(l, 'trade').ladder, {unit: 'premium', entry: 100, stop: 90, targets: [130, 150], ltp: 110, ltpLabel: 'LTP'}, 'box 6 draws the trade with its LTP');
  assert.equal(fact(by(l, 'decision'), 'Approved · entered'), '11:02');
});

test('watch kinds: the Idea box holds the watch lines; every other step is a chip (no empty boxes)', () => {
  for (const key of ['pick:1', 'watch:W1', 'appr:i-ap']) {
    const st = steps(key);
    assert.ok(by(st, 'idea').headline.length >= 1 && by(st, 'idea').headline.length <= 4, `${key}: idea facts`);
    assert.equal(by(st, 'decision').chipOnly, true, `${key}: decision is a chip`);
    assert.equal(by(st, 'alert').chipOnly, true, `${key}: no alert = a chip`);
  }
});

test('a missing value reads UNKNOWN / UNAVAILABLE (never 0): no sizing, no stop, no LTP age', () => {
  const bare = M.buildDesk({session: {mode: 'LIVE', schedule}, monitor: {active: [pos('9', {current_stop: null, stop: null, r_multiple_now: null, quote_age_seconds: null})],
    queue: {items: [idea('9', {sizing: null, risk_day: null, backtest: null})]}}}, {now: NOW});
  const p = M.caseSteps(bare.byKey.get('pos:9'), {}, {now: NOW});
  assert.equal(fact(by(p, 'risk'), 'At current stop'), 'UNKNOWN: no stop set');
  assert.equal(fact(by(p, 'risk'), 'Stop'), 'NO STOP');
  assert.match(fact(by(p, 'risk'), 'Trade R now'), /^UNKNOWN/);
  assert.match(fact(by(p, 'trade'), 'LTP'), /age UNKNOWN$/);
  const i = M.caseSteps(bare.byKey.get('q:9'), {}, {now: NOW});
  assert.equal(fact(by(i, 'risk'), 'Lots that fit').split(' ')[0], 'UNAVAILABLE');
  // T-882: no day-budget headline; an unread Kite cash reads UNAVAILABLE, never 0
  assert.equal(fact(by(i, 'risk'), 'Day budget'), undefined);
  assert.equal(fact(by(i, 'risk'), 'Kite cash'), 'UNAVAILABLE');
  assert.match(fact(by(i, 'evidence'), 'Backtest'), /^UNAVAILABLE/);
});
