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

test('lane membership: one row per subject in five fixed lanes', () => {
  const desk = M.buildDesk(src(), {now: NOW});
  assert.deepEqual(desk.lanes.map(l => l.id), ['mine', 'waiting', 'approve', 'watching', 'done']);
  const k = laneKeys(desk);
  assert.deepEqual(k.mine, ['pos:25200', 'pos:25100']);              // newest entry first
  assert.deepEqual(k.waiting, ['wait:w1']);
  assert.deepEqual(k.approve, ['q:A', 'q:C', 'q:H', 'q:B']);          // by idea time, newest first; BLOCKED / HELD are rows too
  assert.deepEqual(k.watching, ['plan:today', 'watch:W1', 'pick:1', 'pick:2', 'obs:o1']);   // fixed sub-group order, picks by slot
  assert.deepEqual(k.done, ['closed:x1|' + iso(7)]);
  assert.equal(new Set(desk.rows.map(r => r.key)).size, desk.rows.length, 'one row per subject');
  // alerts are on their rows, not a separate list
  assert.equal(desk.byKey.get('pos:25100').chip.text, 'STOP REACHED');
  assert.equal(desk.byKey.get('pos:25100').tier, 'critical');
  assert.equal(desk.byKey.get('pos:25200').chip.text, 'T1 HIT');
  assert.equal(M.defaultSelection(desk), 'pos:25100');                // first unacknowledged CRITICAL row
});

test('ordering is stable across polls: P&L, verdict, alerts and gate changes never reorder', () => {
  const first = laneKeys(M.buildDesk(src(), {now: NOW}));
  const m = monitor();
  m.active.reverse().forEach(r => { r.pnl = -r.pnl * 3; r.verdict = {action: 'EXIT'}; r.ltp = 81; });
  m.queue.items.reverse(); m.queue.items[0].risk_gate = {verdict: 'BLOCK', checks: [{name: 'risk_reward', status: 'FAIL'}], reasons: ['x']};
  m.alerts.push({event_id: 'al3', event_at: iso(0), event_type: 'STOP_NEAR', tier: 'action', position_id: '25200'});
  m.version = 'v2';
  const second = laneKeys(M.buildDesk(src({monitor: m}), {now: NOW + 15000}));
  assert.deepEqual(second, first);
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
  for (const r of t.lanes.find(l => l.id === 'approve').rows) { assert.equal(r.approvable, false); assert.equal(r.chip.text, 'TEST'); assert.equal(r.test, true); }
  // read-only (phone / LAN): no write action at all
  const ro = M.caseSteps(desk.byKey.get('q:A'), s, {now: NOW, readOnly: true}).flatMap(st => st.actions);
  assert.deepEqual(ro, []);
});

test('review 8: a backtest-HELD idea is never offered "Approve anyway"; a risk-gate BLOCK needs a written reason', () => {
  const s = src();
  const desk = M.buildDesk(s, {now: NOW});
  const held = desk.byKey.get('q:H');
  assert.equal(held.chip.text, 'HELD'); assert.equal(held.approval.mode, 'none');
  assert.match(held.approval.reason, /Not approvable/);
  const steps = M.caseSteps(held, s, {now: NOW});
  assert.ok(!steps.flatMap(st => st.actions).some(a => /anyway/i.test(a.label)));
  assert.ok(steps[2].lines.some(l => /HELD: not approvable/.test(l.v)));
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
  assert.match(pick[4].notes[0], /information only, observe-only/);
  const idea = M.caseSteps(desk.byKey.get('q:A'), s, {now: NOW});
  assert.equal(idea[5].na, true); assert.equal(idea[1].na, undefined);
});

test('review 2: every level shows points, ₹ per lot and R from the confirmed 1R', () => {
  const f = M.levelFacts({entry: 31.2, stop: 25.4, targets: [40.6], lotSize: 250, oneR: 6000});
  assert.equal(f[0].label, 'SL'); assert.ok(Math.abs(f[0].points + 5.8) < 1e-9); assert.ok(Math.abs(f[0].perLot + 1450) < 1e-6); assert.ok(Math.abs(f[0].r + 1450 / 6000) < 1e-9);
  assert.ok(Math.abs(f[1].perLot - 2350) < 1e-6);
  assert.equal(M.levelText(f[0]), 'SL 25.40 (−5.80 = −₹1,450/lot, −0.24 R)');
  assert.equal(M.levelText(f[1]), 'T1 40.60 (+9.40 = +₹2,350/lot, +0.39 R)');
  assert.match(M.levelText(M.levelFacts({entry: 10, stop: 8, targets: [], lotSize: 65, oneR: null})[0]), /R unknown/);
  const steps = M.caseSteps(M.buildDesk(src(), {now: NOW}).byKey.get('q:A'), src(), {now: NOW});
  assert.ok(steps[1].lines.some(l => l.k === 'SL' && /−₹1,300\/lot/.test(l.v)));   // (80 - 100) x 65
});

