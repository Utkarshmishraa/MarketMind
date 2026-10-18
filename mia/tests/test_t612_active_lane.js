// T-612.3 / T-612.4 / T-612.2 / T-612.7 (user decisions 9 Oct ~20:05: Q1 the desk = ideas + alerts at every stage; Q2 open
// positions show while open, idea-linked as the idea's Active stage AND personal ones tracked live with their alerts; Q3 no
// P&L or trade bookkeeping on the desk; Q4 closed trades leave the desk; Q8 unapproved tracked ideas = paper results in
// Ended today, silent; D-05 / T-592 fired ideas stay listed in time order with label, time and reason).
// SAFETY (expert review 1.3): the CRITICAL banner, the tab-title count and the alarm were built from the My-trades lane.
// The CRITICAL set must not depend on a lane: a stop alert on a PERSONAL open position (and on a position that has just
// closed, or one the desk does not list) still counts until acknowledged. SIMULATED fixtures only.
const assert = require('node:assert/strict');
const path = require('node:path');
const {test} = require('node:test');
const M = require(path.join(__dirname, '../orchestrator/dashboard/desk-model.js'));

const NOW = Date.parse('2026-10-13T08:30:00Z');   // Tue 13 Oct 2026 14:00 IST (SIMULATED clock)
const iso = minAgo => new Date(NOW - minAgo * 60000).toISOString();
const schedule = {segments: {FO: {continuous: ['09:15', '15:40']}, INDEX: {continuous: ['09:15', '15:15']}}, verified: true, new_alerts_allowed: true};
const contract = sym => ({tradingsymbol: sym, option_type: 'CE', lot_size: 65, underlying: 'NIFTY', strike: 25100, instrument_token: 9100, expiry: '2026-10-27'});
const pos = (key, over = {}) => ({key, position_id: key, name: `SIM ${key}`, tradingsymbol: `NIFTY26O13${key}CE`, exchange: 'NFO', kind: 'OPTION', side: 'BUY', quantity: 65, lots: 1, lot_size: 65,
  avg_price: 100, ltp: 110, pnl: 650, stop: 90, current_stop: 90, targets: [130], r_multiple_now: 1, opened_at: iso(60), quote_age_seconds: 3, quote_stale: false, verdict: {action: 'HOLD'}, alerts: [], source: 'PERSONAL', ...over});
const linked = pos('25500', {source: 'MIA_IDEA', link: {link_id: 'L9', idea_id: 'i-L', entered_at: iso(58)}, idea: {idea_id: 'i-L', name: 'SIM 25500 CE', entry: 100, stop: 80, targets: [130]}});
const personal = pos('25150');
const closedA = {key: 'x1', name: 'SIM CLOSED A', tradingsymbol: 'NIFTY26O1325200CE', closed_at: iso(30), avg_price: 120, exit_price: 101.5, pnl: -1200};
const closedB = {key: 'x2', name: 'SIM CLOSED B', tradingsymbol: 'NIFTY26O1325300CE', closed_at: iso(20), avg_price: 100, exit_price: 104, pnl: 260};
const alert = (id, type, tier, over = {}) => ({event_id: id, event_at: iso(2), event_type: type, tier, category: 'PERSONAL_TRADE', ...over});
const hist = (id, status, firedMinAgo, decidedMinAgo, note, ideaId) => ({event_id: id, status, category: 'OPTION_IDEA', segment: 'FNO', title: `SIM ${id}`, event_at: iso(firedMinAgo), decided_at: iso(decidedMinAgo),
  decision_note: note, payload: {event_type: 'NEW_IDEA', idea_id: ideaId || `i-${id}`, price: 100, contract: contract(`NIFTY26OCT${id}CE`), detail: {stop: 80, targets: [130]}}});
