// T-389.2 / T-389.3 / T-389.11 and the trader-review must-fixes 2, 3, 4, 8, 10 (docs/reviews/2026-10/ux-T-389-trader-review.md).
// SIMULATED fixtures only: never market, account or approval evidence. Pure model tests (no DOM).
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {test} = require('node:test');
const dash = path.join(__dirname, '../orchestrator/dashboard');
const F = require(path.join(dash, 'desk-format.js'));
const M = require(path.join(dash, 'desk-model.js'));

const NOW = Date.parse('2026-10-13T06:00:00Z');   // Tue 13 Oct 2026 11:30 IST (SIMULATED clock)
const iso = minAgo => new Date(NOW - minAgo * 60000).toISOString();
const schedule = {segments: {FO: {continuous: ['09:15', '15:40']}, INDEX: {continuous: ['09:15', '15:15']}, CM_CAS: {continuous: ['09:15', '15:15']}}, verified: true, new_alerts_allowed: true};
const session = (over = {}) => ({mode: 'LIVE', label: 'In session', calendar_verified: true, closes_in_seconds: 4 * 3600, schedule, ...over});
const budget = {one_r: 6000, risk_pct: 2, equity: 300000, live_cash: 285000, daily_limit_r: 3, daily_budget_rupees: 18000, max_capital_per_trade_rupees: 12000, max_capital_per_trade_pct: 4, confirmed: true};
const contract = (sym, type, extra = {}) => ({tradingsymbol: sym, option_type: type, lot_size: 65, underlying: 'NIFTY', strike: 25200, instrument_token: 9100, ...extra});
const qItem = (id, minAgo, over = {}) => ({event_id: id, status: 'PENDING_APPROVAL', category: 'OPTION_IDEA', segment: 'FNO', title: id, event_at: iso(minAgo), message: 'SIMULATED',
  payload: {symbol: 'NIFTY', event_type: 'NEW_IDEA', price: 100, idea_id: `i-${id}`, contract: contract(`NIFTY26O13${id}CE`, 'CE', {display_name: 'NIFTY 13th w OCT 25200 CE', expiry: '2026-10-13'}),
    detail: {stop: 80, targets: [130, 150], reasons: ['SIMULATED reason']}}, risk_gate: {verdict: 'PASS', checks: [{name: 'premium_chase', status: 'PASS', limit: 10, unit: 'percent'}]}, ...over});
const pos = (key, minAgo, over = {}) => ({key, position_id: key, name: `NIFTY 13th w OCT ${key} CE`, tradingsymbol: `NIFTY26O13${key}CE`, exchange: 'NFO', kind: 'OPTION', side: 'BUY',
  underlying: 'NIFTY', quantity: 65, lots: 1, lot_size: 65, avg_price: 100, ltp: 110, pnl: 650, stop: 90, current_stop: 90, targets: [130], opened_at: iso(minAgo),
  quote_age_seconds: 3, quote_stale: false, verdict: {action: 'HOLD'}, pnl_basis: 'FILLS_FIFO_V1', alerts: [], ...over});
function monitor(over = {}) {
  return {version: 'v1', config: {poll_seconds: 15, quote_stale_seconds: 120, closed_linger_seconds: 0},
    active: [pos('25100', 90), pos('25200', 30)], waiting: [{key: 'w1', link_id: 'L1', idea_id: 'i-w1', tradingsymbol: 'NIFTY26O1325300CE', approved_at: iso(20), lapse_at: iso(-30), idea: {name: 'NIFTY 13th w OCT 25300 CE', entry: 90, stop: 70}}],
    queue: {items: [qItem('A', 5), qItem('B', 15)], blocked: [qItem('C', 10, {blocked_by: ['LIQUIDITY_THIN'], liquidity: {verdict: 'THIN', reasons: ['spread wide']}})],
      held: [qItem('H', 12, {payload: {...qItem('H', 12).payload, backtest_hold: {code: 'NEG_EXPECTANCY', reason: 'negative expectancy'}}})], watch: [
        {event_id: 'W1', category: 'INDEX_PLAN', status: 'PENDING_APPROVAL', event_at: iso(200), payload: {symbol: 'NIFTY', event_type: 'WATCHLIST', bullish_above: 25300, bearish_below: 25000}}]},
    alerts: [{event_id: 'al1', event_at: iso(1), event_type: 'STOP_HIT', tier: 'critical', category: 'PERSONAL_TRADE', position_id: '25100', tradingsymbol: 'NIFTY26O1325100CE'},
      {event_id: 'al2', event_at: iso(2), event_type: 'TARGET_1_HIT', tier: 'action', category: 'PERSONAL_TRADE', position_id: '25200', tradingsymbol: 'NIFTY26O1325200CE'}],
    alerts_policy: {enabled: true, group_window_seconds: 300, queue_visible_max: 7, quiet_from: '2026-10-13T09:15:00+05:30', quiet_until: '2026-10-13T09:30:00+05:30'},
    closed_today: {count: 1, day: {realised: -1200, unrealised: 1300, basis: 'FILLS_FIFO_V1', entries_today: 4}, items: [{key: 'x1', name: 'NIFTY 13th w OCT 25000 PE', tradingsymbol: 'NIFTY26O1325000PE', closed_at: iso(7), avg_price: 120, exit_price: 101.5, pnl: -1200}]},
    ...over};
}
const src = (over = {}) => ({monitor: monitor(), budget, session: session(), limits: {idea_gate: {mode: 'enforce', min_override_chars: 10, non_overridable_checks: ['fo_ban', 'expiry']}},
  picks: {picks: [{slot: 2, symbol: 'LT', side: 'BUY', status: 'WATCHING', trigger: {kind: '20D_HIGH', level: 3625.5}, levels: {entry: 3626, stop: 3590, targets: [3680]}},
    {slot: 1, symbol: 'SBIN', side: 'BUY', status: 'WATCHING', trigger: {kind: '20D_HIGH', level: 880}, levels: {entry: 881, stop: 870, targets: [900]}}]},
  observed: {family_status: 'UNPROVEN', signals: [{signal_id: 'o1', symbol: 'NIFTY', side: 'CE', state: 'RUNNING', triggered_at: iso(40), entry: 25150}]},
  plan: {session: '2026-10-13', as_of: iso(180), backdrop: {indices: {NIFTY: {spot: 25184}}, regime: {canonical: 'TREND_UP'}}, checklist: []}, ...over});
const laneKeys = desk => Object.fromEntries(desk.lanes.map(l => [l.id, l.rows.map(r => r.key)]));

test('sections: My trades, Ready to take, Take with care, Waiting for entry price, Watch only, then the folded Finished (T-1580)', () => {
  const desk = M.buildDesk(src(), {now: NOW});
  assert.deepEqual(desk.lanes.map(l => l.id), ['active', 'decide', 'care', 'entry', 'watch', 'done']);   // T-1580: the sections, Finished folded
  const k = laneKeys(desk);
  assert.deepEqual(k.active, ['pos:25200', 'pos:25100']);   // newest entry first; T-612 (Q4): no closed fold, no closed row on the desk
  // tracked-waiting first, then the cards to decide (nearest to entry, then newest; BLOCKED is a card too), then the
  // contracts waiting for their trigger; HELD has its own footer section
  // owner 23 Oct (cards must stay in place): oldest first inside a distance band, so a new card lands below
  // T-1580: a BLOCKED card (no approval) is Watch only; the held card is Take with care; the plan waits for its levels
  assert.deepEqual(k.decide, ['wait:w1', 'q:B', 'q:A']);
  assert.deepEqual(k.care, ['q:H']);
  assert.deepEqual(k.entry, ['watch:W1']);
  assert.deepEqual(k.watch, ['q:C']);
  assert.deepEqual(desk.reviewRows.map(r => r.key), ['plan:today', 'pick:1', 'pick:2', 'obs:o1'], 'plan, picks, observed: Review › Watching');
  assert.deepEqual(desk.closedRows.map(r => r.key), ['closed:x1|' + iso(7)], 'the closed leg is kept for Review only');
  assert.equal(new Set(desk.rows.map(r => r.key)).size, desk.rows.length, 'one row per subject');
  // alerts are on their rows, not a separate list
  assert.equal(desk.byKey.get('pos:25100').chip.text, 'STOP REACHED');
  assert.equal(desk.byKey.get('pos:25100').tier, 'critical');
  assert.equal(desk.byKey.get('pos:25200').chip.text, 'T1 HIT');
  assert.equal(M.defaultSelection(desk), 'pos:25100');                // first unacknowledged CRITICAL row
});

test('ordering is stable across polls: P&L, verdict, alerts and server order never reorder; a gate BLOCK moves the card to Take with care', () => {
  const first = laneKeys(M.buildDesk(src(), {now: NOW}));
  const m = monitor();
  m.active.reverse().forEach(r => { r.pnl = -r.pnl * 3; r.verdict = {action: 'EXIT'}; r.ltp = 81; });
  m.queue.items.reverse();
  m.alerts.push({event_id: 'al3', event_at: iso(0), event_type: 'STOP_NEAR', tier: 'action', position_id: '25200'});
  m.version = 'v2';
  const second = laneKeys(M.buildDesk(src({monitor: m}), {now: NOW + 15000}));
  assert.deepEqual(second, first);
  // T-1580: approving a BLOCK card needs a written reason, so it is listed under Take with care (the others keep their order)
  const blocked = monitor(); const moved = blocked.queue.items[0];
  moved.risk_gate = {verdict: 'BLOCK', checks: [{name: 'risk_reward', status: 'FAIL'}], reasons: ['x']};
  const third = laneKeys(M.buildDesk(src({monitor: blocked}), {now: NOW + 15000}));
  const key = `q:${moved.event_id}`;
  assert.ok(third.care.includes(key), JSON.stringify(third));
  assert.deepEqual(third.decide, first.decide.filter(k => k !== key));
  // acknowledging recolours in place, it does not move a row
  const acked = M.buildDesk(src(), {now: NOW, isAcked: g => g.id === 'al1'});
  assert.deepEqual(laneKeys(acked), first);
  assert.notEqual(acked.byKey.get('pos:25100').chip.text, 'STOP REACHED');
});