test('review 3 / T-400: lots that fit come from the server block only; without it at most an upper bound (review M3)', () => {
  // no server block: never "fits"; at most min(1R before the daily budget / loss at stop, capital cap / notional)
  const sz = M.sizingFacts({entry: 100, stop: 90, lotSize: 65, budget});
  assert.equal(sz.fits, null); assert.equal(sz.fit, 'UNAVAILABLE'); assert.equal(sz.byCap, 1);
  assert.deepEqual(sz.atMost, {lots: 1, by: 'capital cap'});
  assert.match(sz.text, /^Lots that fit: UNAVAILABLE .*At most 1 by capital cap\.$/);
  // server block (risk_budget.idea_sizing field names): its numbers and its binding are shown as they are
  const server = {fit: 'FITS', lots_that_fit: 1, lots_that_fit_by_risk: 8, lots_that_fit_by_cash: 43, lots_that_fit_by_capital: 1, binding: ['capital'],
    text: 'Lots that fit: 1 (by risk 8 · by cash 43 · by capital 1). Binding: capital.', loss_per_lot_at_stop: 650, costs_per_lot: 62.7, slippage_per_lot: 70.2,
    loss_per_lot_all_in: 782.9, loss_per_lot_all_in_r: 0.13, worst_case_per_lot: 6512.4, worst_case_r: 1.09, break_even_hit_rate_after_costs: 0.4861, break_even_hit_rate_before_costs: 0.4444,
    break_even_target: 't1', one_lot_notional: 6500, one_r_available: 6000, unavailable: {}, notes: []};
  const s2 = M.sizingFacts({entry: 100, stop: 90, lotSize: 65, budget, server});
  assert.equal(s2.fits, 1); assert.equal(s2.byCash, 43); assert.equal(s2.binding, 'capital'); assert.equal(s2.text, server.text);
  const zero = M.sizingFacts({entry: 100, stop: 90, lotSize: 65, budget, server: {...server, fit: 'DOES_NOT_FIT', lots_that_fit: 0, lots_that_fit_by_risk: 0, binding: ['risk'], text: null}});
  assert.match(zero.text, /^Lots that fit: 0 .*binding: risk\. Less than one lot fits.*never tightened/);
  const un = M.sizingFacts({entry: 100, stop: 90, lotSize: 65, budget, server: {fit: 'UNAVAILABLE', lots_that_fit: null, lots_that_fit_by_risk: null, lots_that_fit_by_capital: 1,
    at_most: {by: 'risk (1R before the daily budget)', lots: 9}, unavailable: {risk: 'daily budget UNAVAILABLE: no stop set on X'}, text: null}});
  assert.match(un.text, /UNAVAILABLE \(risk: daily budget UNAVAILABLE: no stop set on X\)\. At most 9 by risk/);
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
  assert.equal(a.premium.chase, true); assert.ok(a.flags.includes('CHASE'));     // 112 is 12% above 100 > limit 10
  assert.match(a.sub, /now 112\.00 \(\+12\.0%\) · 4 s/);
  assert.equal(b.premium.chase, false); assert.ok(!b.flags.includes('CHASE'));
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
  assert.ok(facts.some(t => /trade 4 today/.test(t)));
  assert.ok(facts.some(t => /last loss closed 7 min ago/.test(t)));
  const m = monitor(); m.active[0].tradingsymbol = 'NIFTY26O1325100PE';
  const s2 = src({monitor: m});
  const ideaFacts = M.disciplineFacts(M.buildDesk(s2, {now: NOW}).byKey.get('q:A'), s2, NOW);
  assert.ok(ideaFacts.some(t => /opposite direction, same underlying/.test(t)));
});

test('T-389.3: ideas-view.js uses the shared formatters (one implementation) and they behave as before', () => {
  const view = fs.readFileSync(path.join(dash, 'ideas-view.js'), 'utf8');
  assert.match(view, /= window\.MIA_FMT;/);
  for (const name of ['const money =', 'const stamp =', 'const kiteName =', 'const leftText =', 'const queueKind =']) assert.ok(!view.includes(name), name);
  const html = fs.readFileSync(path.join(dash, 'index.html'), 'utf8');
  assert.ok(html.indexOf('/desk-format.js') > 0 && html.indexOf('/desk-format.js') < html.indexOf('/ideas-view.js'));
  assert.equal(F.signedMoney(-693.4), '−₹693'); assert.equal(F.price(182.4), '182.40'); assert.equal(F.kiteExpiry('2026-10-13'), '13th Oct');
  assert.equal(F.queueKind({payload: {event_type: 'TARGET_1_HIT'}}), 'lifecycle'); assert.equal(F.queueKind({category: 'INDEX_PLAN', payload: {}}), 'watch');
  assert.equal(F.gateVerdict({verdict: 'PASS', checks: [{status: 'PASS'}, {status: 'UNAVAILABLE'}]}).text, 'UNAVAILABLE');
});