const src = (over = {}) => ({session: {mode: 'LIVE', calendar_verified: true, schedule}, limits: {}, budget: {one_r: 6000},
  monitor: {version: 'v1', config: {}, alerts_policy: {enabled: false}, active: [linked, personal], waiting: [], queue: {items: [], blocked: [], held: [], watch: []},
    alerts: [alert('stop-personal', 'STOP_HIT', 'critical', {position_id: '25150', tradingsymbol: 'NIFTY26O1325150CE', price: 89.5}),
      alert('t1-linked', 'TARGET_1_HIT', 'action', {position_id: '25500', tradingsymbol: 'NIFTY26O1325500CE'})],
    closed_today: {items: [closedA, closedB], day: {realised: -940, unrealised: 1300}}},
  history: [hist('H2', 'REJECTED', 90, 85, 'rejected: too far from the level'), hist('H1', 'LAPSED', 120, 90, 'lapsed: lapsed: approval window passed'), hist('H3', 'LAPSED', 45, 15, 'lapsed: end of window', 'i-paper')],
  ideas: [{idea_id: 'i-paper', status: 'CLOSED', symbol: 'NIFTY', entry: 100, stop: 80, targets: [130], contract: contract('NIFTY26OCTH3CE'),
    events: [{type: 'NEW_IDEA', at: iso(45)}, {type: 'TARGET_1_HIT', at: iso(5)}], approval: {inbox_status: 'LAPSED', approved: false, link_state: null}}],
  ...over});
const lane = (d, id) => d.lanes.find(l => l.id === id);

test('Active = every OPEN position: the idea-linked one and the personal one, tracked live; no closed row, no fold, no P&L figure', () => {
  const d = M.buildDesk(src(), {now: NOW});
  assert.deepEqual(lane(d, 'active').rows.map(r => r.key).sort(), ['pos:25150', 'pos:25500']);
  assert.equal(d.rows.some(r => r.kind === 'closed' || r.kind === 'closedGroup'), false, 'Q4: no closed trade on the desk');
  const p = d.byKey.get('pos:25150'), l = d.byKey.get('pos:25500');
  assert.match(p.sub, /^personal · /); assert.match(l.sub, /^MIA idea · /);
  for (const r of [p, l]) { assert.doesNotMatch(r.metric, /₹/, 'Q3: the row metric is not a P&L figure'); assert.equal(r.metric, '+1.00 R'); }
  assert.equal(p.chip.text, 'STOP REACHED', 'the personal position carries its stop alert');
  assert.equal(l.chip.text, 'T1 HIT', 'the linked position carries its target alert');
});

test('T-737 every Desk idea lane shows its source trigger or lifecycle timestamp separately from approval/open time', () => {
  const s = src();
  const fired = {idea_id: 'i-L', status: 'ACTIVE', entry_at: iso(55), events: [{type: 'NEW_IDEA', at: iso(60)}, {type: 'STOP_HIT', at: iso(2)}]};
  const waiting = {idea_id: 'i-wait', status: 'ACTIVE', name: 'SIM WAIT CE', entry_at: iso(55), events: [{type: 'ACTIVATED', at: iso(60)}], contract: contract('NIFTY26O1325300CE'), entry: 100, stop: 80};
  s.ideas = [fired, waiting,
    {idea_id: 'i-approach', status: 'APPROACHING', symbol: 'SBILIFE', events: [{type: 'APPROACHING', at: iso(12)}]},
    {idea_id: 'i-watch', status: 'WATCHLIST', symbol: 'DABUR', events: [{type: 'IDEA', at: iso(90)}, {type: 'WATCHLIST', at: iso(25)}]}];
  s.monitor.waiting = [{key: 'wait1', idea_id: 'i-wait', tradingsymbol: 'NIFTY26O1325300CE', approved_at: iso(20), lapse_at: iso(-30)}];
  const d = M.buildDesk(s, {now: NOW});
  assert.match(d.byKey.get('pos:25500').sub, /triggered 13:00 IST · 1 lot · opened 13:00/);
  assert.match(d.byKey.get('wait:wait1').sub, /triggered 13:00 IST · approved 13:40/);
  const watch = lane(d, 'watching').rows;
  assert.match(watch.find(r => r.ideaId === 'i-approach').sub, /APPROACHING · approaching since 13:48 IST/);
  assert.match(watch.find(r => r.ideaId === 'i-watch').sub, /WATCHLIST · watching since 13:35 IST/);
  assert.doesNotMatch(watch.find(r => r.ideaId === 'i-watch').sub, /triggered 12:30/);
  s.monitor.active = [pos('MISSING_TIME', {source: 'MIA_IDEA', link: {idea_id: 'i-missing-time'}, idea: {idea_id: 'i-missing-time', status: 'ACTIVE', events: [{type: 'IDEA', at: iso(90)}]}})];
  assert.match(M.buildDesk(s, {now: NOW}).byKey.get('pos:MISSING_TIME').sub, /triggered time unavailable/,
    'an active idea with no firing timestamp must stay explicitly unknown, not borrow its trigger-level time');
});