test('no Approve on watch, pick, observed, plan, TEST, BLOCKED or HELD rows', () => {
  const s = src();
  const desk = M.buildDesk(s, {now: NOW});
  const approveActs = row => M.caseSteps(row, s, {now: NOW})[4].actions.filter(a => ['approve', 'override', 'reject'].includes(a.id));
  for (const key of ['watch:W1', 'pick:1', 'pick:2', 'obs:o1', 'plan:today', 'q:C', 'q:H']) {
    const row = desk.byKey.get(key);
    assert.equal(row.approvable, false, key);
    assert.deepEqual(approveActs(row), [], key);
  }
  assert.equal(desk.byKey.get('q:C').chip.text, 'BLOCKED');
  assert.deepEqual(approveActs(desk.byKey.get('q:A')).map(a => a.id), ['approve', 'reject']);
  // TEST data: the same queue is never approvable
  const t = M.buildDesk({...s, testQueue: s.monitor.queue}, {now: NOW, test: true});
  for (const r of t.lanes.find(l => l.id === 'decide').rows.filter(x => x.lane === 'approve')) { assert.equal(r.approvable, false); assert.equal(r.chip.text, 'TEST'); assert.equal(r.test, true); }
  // read-only (phone / LAN): no write action at all
  const ro = M.caseSteps(desk.byKey.get('q:A'), s, {now: NOW, readOnly: true}).flatMap(st => st.actions);
  assert.deepEqual(ro, []);
});

