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
const M = require(path.join(__dirname, '../web/lib/desk-logic/desk-model.js'));
// T-2507 B2: the Desk shows no open trade (Trades owns them); the shared row model still lists them for the Charts rail
const R = require(path.join(__dirname, '../web/lib/desk-logic/desk-rows.js'));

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
// T-1348: the sections are My trades, ONE Ideas list and the footer; a phase (waiting, approve, entrywait, ended) is the
// row's own lane inside the Ideas list, so this helper reads a phase from the section that holds it
const lane = (d, id) => {
  const sec = d.lanes.find(l => l.id === (M.SECTION_OF[id] || (d.lanes.some(x => x.id === id) ? id : 'watch')));   // T-2111: other phases are Watch only
  return sec && sec.id === id ? sec : {...sec, id, rows: sec.rows.filter(r => r.lane === id)};
};

test('My trades (Charts rail only) = every OPEN position, idea-linked and personal; the Desk lists none; no P&L figure', () => {
  const r = R.buildDesk(src(), {now: NOW});
  assert.deepEqual(lane(r, 'active').rows.map(x => x.key).sort(), ['pos:25150', 'pos:25500']);
  const p = r.byKey.get('pos:25150'), l = r.byKey.get('pos:25500');
  assert.match(p.line2, / · personal · 1 lot$/); assert.match(l.line2, / · idea · 1 lot$/);
  for (const x of [p, l]) assert.doesNotMatch(x.line2, /₹/, 'Q3: no P&L figure');
  assert.deepEqual(p.alerts.map(g => g.latest.event_id), ['stop-personal'], 'the personal position carries its stop alert');
  const d = M.buildDesk(src(), {now: NOW});
  assert.equal(d.rows.some(x => x.kind === 'position' || x.kind === 'closed' || x.kind === 'closedGroup'), false, 'no trade on the Desk');
  assert.deepEqual(d.lanes.map(x => x.id), ['decide', 'watch', 'done']);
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
  assert.match(d.byKey.get('wait:wait1').sub, /triggered 13:00 IST · monitoring since 13:40/);
  const watch = lane(d, 'entrywait').rows;   // T-1348: paper watch ideas wait for their entry in the Ideas list
  assert.match(watch.find(r => r.ideaId === 'i-approach').sub, /APPROACHING · approaching since 13:48 IST/);
  assert.match(watch.find(r => r.ideaId === 'i-watch').sub, /WATCHLIST · watching since 13:35 IST/);
  assert.doesNotMatch(watch.find(r => r.ideaId === 'i-watch').sub, /triggered 12:30/);
});

test('an idea still to approve, waiting or open is never in Ended today', () => {
  const s = src();
  s.history.push(hist('H9', 'APPROVED', 30, 28, '', 'i-L'));   // approved and now open as the linked position
  const d = M.buildDesk(s, {now: NOW});
  assert.equal(lane(d, 'ended').rows.some(r => r.ideaId === 'i-L'), false);
});