test('SAFETY: a stop alert on a PERSONAL open position is CRITICAL: banner entry, tab-title count, selected on load', () => {
  const d = M.buildDesk(src(), {now: NOW});
  assert.deepEqual(d.critical.map(c => [c.key, c.group.latest.event_id]), [['pos:25150', 'stop-personal']]);
  assert.deepEqual(d.criticalRows.map(r => r.key), ['pos:25150']);
  assert.equal(M.composeTitle(d.critical.length, null).title, '(1) Orchestrator desk');
  assert.equal(M.defaultSelection(d), 'pos:25150');
  assert.equal(d.tabs.optbuy.alerts >= 2, true, 'the tab badge counts both positions with open alerts');
  const acked = M.buildDesk(src(), {now: NOW, isAcked: g => g.id === 'stop-personal'});
  assert.equal(acked.critical.length, 0, 'acknowledged: off the banner and the title');
});

test('SAFETY (fails closed): a CRITICAL alert whose position closed, or that matches no desk row, still counts until acknowledged', () => {
  const s = src();
  s.monitor.alerts.push(alert('stop-closed', 'STOP_HIT', 'critical', {tradingsymbol: closedA.tradingsymbol}), alert('stop-unknown', 'STOP_HIT', 'critical', {position_id: 'nope', tradingsymbol: 'NIFTY26O13UNKNOWNCE'}));
  const d = M.buildDesk(s, {now: NOW});
  const keys = d.critical.map(c => c.group.latest.event_id).sort();
  assert.deepEqual(keys, ['stop-closed', 'stop-personal', 'stop-unknown']);
  assert.ok(d.critical.find(c => c.group.latest.event_id === 'stop-closed').closed, 'the closed leg is named for the banner');
  assert.equal(d.critical.find(c => c.group.latest.event_id === 'stop-unknown').row, null);
  assert.equal(M.composeTitle(d.critical.length, null).title, '(3) Orchestrator desk');
  // independent of the lane: whatever lane a row is put in, its CRITICAL group counts
  const moved = M.buildDesk(s, {now: NOW});
  moved.rows.forEach(r => { if (r.kind === 'position') r.lane = 'somewhere-else'; });
  assert.equal(moved.critical.length, 3, 'the set was built from the groups, not from a lane');
});

test('Ended today: one row per idea, in the time order it FIRST fired (stable across polls), label + time + reason; paper result rides along, silent', () => {
  const d = M.buildDesk(src(), {now: NOW});
  const ended = lane(d, 'ended').rows;
  assert.deepEqual(ended.map(r => r.key), ['end:i-H1', 'end:i-H2', 'end:i-paper'], 'oldest fired first (12:00, 12:30, 13:15)');
  assert.equal(ended[0].sub, 'LAPSED 12:30 · triggered 12:00 IST · approval window passed', 'trigger time is distinct from the decision time');
  assert.equal(ended[1].sub, 'REJECTED 12:35 · triggered 12:30 IST · too far from the level');
  assert.match(ended[2].sub, /^LAPSED 13:45 · triggered 13:15 IST · end of window · paper: T1 ✓ 13:55$/);
  assert.deepEqual(ended[2].flags, ['PAPER']);
  assert.ok(ended.every(r => r.tier === 'info' && !r.alerts.length && !/₹/.test(r.metric)), 'silent, no P&L');
  assert.equal(lane(d, 'active').rows.some(r => r.ideaId === 'i-paper'), false, 'Q8: never Active');
  assert.equal(lane(d, 'ended').title, 'Ended');
  assert.equal(lane(d, 'ended').summary, '2 lapsed · 1 rejected');   // owner 19 Oct: counts on the results line
  for (let i = 0; i < 3; i += 1) {   // a poll that returns the history in another order never reorders the lane
    const s = src(); s.history = s.history.slice().reverse();
    assert.deepEqual(lane(M.buildDesk(s, {now: NOW + i * 15000}), 'ended').rows.map(r => r.key), ['end:i-H1', 'end:i-H2', 'end:i-paper']);
  }
  const steps = M.caseSteps(ended[2], src(), {now: NOW});
  assert.equal(steps[0].title, 'Ended');
  assert.deepEqual(steps[0].headline.map(h => h.k), ['Ended', 'Reason', 'Paper', 'First fired']);
  assert.equal(steps.every(s2 => !s2.actions.some(a => ['approve', 'reject', 'override'].includes(a.id))), true, 'read-only');
});

