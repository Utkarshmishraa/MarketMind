// Alert-flow audit 9 Oct 2026 (docs/reviews/2026-10/alert-flow-audit-2026-10-09.md): nothing the user should see or hear
// is hidden by our own presentation code. SIMULATED fixtures only (never market, account or approval evidence).
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {test} = require('node:test');
const dash = path.join(__dirname, '../web/lib/desk-logic');
const M = require(path.join(dash, 'desk-model.js'));
const fx = require(path.join(dash, 'alerts-fx.js'));

const NOW = Date.parse('2026-10-13T04:30:00Z');   // Tue 13 Oct 2026 10:00 IST (SIMULATED clock)
const iso = minAgo => new Date(NOW - minAgo * 60000).toISOString();
const schedule = {segments: {FO: {continuous: ['09:15', '15:40']}, INDEX: {continuous: ['09:15', '15:15']}, CM_CAS: {continuous: ['09:15', '15:15']}}, verified: true, new_alerts_allowed: true};
const contract = sym => ({tradingsymbol: sym, option_type: 'CE', lot_size: 65, underlying: 'AXISBANK', strike: 1230, instrument_token: 9100, display_name: `${sym} SIM`, expiry: '2026-10-27'});
const item = (id, eventType, over = {}) => ({event_id: id, status: 'PENDING_APPROVAL', category: 'OPTION_IDEA', segment: 'FNO', title: id, event_at: iso(2), message: 'SIMULATED',
  payload: {symbol: 'AXISBANK', event_type: eventType, price: 1220, idea_id: `i-${id}`, contract: contract(`AXISBANK26OCT${id}CE`), detail: {level: 1225, spot: 1220}},
  risk_gate: {verdict: 'N/A', checks: []}, ...over});
const src = queueItems => ({monitor: {version: 'v1', config: {poll_seconds: 15}, active: [], waiting: [], queue: {items: queueItems, blocked: [], held: [], watch: []}, alerts: [],
  alerts_policy: {enabled: true, queue_visible_max: 7}, closed_today: {count: 0, items: []}},
  session: {mode: 'LIVE', label: 'In session', calendar_verified: true, closes_in_seconds: 5 * 3600, schedule},
  limits: {idea_gate: {mode: 'enforce', min_override_chars: 10, non_overridable_checks: ['fo_ban'], not_approvable_events: ['APPROACHING']}}});

test('an APPROACHING notice is shown as a notice, never as DECIDE with an Approve button (server answers 409)', () => {
  const desk = M.buildDesk(src([item('A1', 'APPROACHING', {approval: {state: 'REFUSED', never: ['APPROACHING is a notice, not an entry: it cannot be approved']}})]), {now: NOW});
  const row = desk.byKey.get('q:A1');
  assert.ok(row, 'the notice stays listed (never hidden)');
  assert.equal(row.chip.text, 'APPROACHING');
  assert.equal(row.approvable, false);
  assert.equal(row.approval.mode, 'none');
  assert.notEqual(row.tier, 'decide');
  assert.equal(row.lane, 'entrywait', 'T-520 / T-1348: a notice is a waiting-for-entry card in the Ideas list (still listed)');
  assert.equal(desk.lanes.find(l => l.id === 'decide').rows.filter(r => r.lane === 'approve').length, 0, 'T-520: only decidable ideas are To decide');
});

test('the notice rule follows the server even without the limits list, and a real entry is still DECIDE', () => {
  const s = src([item('A2', 'APPROACHING'), item('N1', 'IDEA', {risk_gate: {verdict: 'PASS', checks: []}, desk_action: 'TAKE'})]);
  s.limits = {idea_gate: {mode: 'enforce'}};   // older payload: no not_approvable_events -> APPROACHING by default
  const desk = M.buildDesk(s, {now: NOW});
  assert.equal(desk.byKey.get('q:A2').approvable, false);
  assert.equal(desk.byKey.get('q:N1').chip.text, 'READY TO TAKE');   // T-2111: the server's TAKE verdict
  assert.equal(desk.byKey.get('q:N1').approvable, true);
});