test('T-1578: a backtest-HELD idea is approvable with a written reason; the Desk never says the false "allow_override is off"', () => {
  const NEG = {code: 'NEGATIVE_EXPECTANCY_AFTER_COSTS', reason: 'backtest expectancy after costs -211 rupees per lot is negative (n 406)',
    family: 'STAGED_BREAKDOWN', n: 406, t1_rate: 0.59, break_even_rate: 0.71, expectancy_after_costs: -211, stressed: -391, as_of: '2026-10-22'};
  const heldDesk = (over, limits) => {
    const m = monitor(); m.queue.held = [qItem('H', 12, {...over, payload: {...qItem('H', 12).payload, backtest_hold: NEG}})];
    const s = src({monitor: m, limits: {...src().limits, ...limits}});
    return {s, row: M.buildDesk(s, {now: NOW}).byKey.get('q:H')};
  };
  const allText = (row, s) => [row.approval.reason, ...M.caseSteps(row, s, {now: NOW}).flatMap(st => st.lines.map(l => l.v))].join(' | ');
  // the /monitor list has no approval state for held cards: the rule is risk.yaml backtest_gate.allow_override (old code: none)
  for (const [over, limits] of [[{}, {backtest_gate: {allow_override: true}}], [{approval: {state: 'OVERRIDE', never: []}}, {}],
    [{approval: {state: 'OK', never: []}}, {backtest_gate: {allow_override: true}}]]) {
    const {s, row} = heldDesk(over, limits);
    assert.equal(row.chip.text, 'BACKTEST SAYS THIS LOSES');
    assert.equal(row.approval.mode, 'override', JSON.stringify(over));
    assert.equal(row.approvable, true);
    assert.match(row.approval.reason, /^Approve needs a reason: the backtest says this setup loses money after costs \(STAGED_BREAKDOWN · n 406 · T1 59% vs break-even 71% · expectancy −₹211\/lot after costs/);
    assert.equal(M.sectionOf(row), 'care');
    const steps = M.caseSteps(row, s, {now: NOW});
    assert.ok(steps.flatMap(st => st.actions).some(a => a.id === 'override' && a.minChars === 10), 'the reason box');
    assert.ok(steps[2].lines.some(l => /HELD: approve needs a written reason/.test(l.v)));
    assert.doesNotMatch(allText(row, s), /allow_override is off|HELD: not approvable/);
  }
  // REFUSED by the server: its own reasons, no reason box
  const refused = heldDesk({approval: {state: 'REFUSED', never: ['INVALID_LEVELS: stop above entry']}}, {backtest_gate: {allow_override: true}});
  assert.equal(refused.row.approval.mode, 'none');
  assert.equal(refused.row.approval.reason, 'Not approvable: INVALID_LEVELS: stop above entry.');
  // switched off in risk.yaml: says exactly that
  const off = heldDesk({}, {backtest_gate: {allow_override: false}});
  assert.equal(off.row.approval.mode, 'none');
  assert.match(off.row.approval.reason, /allow_override is false/);
  // the rule not loaded yet: not approvable YET, never the false "is off"
  const s = src();
  const held = M.buildDesk(s, {now: NOW}).byKey.get('q:H');
  assert.equal(held.approval.mode, 'none');
  assert.match(held.approval.reason, /^Not approvable yet: .*not in this answer/);
  assert.ok(M.caseSteps(held, s, {now: NOW})[2].lines.some(l => /HELD: not approvable/.test(l.v)));
  const m = monitor(); m.queue.blocked = [qItem('G', 3, {risk_gate: {verdict: 'BLOCK', checks: [{name: 'risk_reward', status: 'FAIL', label: 'R:R'}], reasons: ['R:R below min']}})];
  const g = M.buildDesk(src({monitor: m}), {now: NOW}).byKey.get('q:G');
  assert.equal(g.approval.mode, 'override');
  const hard = monitor(); hard.queue.blocked = [qItem('X', 3, {risk_gate: {verdict: 'BLOCK', checks: [{name: 'fo_ban', status: 'FAIL'}], reasons: ['in ban']}})];
  assert.equal(M.buildDesk(src({monitor: hard}), {now: NOW}).byKey.get('q:X').approval.mode, 'none');   // non-overridable check
});

test('N/A steps keep their place: always seven steps in the same order', () => {
  const s = src();
  const desk = M.buildDesk(s, {now: NOW});
  for (const row of desk.rows) {
    const steps = M.caseSteps(row, s, {now: NOW});
    assert.deepEqual(steps.map(x => x.n), [1, 2, 3, 4, 5, 6, 7], row.key);
    assert.deepEqual(steps.map(x => x.id), ['alert', 'idea', 'evidence', 'risk', 'decision', 'trade', 'outcome']);
  }
  const personal = M.caseSteps(desk.byKey.get('pos:25200'), s, {now: NOW});
  assert.equal(personal[1].na, true); assert.match(personal[1].notes[0], /Personal trade; no MIA idea linked/);
  assert.equal(personal[2].na, true); assert.match(personal[2].notes[0], /No gate ran/);
  assert.equal(personal[4].na, true);
  assert.ok(!personal[3].lines.some(l => /Lots that fit/.test(l.k)), 'no entry sizing on an open trade');
  const pick = M.caseSteps(desk.byKey.get('pick:1'), s, {now: NOW});
  assert.equal(pick[2].na, true); assert.equal(pick[3].na, true); assert.equal(pick[4].na, true); assert.equal(pick[5].na, true);
  assert.match(pick[4].notes[0], /information only, watch only/);
  const idea = M.caseSteps(desk.byKey.get('q:A'), s, {now: NOW});
  assert.equal(idea[5].na, true); assert.equal(idea[1].na, undefined);
});

test('review 2: every level shows points and ₹ per lot; no R against a personal 1R (T-887)', () => {
  // T-887: an old caller still passing a 1R gets no R (the personal 1R is removed, T-882)
  const f = M.levelFacts({entry: 31.2, stop: 25.4, targets: [40.6], lotSize: 250, oneR: 6000});
  assert.equal(f[0].label, 'SL'); assert.ok(Math.abs(f[0].points + 5.8) < 1e-9); assert.ok(Math.abs(f[0].perLot + 1450) < 1e-6); assert.equal(f[0].r, null);
  assert.ok(Math.abs(f[1].perLot - 2350) < 1e-6);
  assert.equal(M.levelText(f[0]), 'SL 25.40 (−5.80 = −₹1,450/lot)');
  assert.equal(M.levelText(f[1]), 'T1 40.60 (+9.40 = +₹2,350/lot)');
  // T-882: no personal 1R exists, so a level without a 1R shows points and rupees only (never "R unknown")
  assert.equal(M.levelText(M.levelFacts({entry: 10, stop: 8, targets: [], lotSize: 65, oneR: null})[0]), 'SL 8.00 (−2.00 = −₹130/lot)');
  const steps = M.caseSteps(M.buildDesk(src(), {now: NOW}).byKey.get('q:A'), src(), {now: NOW});
  assert.ok(steps[1].lines.some(l => l.k === 'SL' && /−₹1,300\/lot/.test(l.v)));   // (80 - 100) x 65
});

test('review 3 / T-400 / T-882: lots that fit come from the server block (Kite cash) only; without it UNAVAILABLE, no upper bound', () => {
  // T-882: no server block: never "fits" and no "at most" bound (the 1R and capital-cap bounds are removed), even
  // when an old budget body still carries one_r and a capital cap; no 1R or capital-cap text either
  const sz = M.sizingFacts({entry: 100, stop: 90, lotSize: 65, budget});
  assert.equal(sz.fits, null); assert.equal(sz.fit, 'UNAVAILABLE'); assert.equal(sz.byCap, null);
  assert.equal(sz.atMost, null); assert.equal(sz.oneRText, null); assert.equal(sz.capText, null);
  assert.equal(sz.lossAtStop, 650);                                    // the loss at the technical stop stays a fact
  assert.equal(sz.text, 'Lots that fit: UNAVAILABLE (no server sizing for this row: Kite cash and charges unknown)');
  // server block (risk_budget.idea_sizing field names): its numbers and its binding are shown as they are
  // T-882: the server sends no lots by risk or capital; the Kite cash binds
  const server = {fit: 'FITS', lots_that_fit: 43, lots_that_fit_by_cash: 43, binding: ['cash'],
    text: 'Lots that fit: 43 (by cash 43). Binding: cash.', loss_per_lot_at_stop: 650, costs_per_lot: 62.7, slippage_per_lot: 70.2,
    loss_per_lot_all_in: 782.9, worst_case_per_lot: 6512.4, break_even_hit_rate_after_costs: 0.4861, break_even_hit_rate_before_costs: 0.4444,
    break_even_target: 't1', one_lot_notional: 6500, unavailable: {}, notes: []};
  const s2 = M.sizingFacts({entry: 100, stop: 90, lotSize: 65, budget, server});
  assert.equal(s2.fits, 43); assert.equal(s2.byCash, 43); assert.equal(s2.binding, 'cash'); assert.equal(s2.text, server.text);
  assert.equal(s2.byRisk, null); assert.equal(s2.byCap, null); assert.equal(s2.oneRText, null);
  // T-882: less than one lot by the Kite cash: 0, binding cash, the stop is never tightened
  const zero = M.sizingFacts({entry: 100, stop: 90, lotSize: 65, budget, server: {...server, fit: 'DOES_NOT_FIT', lots_that_fit: 0, lots_that_fit_by_cash: 0, binding: ['cash'], text: null}});
  assert.match(zero.text, /^Lots that fit: 0 \(by Kite cash 0\) · binding: cash\. Less than one lot fits.*never tightened/);
  assert.doesNotMatch(zero.text, /by risk|capital cap/);
  // T-882: Kite live cash unknown: UNAVAILABLE with the server's reason, never a guessed count or bound
  const un = M.sizingFacts({entry: 100, stop: 90, lotSize: 65, budget, server: {fit: 'UNAVAILABLE', lots_that_fit: null, lots_that_fit_by_cash: null,
    at_most: null, unavailable: {cash: 'Kite margins unavailable: SESSION_INVALID'}, text: null}});
  assert.equal(un.fits, null);
  assert.equal(un.text, 'Lots that fit: UNAVAILABLE (cash: Kite margins unavailable: SESSION_INVALID)');
  assert.equal(M.sizingFacts({entry: 100, stop: 90, lotSize: 65, budget: {}}).atMost, null);
  const src2 = fs.readFileSync(path.join(dash, 'desk-model.js'), 'utf8') + fs.readFileSync(path.join(dash, 'desk-v2.js'), 'utf8');
  assert.doesNotMatch(src2, /effective_per_trade|before costs \(higher after costs\)|Risk used/);
});

test('review 4: idea rows show live premium vs entry with its age, CHASE beyond the gate limit', () => {
  const m = monitor();
  m.queue.items[0].liquidity = {verdict: 'OK', bid: 111, ask: 112, as_of: new Date(NOW - 4000).toISOString(), lot_size: 65, volume_lots: 480, oi_lots: 5200, limits: {max_spread_pct: 2.5, min_volume_lots: 50, min_oi_lots: 500}};
  m.queue.items[1].liquidity = {verdict: 'OK', bid: 104, ask: 105, as_of: new Date(NOW - 2000).toISOString()};
  const desk = M.buildDesk(src({monitor: m}), {now: NOW});
  const a = desk.byKey.get('q:A'), b = desk.byKey.get('q:B');
  assert.equal(a.premium.chase, true); assert.ok(a.flags.includes('CHASE 12.0% past'));     // 112 is 12% above 100 > limit 10 (T-1348: how far)
  assert.match(a.sub, /now 112\.00 \(\+12\.0%\)$/);   // T-1445: a fresh quote shows no age (the exact time is the tooltip)
  assert.equal(b.premium.chase, false); assert.ok(!b.flags.some(f => /^CHASE/.test(f)));
  const none = M.premiumFacts({...m.queue.items[0], risk_gate: {verdict: 'PASS', checks: []}}, NOW);
  assert.equal(none.chase, false); assert.equal(none.limit, null);              // no limit in the payload: no invented number
  const liq = M.liquidityFacts(m.queue.items[0]);
  assert.equal(liq.spread, 1); assert.equal(liq.perLot, 65); assert.equal(liq.volumeLots, 480);
});

test('review 10: Kite symbol on every tradable row; monthly names carry the expiry date', () => {
  assert.equal(M.displayName({display_name: 'BANKNIFTY OCT 56500 PE', expiry: '2026-10-27', tradingsymbol: 'BANKNIFTY26OCT56500PE'}), 'BANKNIFTY OCT 56500 PE · exp 27th Oct');
  assert.equal(M.displayName({display_name: 'NIFTY 13th w OCT 25200 CE', expiry: '2026-10-13'}), 'NIFTY 13th w OCT 25200 CE');
  const desk = M.buildDesk(src(), {now: NOW});
  for (const key of ['pos:25100', 'wait:w1', 'q:A']) assert.match(desk.byKey.get(key).symbol, /^NIFTY26O13/, key);
  const ui = fs.readFileSync(path.join(dash, 'desk-v2.js'), 'utf8');
  assert.match(ui, /execCommand\('copy'\)/);                                     // copy also works on plain-HTTP phone pages
  assert.match(ui, /className = 'dv-sym'/);                                      // the symbol is printed as text beside Copy
});

test('phase modes come from /session/mode and the schedule; no session-time literal in the new files', () => {
  const pre = M.phaseOf({mode: 'PRE_OPEN', opens_in_seconds: 1380, schedule}, null, NOW);
  assert.equal(pre.id, 'pre'); assert.match(pre.label, /opens in 23 min/);
  const quiet = M.phaseOf(session(), {quiet_from: new Date(NOW - 60000).toISOString(), quiet_until: new Date(NOW + 60000).toISOString()}, NOW);
  assert.equal(quiet.id, 'opening');
  assert.equal(M.phaseOf(session({closes_in_seconds: 20 * 60}), null, NOW).id, 'last');
  assert.equal(M.phaseOf({mode: 'CLOSED'}, null, NOW).id, 'closed');
  const late = Date.parse('2026-10-13T09:50:00Z');                                // 15:20 IST: after the index close of the schedule
  assert.equal(M.phaseOf(session({mode: 'CLOSING'}), null, late).indexFrozen, true);
  assert.equal(M.phaseOf(session(), null, NOW).indexFrozen, false);
  const exp = M.expiryFacts('2026-10-13', M.phaseOf(session(), null, NOW), NOW);
  assert.equal(exp.today, true); assert.match(exp.text, /^EXPIRES TODAY · F&O close 15:40 · \d+ min$/);   // 15:40 from the schedule fixture
  assert.equal(M.expiryFacts('2026-10-27', null, NOW).daysLeft, 14);
  for (const f of ['desk-model.js', 'desk-v2.js', 'desk-format.js', 'desk-review.js', 'desk-tour.js']) {
    const text = fs.readFileSync(path.join(dash, f), 'utf8');
    assert.doesNotMatch(text, /['"`](09:15|09:30|14:45|15:15|15:26|15:30|15:40)['"`]/, f);
    // T-400: a broker square-off time is shown only from the server's time_facts (broker_rules.yaml), never typed here
    assert.doesNotMatch(text, /square.?off[^`'"]{0,20}\d{1,2}:\d{2}/i, f);
  }
});

test('discipline facts are plain text from existing data only', () => {
  const s = src();
  s.monitor.active[0].alerts = [{type: 'STOP_TRAILED', at: iso(3), price: 100}];
  const desk = M.buildDesk(s, {now: NOW});
  const facts = M.disciplineFacts(desk.byKey.get('pos:25100'), s, NOW);
  assert.ok(facts.some(t => /stop moved to 100\.00/.test(t)));
  assert.ok(facts.some(t => /4 entries today/.test(t)));   // 8 Oct wording: entries against the advisory limit
  assert.ok(facts.some(t => /last loss closed 7 min ago/.test(t)));
  const m = monitor(); m.active[0].tradingsymbol = 'NIFTY26O1325100PE';
  const s2 = src({monitor: m});
  const ideaFacts = M.disciplineFacts(M.buildDesk(s2, {now: NOW}).byKey.get('q:A'), s2, NOW);
  assert.ok(ideaFacts.some(t => /opposite direction, same underlying/.test(t)));
});

test('T-389.3: the shared formatters load before the Desk and behave as before', () => {
  const html = fs.readFileSync(path.join(dash, 'index.html'), 'utf8');
  assert.ok(html.indexOf('/desk-format.js') > 0 && html.indexOf('/desk-format.js') < html.indexOf('/desk-v2.js'));
  assert.equal(F.signedMoney(-693.4), '−₹693'); assert.equal(F.price(182.4), '182.40'); assert.equal(F.kiteExpiry('2026-10-13'), '13th Oct');
  assert.equal(F.queueKind({payload: {event_type: 'TARGET_1_HIT'}}), 'lifecycle'); assert.equal(F.queueKind({category: 'INDEX_PLAN', payload: {}}), 'watch');
  assert.equal(F.gateVerdict({verdict: 'PASS', checks: [{status: 'PASS'}, {status: 'UNAVAILABLE'}]}).text, 'UNAVAILABLE');
});

// ── 8 Oct 2026 (live: "F&O notifications were missing completely"; desk v2 less clear than v1). SIMULATED payloads ──
test('8 Oct: INFO alerts are counted (never silent AND invisible) with a line for the desk', () => {
  const info = (id, min, type) => ({event_id: id, event_at: iso(min), event_type: type, tier: 'info', category: 'OPTION_IDEA', symbol: 'NIFTY', tradingsymbol: 'X'});
  const d = M.buildDesk(src({monitor: monitor({alerts: [...monitor().alerts, info('i1', 3, 'IDEA_WITHDRAWN'), info('i2', 30, 'IDEA_EXPIRED'), info('i3', 40, 'IDEA_EXPIRED')]})}), {now: NOW});
  assert.equal(d.infoAlerts.events, 3);
  assert.match(M.infoAlertLine(d), /^3 info alerts today \(no sound, no banner/);
  assert.equal(M.infoAlertLine(M.buildDesk(src(), {now: NOW})), '');
});
test('8 Oct: the F&O line says alerted / failed a gate / duplicates (no count limit), with a why', () => {
  const silenced = {session: '2026-10-13', total: 3, shown: 6, by_reason: {duplicate_option: 3}, by_segment: {
    FNO: {shown: 6, silenced: 3, by_reason: {duplicate_option: 3}, budget_cap: null, budget_full_at: null}}};
  const queue = {blocked: [{segment: 'FNO'}], held: [{segment: 'FNO'}, {segment: 'STOCK'}]};
  const [line] = M.silencedLine(silenced, 'FNO', queue);
  assert.equal(line.text, 'F&O today: 4 alerted, 2 failed a gate (kept for review), 3 duplicates');
  assert.match(line.why, /no count limit/); assert.match(line.why, /notifications\.fno_count_limits in config\/ideas\.yaml/);
  assert.doesNotMatch(line.why, /your setting/i);   // T-924: no personal-setting wording
  // the old limits switched back on: the line names the rule and when the cap was first reached (IST)
  const limited = {by_segment: {FNO: {shown: 4, silenced: 140, by_reason: {session_budget: 120, window: 15, sector: 5}, budget_cap: 4, budget_full_at: '2026-10-13T10:15:00+05:30'}}};
  const [old] = M.silencedLine(limited, 'ALL', {});
  assert.match(old.text, /^F&O today: 4 alerted, 0 failed a gate \(kept for review\), 0 duplicates · 140 held back \(120 over the session count limit of 4 \(from 10:15\); 15 one per 15-min window; 5 one per sector\)$/);
  assert.match(old.why, /count limits are ON/);
  assert.equal(M.silencedLine(null), null);
  assert.equal(M.silencedLine({by_segment: {}}, 'ALL'), null);
});
test('8 Oct: the desk title composes with the alerts-fx "(!)" flash instead of overwriting it', () => {
  let base = null;
  const flashing = {titleFlashing: () => true, setBaseTitle: t => { base = t; return true; }};
  assert.deepEqual(M.composeTitle(2, flashing), {title: '(2) Orchestrator desk', write: false});
  assert.equal(base, '(2) Orchestrator desk');   // restored by alerts-fx when the flash ends
  assert.deepEqual(M.composeTitle(0, {titleFlashing: () => false, setBaseTitle: () => false}), {title: 'Orchestrator desk', write: true});
  assert.deepEqual(M.composeTitle(1, undefined), {title: '(1) Orchestrator desk', write: true});
  const fxSrc = fs.readFileSync(path.join(dash, 'alerts-fx.js'), 'utf8'), v2 = fs.readFileSync(path.join(dash, 'desk-v2.js'), 'utf8');
  assert.match(fxSrc, /titleFlashing: \(\) => savedTitle !== null/);
  assert.doesNotMatch(v2, /document\.title = crit \?/);   // the old unconditional overwrite is gone
  assert.match(v2, /M\.composeTitle\(/);
});
test('T-1401: the Desk lives only inside the web shell: no strip, sound group, header row or alert bar of its own', () => {
  const v2 = fs.readFileSync(path.join(dash, 'desk-v2.js'), 'utf8');
  assert.doesNotMatch(v2, /adoptAlertControls|soundBar|fxSlot|fxBanners|alertBar|hdrRow|strip\.append|embedded-workspace/);
  assert.doesNotMatch(v2, /watchPanel|rightLanes|rightEnd|dv-rail/);
  // the KPI strip, then the list | case, then Review and the phone boot mask (T-937: last, hidden once the first data is in)
  assert.match(v2, /root\.append\(kpiHost, desk, reviewHost, bootMask, ctxStore\)/);
  assert.equal(typeof M.adoptAlertControls, 'undefined', 'the stand-alone alert-control mover is deleted');
});
test('8 Oct (live, PETRONET CONVERTED): a lifecycle update says what changed, in kind-correct words, with the notification text', () => {
  const message = 'Important update — PETRONET\nWe are converting this Flash Trade (SIMULATED fixture text) to Short Term (POSITIONAL 1-3 months).\nUpdated target ₹302.75\nUpdated stop loss ₹278.25';
  const item = {event_id: 'fb0669b05b9c9be2', category: 'STOCK_IDEA', segment: 'STOCK', status: 'LAPSED', decision_note: 'lapsed: end of session', title: 'CONVERTED · PETRONET',
    event_at: iso(30), decided_at: iso(5), message, symbol: 'PETRONET',
    payload: {event_type: 'CONVERTED', kind: 'EQUITY', side: 'BUY', price: 288.8, contract: null, symbol: 'PETRONET', idea_id: 'idea-petronet',
      detail: {reason: 'FLASH_STOP_BREACHED', flash_stop: 288.8, flash_leg_return_pct: -3.15, new_stop: 278.25, new_target: 302.75, ema50: 286.11, trend_level: 278.25}}};
  const s = src({history: [item]});
  const d = M.buildDesk(s, {now: NOW});
  const row = d.byKey.get('end:idea-petronet');
  assert.ok(row, 'the update is an Ended-today row (T-612.4: keyed by its idea)');
  const steps = M.caseSteps(row, s, {now: NOW});
  assert.deepEqual(steps.map(x => x.n), [1, 2, 3, 4, 5, 6, 7]);
  const st2 = steps[1], text = st2.lines.map(l => `${l.k}: ${l.v}`).join('\n');
  assert.doesNotMatch(text, /premium|Entry condition/);                 // equity, and 288.80 is the breached flash stop, not an entry
  assert.match(text, /Flash leg: flash stop 288\.80 breached · flash leg -3\.15 %/);
  assert.match(text, /SL: 288\.80 → 278\.25 \(trend level\)/);
  assert.match(text, /Target: → 302\.75/);
  assert.match(text, /Reason: flash stop breached/);
  assert.match(text, /Horizon: POSITIONAL \(1-3 months\)/);   // T-871: one name per horizon (Flash = SHORT TERM 0-10 sessions)
  assert.doesNotMatch(text, /INTRADAY/);
  assert.equal(st2.message, message);                                   // the disclosure shows the stored text
  assert.match(steps[2].notes[0], /^Update to an earlier idea: evidence and size are on the original idea/);
  assert.match(steps[3].notes[0], /^Update to an earlier idea/);
  assert.equal(steps[4].notes[0], 'lapsed: end of session');            // no "lapsed: lapsed:"
  assert.equal(M.decisionNote({status: 'REJECTED', decision_note: 'too late'}), 'rejected: too late');
  // with the idea resolvable, step 2 offers the link to it
  const s2 = src({history: [item], ideas: [{idea_id: 'idea-petronet', symbol: 'PETRONET', horizon: 'FLASH', entry: 298.2, stop: 288.8}]});
  const row2 = M.buildDesk(s2, {now: NOW}).byKey.get('end:idea-petronet');
  assert.deepEqual(M.caseSteps(row2, s2, {now: NOW})[1].actions.map(a => [a.id, a.ideaId]), [['open-idea', 'idea-petronet']]);
  assert.match(fs.readFileSync(path.join(dash, 'desk-v2.js'), 'utf8'), /act\.id === 'open-idea'/);
});
test('8 Oct (live, NRML leg NIFTY26O1322200CE carried after the close): product, held size facts, advisory facts, closed-market wording, leg events', () => {
  const T = hm => `2026-10-13T${hm}:00+05:30`, now = Date.parse(T('16:44'));
  const leg = pos('22200', 0, {key: 'p-22200', position_id: 'p-22200', name: 'NIFTY 13th w OCT 22200 CE', tradingsymbol: 'NIFTY26O1322200CE', product: 'NRML', side: 'BUY',
    quantity: 65, lots: 1, lot_size: 65, avg_price: 167.55, ltp: 160.05, pnl: -487.5, stop: 17.08, current_stop: 17.08, targets: [200], opened_at: T('15:15'), leg_no: 2,
    quote_age_seconds: 5400, quote_stale: true,
    sizing: {budget: 6000, one_lot_risk: 9780, risk_at_stop: 9780, lots_that_fit: 0, flag: 'SKIP_SIZE', text: 'skip: one lot is above 1R'},
    verdict: {action: 'HOLD', broken: [{code: 'late_entry', text: 'entered after the last entry time'}]},
    alerts: [{type: 'PERSONAL_OPENED', at: T('15:15'), price: 167.55}, {type: 'PERSONAL_CLOSED', at: T('14:45'), price: 171.2}]});
  const s = src({monitor: monitor({active: [leg], alerts: [], closed_today: {count: 31, day: {realised: 0, unrealised: -487.5, basis: 'FILLS_FIFO_V1', entries_today: 32}, items: []}}),
    session: session({mode: 'CLOSED', label: 'Closed', closes_in_seconds: null}), limits: {max_trades_per_day: 5, last_entry_time: '14:45'}});
  const d = M.buildDesk(s, {now});
  const row = d.byKey.get('pos:p-22200');
  assert.equal(row.product, 'NRML · carries overnight');                  // opened today, still open after the close
  assert.equal(row.stale, false); assert.equal(row.marketClosed, true);
  assert.match(row.sub, /LTP 160\.05 · market closed$/); assert.doesNotMatch(row.sub, /STALE/);
  const steps = M.caseSteps(row, s, {now});
  const risk = steps.find(x => x.id === 'risk').notes.join('\n');
  // T-887: the old record's 1R, lot count and SKIP_SIZE are ignored; rupees only
  assert.match(risk, /Entry size: 1 lot ₹9,780(\.00)?, held quantity ₹9,780(\.00)? to the entry stop, before charges/);
  assert.doesNotMatch(risk, /\b1R\b|lots that fit/);
  assert.doesNotMatch(risk, /not shown on an open trade/);
  assert.match(risk, /32 entries today \(from your fills\) · your advisory limit 5 \(over; advisory, nothing is blocked\)/);
  assert.match(risk, /entered 15:15, after the last entry time 14:45 \(advisory\)/);
  assert.match(risk, /NRML · carried overnight/);
  assert.match(risk, /entered after the last entry time \(advisory rule\)/);
  assert.doesNotMatch(risk, /advice/i);
  const trade = steps.find(x => x.id === 'trade');
  assert.ok(trade.notes.includes('Market closed · last price 160.05 at the close; alerts resume at the next open.'));
  assert.doesNotMatch(trade.notes.join(' '), /alerts paused/);
  const ev = M.legEvents(leg);
  assert.deepEqual(ev.map(e => e.text), ['personal opened at 167.55 · leg 2', 'personal closed at 171.20 · earlier leg (leg 1)']);   // newest first, the leg named
  assert.equal(M.productTag({product: 'MIS'}, now), 'MIS · INTRADAY');
  assert.equal(M.productTag({}, now), null);
  const v2 = fs.readFileSync(path.join(dash, 'desk-v2.js'), 'utf8');
  assert.match(v2, /tag\(row\.product/); assert.match(v2, /M\.caseEvents\(row, isAcked\)/);
  // T-1574: this row's events (both Desks) carry the leg events, newest first
  assert.deepEqual(M.caseEvents({kind: 'position', src: leg, alerts: []}).map(e => e.text), ev.map(e => e.text));
});
test('8 Oct: v1 paper ideas: "Current stop (trailed)" with the stop at entry beside it, newest first', () => {
  assert.deepEqual(F.paperStop({stop: 105, initial_stop: 80, stop_trailed: true}), {label: 'Current stop (trailed)', value: 105, sub: 'stop at entry 80.00'});
  assert.deepEqual(F.paperStop({stop: 80, events: [{detail: {stop: 80}}]}), {label: 'Current stop', value: 80, sub: 'stop at entry 80.00'});
  const ideas = [{idea_id: 'a', entry_at: '2026-10-13T09:50:00+05:30'}, {idea_id: 'b', entry_at: '2026-10-13T11:05:00+05:30'}, {idea_id: 'c', entry_at: '2026-10-13T10:20:00+05:30'}];
  assert.deepEqual(ideas.slice().sort(F.newestEntryFirst).map(i => i.idea_id), ['b', 'c', 'a']);
});

// ── 8 Oct 2026 user decisions: carried option ideas (overnight carry allowed), "Today's summary" from 15:45, counting basis.
// SIMULATED fixtures; the NSE calendar is the committed config/market_calendar.json (20 Oct 2026 is a listed holiday).
const CAL = (() => { const raw = JSON.parse(fs.readFileSync(path.join(__dirname, '../config/market_calendar.json'), 'utf8')); return {available: true, holidays: raw.holidays, years: [raw.year]}; })();
const istAt = (day, hm) => Date.parse(`${day}T${hm}:00+05:30`);
const carriedIdea = (opened, expiry, extra = {}) => ({idea_id: 'C1', kind: 'OPTION', status: 'ACTIVE', opened_session: opened, entry_at: `${opened}T10:05:00+05:30`,
  contract: {tradingsymbol: 'NIFTY26OCT25000CE', expiry, option_type: 'CE', underlying: 'NIFTY'}, ...extra});

test('8 Oct carry: Thursday -> Friday: gap warning, no weekend warning, 1 trading day to expiry (highlighted)', () => {
  const c = M.carryFacts(carriedIdea('2026-10-07', '2026-10-09'), CAL, istAt('2026-10-08', '15:00'));   // Thu 8 Oct
  assert.equal(c.gap, 'Carried overnight: the price can open beyond the stop (gap); the stop does not protect overnight.');
  assert.equal(c.weekend, null); assert.equal(c.nextSession, '2026-10-09');
  assert.equal(c.dte, 1); assert.equal(c.dteLow, true); assert.match(c.dteText, /^1 trading day to expiry/);
});

test('8 Oct carry: Friday -> Monday weekend warning; 5 trading days to expiry (not highlighted)', () => {
  const c = M.carryFacts(carriedIdea('2026-10-08', '2026-10-16'), CAL, istAt('2026-10-09', '15:20'));   // Fri 9 Oct
  assert.equal(c.nextSession, '2026-10-12');
  assert.match(c.weekend, /^Next session Mon 12 Oct, after the weekend \(2 non-trading days\): more time decay and a bigger gap risk\.$/);
  assert.equal(c.dte, 5); assert.equal(c.dteLow, false);
});

test('8 Oct carry: before the 20 Oct NSE holiday: holiday warning; expiry 22 Oct = 2 trading days (highlighted)', () => {
  const c = M.carryFacts(carriedIdea('2026-10-16', '2026-10-22'), CAL, istAt('2026-10-19', '14:00'));   // Mon 19 Oct
  assert.equal(c.nextSession, '2026-10-21');
  assert.match(c.weekend, /after the NSE holiday Tue 20 Oct \(1 non-trading day\)/);
  assert.equal(c.dte, 2); assert.equal(c.dteLow, true);
});

test('8 Oct carry: not carried when opened today, closed, not entered or a stock idea; unknown calendar is UNKNOWN', () => {
  const now = istAt('2026-10-08', '15:00');
  assert.equal(M.carryFacts(carriedIdea('2026-10-08', '2026-10-09'), CAL, now), null);
  assert.equal(M.carryFacts(carriedIdea('2026-10-07', '2026-10-09', {status: 'CLOSED'}), CAL, now), null);
  assert.equal(M.carryFacts(carriedIdea('2026-10-07', '2026-10-09', {status: 'PENDING'}), CAL, now), null);
  assert.equal(M.carryFacts(carriedIdea('2026-10-07', '2026-10-09', {kind: 'EQUITY'}), CAL, now), null);
  const u = M.carryFacts(carriedIdea('2026-10-07', '2026-10-09'), null, now);
  assert.match(u.weekend, /UNKNOWN/); assert.match(u.dteText, /UNKNOWN/); assert.equal(u.dte, null);
  const y = M.carryFacts(carriedIdea('2026-12-30', '2027-01-07'), CAL, istAt('2026-12-31', '15:00'));   // next session in 2027: not in the file
  assert.match(y.weekend, /calendar for 2027 is not loaded/);
});

test('8 Oct: option ideas never say "INTRADAY: no overnight carry" in desk v2 / v1 code', () => {
  const v2 = fs.readFileSync(path.join(dash, 'desk-v2.js'), 'utf8'), model = fs.readFileSync(path.join(dash, 'desk-model.js'), 'utf8');
  assert.doesNotMatch(model, /OPTION: 'INTRADAY'/); assert.match(model, /may be carried; see the overnight risk/);
  assert.match(v2, /tag\(c \? 'MAY BE CARRIED' : 'INTRADAY'/); assert.match(v2, /see the overnight risk/);   // T-611.4: the pointer moved to the tag's title
  for (const f of ['desk-v2.js', 'desk-model.js', 'desk-review.js']) assert.doesNotMatch(fs.readFileSync(path.join(dash, f), 'utf8'), /no overnight carry/i);
});

const SUM_POLICY = {new_idea_sound: {mode: 'top_ranked', until_ist: '14:45', summary_from_ist: '15:45', valid: true},
  ranking: {available: true, top_n: 6, source: 'daily scan', buy: [{symbol: 'RELIANCE', rank: 1}], sell: [{symbol: 'INFY', rank: 2}]}};
const rankOfFx = require(path.join(dash, 'alerts-fx.js')).rankOf;
function summaryFixture() {
  const legs = [];
  for (let i = 0; i < 32; i += 1) legs.push({id: `L${i}`, tradingsymbol: `X${i}`, opened_at: `2026-10-08T${String(9 + Math.floor(i / 6)).padStart(2, '0')}:${String(20 + (i % 6) * 5)}:00+05:30`, opened_at_basis: 'FIRST_FILL', risk: {rupees_to_stop: 500}});
  legs[31].opened_at = '2026-10-08T14:50:00+05:30';                 // a late entry
  legs[3].risk = {rupees_to_stop: 1500}; legs[4].risk = {rupees_to_stop: 1200};   // two legs above 1R (1003)
  legs.push({id: 'LC', tradingsymbol: 'NIFTY26OCT25000PE', display_name: 'NIFTY 25000 PE', opened_at: null, opened_at_basis: 'CARRIED_FROM_EARLIER_SESSION', risk: {rupees_to_stop: null}});
  return {
    monitor: {
      silenced: {by_segment: {FNO: {shown: 10, silenced: 2, by_reason: {duplicate_option: 2}}, STOCK: {shown: 3, silenced: 1, by_reason: {session_budget: 1}}}},
      queue: {items: [], blocked: [{event_id: 'b1', segment: 'FNO'}], held: [{event_id: 'h1', segment: 'FNO'}, {event_id: 'h2', segment: 'STOCK'}]},
      closed_today: {day: {trades: 33, entries_today: 32, entries_limit: 5, open_legs: 0, wins: 12, losses: 21, closed_gross: -1500.5, costs: 4800, closed_net: -6300.5, note: 'gross, FIFO from fills'}},
      active: [],
    },
    outcomes: {items: [
      {symbol: 'RELIANCE', tradingsymbol: 'RELIANCE26OCT1400CE', side: 'BUY', outcome: 'T1_BEFORE_STOP', provenance: 'LIVE', gross_rupees_1_lot: 500},
      {symbol: 'INFY', tradingsymbol: 'INFY26OCT1500PE', side: 'BUY', outcome: 'OPEN', provenance: 'LIVE', gross_rupees_1_lot: null},
      {symbol: 'INFY', tradingsymbol: 'INFY26OCT1500CE', side: 'BUY', outcome: 'STOP_FIRST', provenance: 'LIVE', gross_rupees_1_lot: -300},   // INFY ranked on SELL only
      {symbol: 'SBIN', tradingsymbol: 'SBIN26OCT800CE', side: 'BUY', outcome: 'EXPIRED', provenance: 'LIVE', gross_rupees_1_lot: null},
      {symbol: 'SBIN', tradingsymbol: 'SBIN26OCT800PE', side: 'BUY', outcome: 'NOT_ENTERED', provenance: 'LIVE'},
      {symbol: 'RELIANCE', tradingsymbol: 'RELIANCE26OCT1400CE', side: 'BUY', outcome: 'STOP_FIRST', provenance: 'REPLAY', gross_rupees_1_lot: -999},
    ]},
    closed: {available: true, items: legs},
    budget: {one_r: 1003},
    limits: {last_entry_time: '14:45'},
  };
}

test('8 Oct summary: before 15:45 it says when it becomes available; the time comes from the day policy', () => {
  const s = M.dailySummary(summaryFixture(), SUM_POLICY, istAt('2026-10-08', '15:30'), rankOfFx);
  assert.equal(s.available, false); assert.equal(s.text, "Today's summary is available after 15:45 IST.");
  assert.match(M.dailySummary(summaryFixture(), null, istAt('2026-10-08', '16:00'), rankOfFx).text, /UNAVAILABLE/);
});

test('8 Oct summary: alerts / gate failures / duplicates, paper outcomes per rank tier, your day, advisory rules', () => {
  const s = M.dailySummary(summaryFixture(), SUM_POLICY, istAt('2026-10-08', '15:45'), rankOfFx);
  assert.equal(s.available, true);
  assert.deepEqual(s.alerts.segments, [{segment: 'FNO', alerted: 8, gateFailed: 2, duplicates: 2, heldBack: 0}, {segment: 'STOCK', alerted: 2, gateFailed: 1, duplicates: 0, heldBack: 1}]);
  assert.deepEqual(s.alerts.total, {alerted: 10, gateFailed: 3, duplicates: 2, heldBack: 1});
  assert.equal(s.paper.label, 'paper, UNPROVEN rules, gross; not your trades');
  const [top, rest] = s.paper.tiers;
  assert.deepEqual([top.id, top.ideas, top.entered, top.t1, top.stop, top.open, top.timeExit, top.gross], ['top', 2, 2, 1, 0, 1, 0, 500]);
  assert.deepEqual([rest.id, rest.ideas, rest.entered, rest.t1, rest.stop, rest.open, rest.timeExit, rest.notEntered, rest.gross, rest.grossMissing], ['rest', 3, 2, 0, 1, 0, 1, 1, -300, 1]);
  assert.equal(s.mine.entries, 32); assert.equal(s.mine.completed, 33); assert.equal(s.mine.wins, 12); assert.equal(s.mine.losses, 21);
  assert.equal(s.mine.gross, -1500.5); assert.equal(s.mine.charges, 4800); assert.equal(s.mine.net, -6300.5);
  assert.equal(s.mine.basis.text, '33 completed legs incl. 1 carried from an earlier day; 32 entries today');
  assert.deepEqual(s.mine.basis.carriedNames, ['NIFTY 25000 PE']);
  assert.equal(s.rules.late.n, 1); assert.equal(s.rules.overLimit.n, 27);
  assert.equal(s.rules.above1R.n, null); assert.doesNotMatch(s.rules.above1R.text, /\b1R\b/);   // T-887: no personal 1R
  assert.match(s.rules.overLimit.text, /27 entries over the advisory limit of 5 per day \(32 entries\)/);
  assert.match(s.rules.note, /Facts only .*nothing was blocked/); assert.doesNotMatch(s.rules.note, /personal rules/i);   // T-924
});

test('8 Oct summary: rank unavailable puts every paper idea in one tier and says why', () => {
  const s = M.dailySummary(summaryFixture(), {...SUM_POLICY, ranking: {available: false, reason: 'no daily scan stored yet'}}, istAt('2026-10-08', '16:00'), rankOfFx);
  assert.equal(s.paper.tiers.length, 1); assert.equal(s.paper.tiers[0].ideas, 5);
  assert.match(s.paper.rankNote, /Rank UNAVAILABLE: no daily scan stored yet/);
});

test('8 Oct counting basis (item C): completed legs vs entries, carried legs named', () => {
  const b = M.countingBasis({trades: 1, entries_today: 0}, [{opened_at: '2026-10-07T10:00:00+05:30', tradingsymbol: 'Y'}], istAt('2026-10-08', '12:00'));
  assert.equal(b.text, '1 completed leg incl. 1 carried from an earlier day; 0 entries today');
  assert.equal(M.countingBasis(null, [], 0), null);
});

// ── T-652 (user 10 Oct ~00:40: "buy sell options are coming together"): the engine posts a bearish option idea as a PE with
// payload side SELL, meaning BUY PE (T-049: every engine option idea is a long option). The desk labels it 'BUY PE · bearish',
// its entry is "premium above", the stop is a loss and the targets a profit, exactly as a CE. Only a stock short (or an
// explicitly short-marked option) is SELL. SIMULATED fixtures.
const peItem = (id, over = {}) => qItem(id, 3, {payload: {...qItem(id, 3).payload, side: 'SELL', idea_id: `i-${id}`,
  contract: contract(`NIFTY26O13${id}PE`, 'PE', {display_name: 'NIFTY 13th w OCT 25200 PE', expiry: '2026-10-13'})}, ...over});
const stockSell = id => ({event_id: id, status: 'PENDING_APPROVAL', category: 'STOCK_IDEA', segment: 'STOCK', title: 'INFY', event_at: iso(4), message: 'SIMULATED',
  payload: {symbol: 'INFY', event_type: 'NEW_IDEA', side: 'SELL', kind: 'EQUITY', price: 1500, idea_id: `i-${id}`, detail: {stop: 1520, targets: [1460]}},
  risk_gate: {verdict: 'PASS', checks: []}});
const t652Src = items => src({monitor: monitor({queue: {items, blocked: [], held: [], watch: []}})});

test('T-652 side words: option ideas are BUY CE · bullish / BUY PE · bearish; a stock SELL stays SELL; short marker only', () => {
  assert.equal(F.sideLabel({side: 'SELL', option: true, optionType: 'PE'}), 'BUY PE · bearish');
  assert.equal(F.sideLabel({side: 'BUY', option: true, optionType: 'CE'}), 'BUY CE · bullish');
  assert.equal(F.sideLabel({side: 'SELL', optionType: 'PE'}), 'BUY PE · bearish', 'an option type alone makes it an option');
  assert.equal(F.sideLabel({side: 'SELL', option: false}), 'SELL · stock idea');
  assert.equal(F.sideLabel({side: 'BUY', option: false}), 'BUY · stock');
  assert.equal(F.sideLabel({side: 'SELL', option: true, optionType: 'PE', short: true}), 'SELL PE · option selling');
  assert.equal(F.tradeSide({side: 'SELL', option: true}), 'BUY');
  assert.equal(F.tradeSide({side: 'SELL', option: false}), 'SELL');
  assert.equal(F.tradeSide({side: 'BUY', option: true, short: true}), 'SELL');
});

test('T-652 PE idea with payload side SELL: lane row, case chip, entry "above", stop a loss and targets a profit', () => {
  const s = t652Src([peItem('P'), qItem('A', 5)]);
  const desk = M.buildDesk(s, {now: NOW});
  const pe = desk.byKey.get('q:P'), ce = desk.byKey.get('q:A');
  assert.match(pe.sub, /^BUY PE · bearish · /);
  assert.match(ce.sub, /^BUY CE · bullish · /);
  assert.doesNotMatch(pe.sub, /SELL/);
  assert.match(desk.byKey.get('wait:w1').sub, /^BUY CE · bullish · triggered time unavailable · approved /, 'a waiting row with only a Kite tradingsymbol is an option too, and missing trigger time stays explicit');
  const idea = M.caseSteps(pe, s, {now: NOW}).find(st => st.id === 'idea');
  assert.equal(idea.chip.text, 'BUY PE · bearish');
  assert.equal(idea.lines.find(l => l.k === 'Side').v, 'BUY PE · bearish');
  assert.match(idea.lines.find(l => l.k === 'Entry condition').v, /^only if the premium trades above 100\.00 \(stop-limit: trigger 100\.00, limit a little above\)$/);
  assert.match(idea.lines.find(l => l.k === 'SL').v, /−₹1,300\/lot/);      // (80 − 100) × 65: a loss
  assert.match(idea.lines.find(l => l.k === 'T1').v, /\+₹1,950\/lot/);     // (130 − 100) × 65: a profit
  assert.equal(idea.headline.find(h => h.k === 'Entry').v, 'premium above 100.00');
  assert.ok(!JSON.stringify([idea.chip, idea.lines, idea.headline]).includes('SELL'), 'no SELL anywhere in the idea box of a long put');
  const ceIdea = M.caseSteps(ce, s, {now: NOW}).find(st => st.id === 'idea');
  assert.equal(ceIdea.chip.text, 'BUY CE · bullish');
  // the plain layer of the case file (desk-v2.js plainFor): same side as the model
  const sd = M.ideaSideOf(pe.src, pe.idea);
  assert.deepEqual([sd.side, sd.label], ['BUY', 'BUY PE · bearish']);
  const p = F.plainIdea({entry: 100, stop: 80, targets: [130], lot: 65, side: sd.side, option: true});
  assert.match(p.sentence, /premium trades above ₹100\.00/);
  assert.equal(p.cards.find(c => c.label === 'Target 1 ₹').sub, '+₹1,950 per lot');
  assert.equal(p.ladder.find(r => r.label === 'Target 1').tone, 'up');
  // plainIdea itself never reads a payload SELL on an option as selling
  assert.match(F.plainIdea({entry: 100, stop: 80, targets: [130], lot: 65, side: 'SELL', option: true}).sentence, /trades above/);
});

test('T-652 a stock SELL idea is still a short: SELL label, entry below, profit when the price falls to the target', () => {
  const s = t652Src([stockSell('S')]);
  const row = M.buildDesk(s, {now: NOW}).byKey.get('q:S');
  assert.match(row.sub, /^SELL · stock idea · /);
  const idea = M.caseSteps(row, s, {now: NOW}).find(st => st.id === 'idea');
  assert.equal(idea.chip.text, 'SELL · stock idea');
  assert.match(idea.lines.find(l => l.k === 'Entry condition').v, /^only if the price trades below 1,500\.00/);
  assert.equal(idea.headline.find(h => h.k === 'Entry').v, 'price below 1,500.00');
  assert.match(idea.lines.find(l => l.k === 'T1').v, /^T1 1,460\.00 \(\+40\.00/);   // (1500 − 1460): a profit for a short
});

test('T-652 a paper option idea (approaching) with side SELL reads as a long option; a short-marked option stays SELL', () => {
  const p = F.plainWatchRow({kind: 'approaching', name: 'NIFTY 25200 PE', src: {side: 'SELL', entry: 100, stop: 80, targets: [130], contract: {option_type: 'PE'}}});
  assert.match(p.sentence, /rises above ₹100\.00.*would BUY/);
  assert.doesNotMatch(p.sentence, /SELL/);
  const short = M.ideaSideOf({category: 'OPTION_SELL_IDEA', payload: {side: 'SELL', contract: {option_type: 'CE'}}}, null);
  assert.deepEqual([short.side, short.label], ['SELL', 'SELL CE · option selling']);
});

test('today watch excludes historical and undated unentered ideas without changing stored inputs', () => {
  const ideas = [
    {idea_id:'old-watch', symbol:'SYNTHETIC', status:'WATCH', opened_session:'2026-10-09', events:[{at:'2026-10-09T04:00:00Z'}]},
    {idea_id:'today-watch', symbol:'SYNTHETIC', status:'APPROACHING', opened_session:'2026-10-13', events:[{at:iso(5)}]},
    {idea_id:'unknown-watch', symbol:'SYNTHETIC', status:'PENDING', events:[]},
  ];
  const original = JSON.stringify(ideas);
  const desk = M.buildDesk(src({ideas}), {now:NOW});
  assert.deepEqual(desk.rows.filter(r=>r.kind==='approaching').map(r=>r.ideaId), ['today-watch']);
  assert.equal(JSON.stringify(ideas), original);
});

test('T-1348 audit: a WATCH / WATCH_ONLY / PENDING paper idea with no inbox row lists as WAITING; one with an inbox row is not repeated', () => {
  const ideas = [
    {idea_id: 'w-watch', symbol: 'SYNTHETIC', status: 'WATCH', opened_session: '2026-10-13', entry: 50, events: [{at: iso(30)}]},
    {idea_id: 'w-only', symbol: 'SYNTHETIC2', status: 'WATCH_ONLY', opened_session: '2026-10-13', events: [{at: iso(20)}]},
    {idea_id: 'w-pend', symbol: 'SYNTHETIC3', status: 'PENDING', opened_session: '2026-10-13', entry: 70, events: [{at: iso(10)}]},
    {idea_id: 'i-A', symbol: 'NIFTY', status: 'WATCH', opened_session: '2026-10-13', events: [{at: iso(5)}]},   // queue item A owns it
    {idea_id: 'w-active', symbol: 'SYNTHETIC4', status: 'ACTIVE', opened_session: '2026-10-13', events: [{at: iso(5)}]},
  ];
  const desk = M.buildDesk(src({ideas}), {now: NOW});
  const wait = desk.rows.filter(r => r.kind === 'approaching');
  assert.deepEqual(wait.map(r => r.ideaId).sort(), ['w-only', 'w-pend', 'w-watch']);
  assert.ok(wait.every(r => r.lane === 'entrywait' && !r.approvable && /^WAITING/.test(r.chip.text)), JSON.stringify(wait.map(r => [r.lane, r.chip])));
  assert.equal(desk.rows.filter(r => r.ideaId === 'i-A').length, 1);
});

test('T-1348 audit: a contract watch row shows the live premium with its age and labels the event spot with its time and age', () => {
  const w = {event_id: 'WC', category: 'OPTION_IDEA', status: 'PENDING_APPROVAL', event_at: iso(130), payload: {symbol: 'DRREDDY', event_type: 'WATCHLIST', idea_id: 'i-wc',
    contract: contract('DRREDDY26OCT1300CE', 'CE', {underlying: 'DRREDDY', display_name: 'DRREDDY OCT 1300 CE'}), detail: {level: 1290, spot: 1270}},
    quote_display: {display_only: true, state: 'LIVE', ltp: 31.5, ask: 31.8, bid: 31.2, as_of: iso(0.5), source: 'ws'}};
  const ideas = [{idea_id: 'i-wc', symbol: 'DRREDDY', status: 'WATCH', opened_session: '2026-10-13', targets: [40, 46, 52], stop: 24, underlying_invalidation: 1255, events: [{at: iso(130)}]}];
  const base = src({ideas, limits: {...src().limits, staged: {earliest: '09:45', latest_watch: '14:30', idea_expiry: '15:00'}}});
  base.monitor.queue.watch = [w];
  const desk = M.buildDesk(base, {now: NOW});
  const row = desk.byKey.get('watch:WC');
  assert.equal(row.lane, 'entrywait');
  assert.match(row.line2, /^premium 31\.80 · ask/);   // live premium and basis; T-1445: no age while the quote is fresh
  assert.match(row.line2, /DRREDDY 1,270\.00 at 09:20 \(event spot, 2 h 10 min old\)/);   // never shown as a live spot
  assert.match(row.dist, /to trigger \(from the 09:20 spot\)$/);
  const lines = M.caseSteps(row, base, {now: NOW}).find(s => s.id === 'idea').lines;
  const v = k => (lines.find(l => l.k === k) || {}).v;
  assert.match(v('Premium now'), /^31\.80/);
  assert.equal(v('Entry window'), '09:45–15:00 IST (no new watch after 14:30)');
  assert.equal(v('Targets'), 'T1 40.00 · T2 46.00 · T3 52.00');
  assert.equal(v('Stop'), '24.00');
  assert.match(v('Void if'), /^DRREDDY crosses 1,255\.00/);
  // a stale premium says so with its age; no staged config says the window is not in this answer
  w.quote_display = {...w.quote_display, state: 'STALE', as_of: iso(6), reason: 'the quote is 360s old (limit 60s)'};
  const stale = M.buildDesk(src({ideas, monitor: {...base.monitor}}), {now: NOW}).byKey.get('watch:WC');
  assert.match(stale.line2, /^premium 31\.80 · STALE 6 min · ask/);
  assert.equal(M.caseSteps(stale, src({ideas}), {now: NOW}).find(s => s.id === 'idea').lines.find(l => l.k === 'Entry window').v, 'not in this answer');
});

test('broker exit plan is visible in the personal Desk case while entry R stays unknown', () => {
  // T-1311 follow-up: the monitor's current_stop is MIA's stop only; with no MIA level the row says NO STOP and the GTT
  // rides along as "your GTT" (the old current_stop_source BROKER_GTT shape no longer exists)
  const row = pos('gtt', 5, {stop:null,current_stop:null,current_stop_source:null,targets:[],r_multiple_now:null,
    broker_gtt:{status:'AVAILABLE',triggers:[{label:'STOP_TRIGGER',trigger:8,price:7.9,quantity:65,covers_position:true},{label:'TARGET_TRIGGER',trigger:12,price:11.9,quantity:65,covers_position:true}]}});
  const source=src({monitor:monitor({active:[row]})});
  const desk=M.buildDesk(source,{now:NOW});
  const held=desk.byKey.get('pos:gtt');
  assert.equal(held.noStop,true);
  // T-1311 rule (T-1348 row): SL / T1 are MIA's levels; the GTT stop and target ride along as "your GTT"
  assert.match(held.lvl,/NO STOP · T1 — · your GTT SL 8\.00 \/ T 12\.00$/);
  const trade=M.caseSteps(held,source,{now:NOW}).find(step=>step.id==='trade');
  assert.match(JSON.stringify(trade),/Broker GTT/);
  // T-758: the broker plan is a visible fact line next to MIA's stop, not only a note (notes live in the info tooltip)
  const gtt = trade.lines.find(l => l.k === 'Broker GTT');
  assert.ok(gtt && /8\.00/.test(gtt.v) && /12\.00/.test(gtt.v), JSON.stringify(trade.lines));
  assert.ok(gtt.v.split(/\s+/).length <= 12, gtt.v);
  assert.match(JSON.stringify(trade),/12/);
});

// T-1288 (owner live 22 Oct 09:33): an APPROACHING option notice read NOW UNKNOWN / "no live quote" although the server
// had the premium; the server now sends a display-only item.quote_display (never item.liquidity) and the card reads it
// with its age, STALE when old; the entry and stop say they are set at the trigger. Old code: premiumFacts read only
// item.liquidity, so live was null and the risk step said UNAVAILABLE. SIMULATED fixtures only.
test('T-1288: an APPROACHING option row reads the display quote with its age and says entry/stop are set at the trigger', () => {
  const appr = qItem('P', 3, {payload: {symbol: 'SIMJUB', event_type: 'APPROACHING', price: 1012.4, idea_id: 'i-P', kind: 'OPTION',
    contract: contract('SIMJUB26NOV400PE', 'PE', {underlying: 'SIMJUB', lot_size: 1250, display_name: 'SIMJUB NOV 400 PE', expiry: '2026-11-24'}),
    detail: {level: 1010, spot: 1012.4, distance_atr: 0.12}}, risk_gate: {verdict: 'N/A', checks: []},
    quote_display: {display_only: true, state: 'LIVE', bid: 15.5, ask: null, ltp: 16, as_of: new Date(NOW - 12000).toISOString(), age_s: 12, reason: null}});
  const p = M.premiumFacts(appr, NOW);
  assert.equal(p.live, 16); assert.equal(p.basis, 'LTP'); assert.equal(p.ageS, 12); assert.equal(p.stale, false); assert.equal(p.display, true);
  assert.match(p.text, /^now 16\.00$/);   // T-1445: fresh, so no age text
  const stale = M.premiumFacts({...appr, quote_display: {...appr.quote_display, state: 'STALE', as_of: new Date(NOW - 300000).toISOString(), reason: 'the quote is 300s old (limit 60s)'}}, NOW);
  assert.equal(stale.stale, true); assert.match(stale.text, /now 16\.00 · STALE 5 min \(the quote is 300s old/);
  const none = M.premiumFacts({...appr, quote_display: {display_only: true, state: 'UNAVAILABLE', reason: 'the live quote is being fetched in the background (shown on the next refresh)'}}, NOW);
  assert.equal(none.live, null); assert.match(none.text, /^no live quote \(the live quote is being fetched in the background/);
  // the gate's quote still wins on an entry card (the pending path is unchanged)
  const gated = M.premiumFacts({...qItem('G', 1), liquidity: {verdict: 'OK', ask: 105, as_of: new Date(NOW - 2000).toISOString()}, quote_display: {state: 'LIVE', ltp: 1}}, NOW);
  assert.equal(gated.live, 105); assert.equal(gated.display, false);
  const plan = M.approachPlan(appr, null);
  assert.match(plan.entryText, /not set yet: the engine posts the premium entry only if SIMJUB breaks below 1,?010\.00 \(previous-day low/);
  assert.equal(plan.stopText, 'not set yet: set with the entry');
  assert.equal(M.approachPlan(qItem('E', 1), null), null);
  const m = monitor(); m.queue.items = [appr];
  const s = src({monitor: m});
  const row = M.buildDesk(s, {now: NOW}).byKey.get('q:P');
  const steps = M.caseSteps(row, s, {now: NOW});
  const risk = steps.find(x => x.id === 'risk');
  assert.equal(risk.chip.text, 'NOT SET YET'); assert.ok(!/UNAVAILABLE/.test(JSON.stringify(risk)), JSON.stringify(risk));
  const idea = steps.find(x => x.id === 'idea');
  assert.match(idea.lines.find(l => l.k === 'Entry condition').v, /not set yet/);
  const ev = steps.find(x => x.id === 'evidence');
  assert.match(ev.lines.find(l => l.k === 'Premium now').v, /now 16\.00 \(LTP\)|now 16\.00$/);
});

// T-1437 (live 23 Oct 14:10: 11 of 41 rows, all in the "held by backtest" section, read "no live quote · trigger set 14:08"):
// the server attached a display quote only to APPROACHING / WATCHLIST rows, so a held card carried neither item.liquidity
// (the gate quote is fetched for pending cards only) nor item.quote_display. The Desk reads item.quote_display for any
// row without a gate quote; once the server sends it for held cards the held row shows the premium with its age, and a
// held row with no quote still says why. SIMULATED fixtures only.
test('T-1437: a held (backtest) row shows its premium and age from item.quote_display, and says why when there is none', () => {
  const quote = {display_only: true, state: 'LIVE', bid: 15.5, ask: 16.5, ltp: 16, as_of: new Date(NOW - 20000).toISOString(), age_s: 20, reason: null};
  const mk = q => { const m = monitor(); m.queue.held = [qItem('H', 12, {status: 'HELD_BACKTEST', ...(q ? {quote_display: q} : {}), payload: {...qItem('H', 12).payload, backtest_hold: {code: 'NEG_EXPECTANCY', reason: 'negative expectancy'}}})]; return M.buildDesk(src({monitor: m}), {now: NOW}).byKey.get('q:H'); };
  const withQ = mk(quote);
  assert.equal(withQ.premium.live, 16.5); assert.equal(withQ.premium.ageS, 20);
  assert.match(M.premiumLine(withQ.premium), /^16\.50 · ask$/);   // fresh (20 s): no age chip text (T-1445)
  assert.doesNotMatch(withQ.sub, /no live quote/); assert.match(withQ.sub, /now 16\.50/);
  const without = mk(null);
  assert.equal(without.premium.live, null); assert.match(without.sub, /no live quote/);
});

// Closed-market fix, 23 Oct night (live 23 Oct night, HELD Evidence "Premium now: no live quote · chase limit not in this payload"): after the
// close the server's display quote is MARKET_CLOSED with the last premium; it wins over a gate quote (NO_QUOTE then)
// and the Evidence line names it with its time and the distance to entry. SIMULATED fixtures only.
test('closed market: a MARKET_CLOSED display quote is the last premium with its time, never "no live quote" or STALE', () => {
  const closedQ = {display_only: true, state: 'MARKET_CLOSED', bid: 108, ask: 112, ltp: 110, as_of: new Date(NOW - 3 * 3600000).toISOString(), age_s: 10800, reason: 'market closed: last premium of 13 Oct 08:30 IST'};
  const held = qItem('H', 12, {status: 'HELD_BACKTEST', quote_display: closedQ, liquidity: {verdict: 'NO_QUOTE', reasons: ['no live quote']}});
  const p = M.premiumFacts(held, NOW);
  assert.equal(p.closed, true); assert.equal(p.live, 110); assert.equal(p.stale, false); assert.equal(p.showAge, false); assert.equal(p.basis, null);
  assert.equal(p.text, `last premium ₹110.00 at ${F.hhmm(closedQ.as_of)} (market closed) · 10.0% above entry`);
  assert.equal(M.premiumLine(p), p.text);
  const m = monitor(); m.queue.held = [held];
  const s = src({monitor: m});
  const row = M.buildDesk(s, {now: NOW}).byKey.get('q:H');
  const ev = M.caseSteps(row, s, {now: NOW}).find(x => x.id === 'evidence');
  const line = ev.lines.find(l => l.k === 'Premium now').v;
  assert.match(line, /^last premium ₹110\.00 at \d\d:\d\d \(market closed\) · 10\.0% above entry/); assert.doesNotMatch(line, /no live quote|STALE/);
});

// T-1327 follow-up (live 22 Oct, RELIANCE NOV 1190 PE: Desk 33.90 'delayed (Kite snapshot)' while the stream's last trade
// was 33.45): the price word follows the source. Old code: every non-live price said "delayed (Kite snapshot)".
test('T-1327: a position price says live, the stream last trade or the Kite snapshot by its source', () => {
  const row = over => M.buildDesk(src({monitor: monitor({active: [pos('px', 5, over)]})}), {now: NOW}).byKey.get('pos:px');
  const tick = row({price: {ltp: 110, source: 'KITE_WS_TICK', label: 'live · Kite stream', age_seconds: 1, delayed: false}});
  assert.match(tick.line2, /^LTP 110\.00 · live · /); assert.doesNotMatch(tick.line2, /snapshot|delayed/);
  const last = row({price: {ltp: 110, source: 'KITE_WS_TICK_LAST', label: 'last trade 11:20:05 · Kite stream (no trade since)', age_seconds: 40, delayed: true}});
  assert.match(last.line2, /^LTP 110\.00 · last trade 11:20:05 · Kite stream \(no trade since\) · /);
  assert.doesNotMatch(last.line2 + last.sub, /snapshot|delayed/);
  assert.doesNotMatch(last.line2, /STALE|\d+ s\b/);                                  // T-1445: a fresh price shows no age
  // an old last trade the server calls fresh (quote_stale false: synced, the stream vouches for it) is not STALE by its age
  const oldLast = row({quote_stale: false, quote_age_seconds: 900, price: {ltp: 110, source: 'KITE_WS_TICK_LAST', label: 'last trade 11:05:00 · Kite stream (no trade since)', age_seconds: 900, delayed: true}});
  assert.equal(oldLast.stale, false); assert.match(oldLast.line2, /^LTP 110\.00 · last trade 11:05:00 · Kite stream \(no trade since\) · /);
  assert.doesNotMatch(oldLast.line2, /STALE|snapshot/);
  const oldSrc = src({monitor: monitor({active: [pos('px', 5, {quote_stale: false, quote_age_seconds: 900, price: {source: 'KITE_WS_TICK_LAST', age_seconds: 900}})]})});
  const oldCase = M.caseSteps(M.buildDesk(oldSrc, {now: NOW}).byKey.get('pos:px'), oldSrc, {now: NOW}).find(x => x.id === 'trade');
  assert.doesNotMatch(JSON.stringify(oldCase), /alerts paused|STALE/);
  // code review 23 Oct #1: when the server says stale (dead feed, sync too old), the last trade IS STALE (old code: never)
  const deadLast = row({quote_stale: true, quote_age_seconds: 900, price: {ltp: 110, source: 'KITE_WS_TICK_LAST', label: 'last trade 11:05:00 · Kite stream (no trade since)', age_seconds: 900, delayed: true, stale: true}});
  assert.equal(deadLast.stale, true); assert.match(deadLast.line2, /STALE · 15 min/);  const rest = row({price: {ltp: 110, source: 'KITE_REST_POSITIONS', label: 'delayed · Kite positions snapshot read 11:19:00', age_seconds: 20, delayed: true}});
  assert.match(rest.line2, /^LTP 110\.00 · delayed \(Kite snapshot\) · /);
  // the 1 s price feed overlay (price_source / price_label) wins over the older monitor block
  assert.equal(M.positionPriceWord({price_source: 'KITE_WS_TICK_LAST', price_label: 'last trade 11:29:58 · Kite stream (no trade since)',
    price: {source: 'KITE_REST_POSITIONS', label: 'delayed · snapshot'}}), 'last trade 11:29:58 · Kite stream (no trade since)');
  assert.equal(M.positionPriceWord({price_source: 'KITE_WS_TICK_LAST', price: {source: 'KITE_REST_POSITIONS', label: 'x'}}), 'last trade · Kite stream (no trade since)');
  // live 23 Oct 17:07 ("9.30 live · Kite stream · Closed"): after the close the server's last-price label, never "live"
  assert.equal(M.positionPriceWord({price: {source: 'KITE_WS_TICK', label: 'last price 15:29 (market closed)'}}), 'last price 15:29 (market closed)');
  assert.equal(M.positionPriceWord({price_source: 'KITE_WS_TICK', price_label: 'live · Kite stream'}), 'live');
  const closedRow = M.buildDesk(src({monitor: monitor({active: [pos('px', 5, {quote_state: 'MARKET_CLOSED', ltp: 9.3, price: {ltp: 9.3, source: 'KITE_WS_TICK', label: 'last price 15:29 (market closed)', age_seconds: 5800}})]})}), {now: NOW}).byKey.get('pos:px');
  assert.match(closedRow.line2, /^LTP 9\.30 · last price 15:29 \(market closed\) · /); assert.doesNotMatch(closedRow.line2, /live/);
  // T-1445: stale shows STALE · N min (whole minutes), never a clock that ticks in seconds
  const stale = row({quote_stale: true, quote_age_seconds: 400, price: {ltp: 110, source: 'KITE_REST_POSITIONS', age_seconds: 400, delayed: true}});
  assert.match(stale.line2, /^LTP 110\.00 · STALE · 7 min · delayed \(Kite snapshot\) · /);
});

// T-1311 follow-up (owner 22 Oct: "system should keep its own sl and mine for reference"): T1 is MIA's first target from
// level_sources.mia, never the GTT target; your GTT shows from level_sources.yours. Old code: positionTargets put the GTT
// target first (T1 12.00) and a BROKER_GTT current_stop_source branch could show the GTT stop as SL.
test('T-1311: position SL and T1 come from level_sources.mia; your GTT from level_sources.yours', () => {
  const ls = {mia: {source: 'MIA_RULE', stop: 92, initial_stop: 90, targets: [125, 140]},
    yours: {source: 'BROKER_GTT', gtt_stop: 85, gtt_target: 150, own_stop: 88, own_stop_source: 'USER_PLAN'}};
  const gtt = {status: 'AVAILABLE', triggers: [{label: 'STOP_TRIGGER', trigger: 85, price: 84.9, quantity: 65, covers_position: true},
    {label: 'TARGET_TRIGGER', trigger: 150, price: 149.9, quantity: 65, covers_position: true}]};
  const r = pos('lv', 5, {stop: 90, current_stop: 92, current_stop_source: 'MIA_RULE', targets: [125, 140], level_sources: ls, broker_gtt: gtt});
  assert.deepEqual(M.positionTargets(r), [125, 140]);
  const s = src({monitor: monitor({active: [r]})});
  const row = M.buildDesk(s, {now: NOW}).byKey.get('pos:lv');
  assert.match(row.lvl, /^avg 100\.00 · SL 92\.00 · T1 125\.00 · your GTT SL 85\.00 \/ T 150\.00 · your stop 88\.00$/);
  assert.equal(row.stopNow, 92); assert.equal(row.noStop, false);
  const trade = M.caseSteps(row, s, {now: NOW}).find(x => x.id === 'trade');
  assert.equal(trade.lines.find(l => l.k === 'Current stop').v, '92.00');
  assert.equal(trade.lines.find(l => l.k === 'Targets').v, '125.00 / 140.00');
  // MIA has no level (only your GTT): NO STOP, no T1, never the GTT values as SL / T1
  const bare = pos('nb', 5, {stop: null, current_stop: null, targets: [], broker_gtt: gtt,
    level_sources: {mia: {source: 'MIA_RULE', stop: null, targets: []}, yours: ls.yours}});
  const s2 = src({monitor: monitor({active: [bare]})});
  const nb = M.buildDesk(s2, {now: NOW}).byKey.get('pos:nb');
  assert.match(nb.lvl, /^avg 100\.00 · NO STOP · T1 — · your GTT SL 85\.00 \/ T 150\.00 · your stop 88\.00$/);
  assert.equal(nb.noStop, true);
  assert.equal(M.caseSteps(nb, s2, {now: NOW}).find(x => x.id === 'trade').lines.find(l => l.k === 'Current stop').v, 'NO STOP');
  // the dead BROKER_GTT stop-source branch is gone from the model
  assert.doesNotMatch(fs.readFileSync(path.join(dash, 'desk-model.js'), 'utf8'), /current_stop_source === 'BROKER_GTT'/);
});

// T-1572: a held card's numbers arrive in payload.backtest_hold.figures (orchestrator/ideas/backtest_gate.py hold_record /
// hold_figures, the shape /monitor?view=desk sends); the line used to read them at the top level and said "backtest numbers
// not in this answer" on every live held card. SIMULATED figures.
test('T-1572 backtestHoldLine reads backtest_hold.figures (the server shape)', () => {
  const item = {payload: {backtest_hold: {gate: 'BACKTEST', status: 'HELD_BACKTEST', mode: 'enforce_negative', code: 'NEGATIVE_EXPECTANCY_AFTER_COSTS',
    reason: 'backtest expectancy after costs -355 rupees per lot is negative (n 29279)',
    figures: {family: 'STAGED_BREAKDOWN', n: 29279, t1_rate: 0.55, break_even_t1_rate: 0.6, expectancy: -355, stressed_expectancy: -420, as_of: '2026-10-22'}}}};
  const line = M.backtestHoldLine(item);
  assert.doesNotMatch(line, /not in this answer/);
  assert.match(line, /^STAGED_BREAKDOWN · n 29279 · T1 55% vs break-even 60% · expectancy −₹355\/lot after costs \(stressed −₹420\) · as of 2026-10-22$/);
  // the old top-level keys still read (older stored events)
  assert.match(M.backtestHoldLine({payload: {backtest_hold: {family: 'X', n: 12, t1_rate: 0.5, break_even_rate: 0.4, expectancy_after_costs: 10, stressed: 5, as_of: '2026-10-01'}}}), /^X · n 12 · T1 50% vs break-even 40%/);
  // no figures anywhere: says so with the reason
  assert.match(M.backtestHoldLine({payload: {backtest_hold: {family: 'Y', code: 'NO_CELL', figures: {}}}}), /^Y · backtest numbers not in this answer \(NO_CELL\)$/);
});