test('an idea still to approve, waiting or open is never in Ended today', () => {
  const s = src();
  s.history.push(hist('H9', 'APPROVED', 30, 28, '', 'i-L'));   // approved and now open as the linked position
  const d = M.buildDesk(s, {now: NOW});
  assert.equal(lane(d, 'ended').rows.some(r => r.ideaId === 'i-L'), false);
});

test('Tracker down: Active says UNKNOWN, never "no positions"; the strip carries no P&L figure (Q3)', () => {
  const d = M.buildDesk({...src(), monitor: {...src().monitor, active: null, active_reason: 'tracker timeout'}}, {now: NOW});
  assert.match(lane(d, 'active').empty, /^Positions UNKNOWN: Trade Tracker unavailable \(tracker timeout\)/);
  const f = M.riskDayFacts({daily_budget: 18000, daily_limit_r: 3, one_r: 6000, realised_net: -1411, open_risk: 1724.28, used: 3135.15, remaining: 14864.85, used_pct: 17.4, unavailable: {}});
  // T-882: no daily budget or R on the strip (no personal rules); open risk at the stops in rupees
  assert.equal(f.strip, 'Open risk ₹1,724.28');
  assert.doesNotMatch(f.strip, /budget|\bR\b|%/);
  assert.doesNotMatch(f.strip + f.text, /−₹1,411|Net /, 'no realised P&L figure on the desk');
});

test('stage strip counts: per tab; Watch = Watching lane + watch-stage cards (one per idea); Trigger = cards with the trigger set', () => {
  const s = src({plan: {as_of: iso(300), backdrop: {indices: {NIFTY: {spot: 25184}}}, checklist: []}});
  s.monitor.waiting = [{key: 'w1', link_id: 'L1', idea_id: 'i-w1', tradingsymbol: 'NIFTY26OCT25300CE', approved_at: iso(20), lapse_at: iso(-30), idea: {name: 'SIM', entry: 90, stop: 70, contract: contract('NIFTY26OCT25300CE')}}];
  const d = M.buildDesk(s, {now: NOW, tab: 'optbuy'});
  const cards = [{key: 'wl:a', idea_id: 'i-a', stage: 'PENDING', contract: 'SIM NIFTY OCT 25100 CE', side: 'CE'}, {key: 'wl:b', idea_id: 'i-b', stage: 'APPROACHING', contract: 'SIM NIFTY OCT 25200 CE', side: 'CE'},
    {key: 'plan:CE', idea_id: null, stage: 'PLAN'}, {key: 'wl:s', idea_id: null, stage: 'PENDING', segment: 'STOCK', symbol: 'SIMTCS'}];
  const c = Object.fromEntries(M.stageCounts(d, cards, 'optbuy').map(x => [x.id, x.count]));
  assert.deepEqual(c, {watch: 1 + 2, trigger: 1, approve: 0, waiting: 1, active: 2, ended: 3});
  const eq = Object.fromEntries(M.stageCounts(M.buildDesk(s, {now: NOW, tab: 'equity'}), cards, 'equity').map(x => [x.id, x.count]));
  assert.equal(eq.trigger, 1, 'the stock card counts on Equity only');
  assert.equal(eq.active, 0);
});
