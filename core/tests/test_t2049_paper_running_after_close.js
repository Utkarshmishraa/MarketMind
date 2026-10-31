// T-2049: after the close, a backtest-held idea that ENTERED and is still tracked on paper stays on the Desk under
// Watch only with the plain state "Running on paper, tracked to the next session" (server: monitor.held_rows stamps
// after_close; desk_action words it): never a card to approve and never under Finished. SIMULATED fixtures, fixed clock.
const assert = require('node:assert/strict');
const path = require('node:path');
const {test} = require('node:test');
const M = require(path.join(__dirname, '../web/lib/desk-logic/desk-model.js'));

const NOW = Date.parse('2026-10-29T13:30:00Z');   // Thu 29 Oct 2026 19:00 IST, after the close (SIMULATED clock)
const schedule = {segments: {FO: {continuous: ['09:15', '15:30']}, INDEX: {continuous: ['09:15', '15:30']}}, verified: true, new_alerts_allowed: true};
const contract = {tradingsymbol: 'SIMX26NOV107CE', option_type: 'CE', lot_size: 100, underlying: 'SIMX', strike: 107, instrument_token: 7107, expiry: '2026-11-24'};
const TEXT = 'Running on paper, tracked to the next session';
const held = (id, over = {}) => ({event_id: id, status: 'HELD_BACKTEST', category: 'OPTION_IDEA', segment: 'FNO', title: `SIM ${id}`, event_at: '2026-10-29T11:05:00+05:30',
  payload: {symbol: 'SIMX', event_type: 'NEW_IDEA', price: 10, idea_id: `i-${id}`, contract, detail: {stop: 8, targets: [12]}},
  risk_gate: {verdict: 'PASS', checks: []}, desk_action: 'WATCH', watch_reason: TEXT, after_close: {state: 'PAPER_RUNNING', text: TEXT}, ...over});
const idea = id => ({idea_id: `i-${id}`, status: 'ACTIVE', kind: 'OPTION', symbol: 'SIMX', entry: 10, entry_at: '2026-10-29T11:05:00+05:30', contract,
  events: [{type: 'NEW_IDEA', at: '2026-10-29T11:05:00+05:30'}], approval: {inbox_status: 'HELD_BACKTEST', approved: false, link_state: null}});
const src = queue => ({session: {mode: 'LIVE', calendar_verified: true, schedule}, limits: {}, budget: {}, ideas: [idea('P1')],
  monitor: {version: 'v1', view: 'desk', config: {}, alerts_policy: {enabled: false}, active: [], waiting: [], alerts: [],
    queue: {items: [], blocked: [], hard_to_exit: [], held: [], watch: [], ...queue}}});

test('T-2049 an entered held idea after the close: Watch only, Running on paper, never approvable or Finished', () => {
  const d = M.buildDesk(src({held: [held('P1')]}), {now: NOW});
  const row = d.byKey.get('q:P1');
  assert.ok(row, 'the card stays listed after the close');
  assert.deepEqual(row.chip, {text: 'RUNNING ON PAPER', tone: 'info'}, 'old code: BACKTEST SAYS THIS LOSES');
  assert.equal(row.approval.mode, 'none');
  assert.match(row.approval.reason, /Running on paper, tracked to the next session\.$/);
  const lane = id => d.lanes.find(l => l.id === id);
  assert.deepEqual(lane('watch').rows.map(r => r.key), ['q:P1']);
  assert.ok(!lane('decide').rows.length && !lane('done').rows.some(r => r.ideaId === 'i-P1'), 'not Ready to take, not Finished');
});
