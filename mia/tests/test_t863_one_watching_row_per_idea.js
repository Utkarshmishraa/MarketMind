// T-863 (live 16 Oct: ADANIENT OCT 2650 PE and ABB OCT 6900 CE twice under Watching, 'E 0.00 · SL 0.00'): an
// APPROACHING idea has one Watching row, and shows the level it is approaching, never a 0.00 entry or stop. SIMULATED.
const assert = require('node:assert/strict');
const path = require('node:path');
const {test} = require('node:test');
const M = require(path.join(__dirname, '../orchestrator/dashboard/desk-model.js'));

const NOW = Date.parse('2026-10-16T08:30:00Z');   // Fri 16 Oct 2026 14:00 IST (SIMULATED clock)
const AT = '2026-10-16T08:25:00Z';
const schedule = {segments: {FO: {continuous: ['09:15', '15:40']}, INDEX: {continuous: ['09:15', '15:15']}, CM_CAS: {continuous: ['09:15', '15:15']}}, verified: true, new_alerts_allowed: true};
const contract = {tradingsymbol: 'ADANIENT26OCT2650PE', option_type: 'PE', lot_size: 300, underlying: 'ADANIENT', strike: 2650, instrument_token: 77, expiry: '2026-10-27'};
const detail = {level: 2670, spot: 2683.6, distance_atr: 0.16, volume_ratio: 1.2};
const notice = {event_id: 'e-ap', status: 'PENDING_APPROVAL', category: 'OPTION_IDEA', segment: 'FNO', title: 'APPROACHING', event_at: AT, message: 'SIMULATED',
  payload: {symbol: 'ADANIENT', event_type: 'APPROACHING', price: 2683.6, idea_id: 'i1', contract, detail}, risk_gate: {verdict: 'N/A', checks: []}};
const idea = {idea_id: 'i1', symbol: 'ADANIENT', kind: 'OPTION', side: 'BUY', status: 'APPROACHING', entry: 0, stop: 0, targets: [], contract,
  opened_session: '2026-10-16', events: [{type: 'APPROACHING', at: AT, price: 2683.6, detail}]};
const src = items => ({ideas: [idea], monitor: {version: 'v1', config: {poll_seconds: 15}, active: [], waiting: [], queue: {items, blocked: [], held: [], watch: []}, alerts: [],
  alerts_policy: {enabled: true, queue_visible_max: 7}, closed_today: {count: 0, items: []}},
  session: {mode: 'LIVE', label: 'In session', calendar_verified: true, closes_in_seconds: 5 * 3600, schedule},
  limits: {idea_gate: {mode: 'enforce', min_override_chars: 10, non_overridable_checks: ['fo_ban'], not_approvable_events: ['APPROACHING']}}});
const watching = desk => desk.rows.filter(r => r.lane === 'entrywait' && r.ideaId === 'i1');   // T-1348: Waiting for entry, in the Ideas list

test('an APPROACHING notice and its idea give ONE Watching row, with the trigger level and no 0.00', () => {
  const rows = watching(M.buildDesk(src([notice]), {now: NOW}));
  assert.equal(rows.length, 1);                                     // old code: the q: notice row AND an appr: row
  assert.equal(rows[0].key, 'q:e-ap');                              // the live event (its alerts attach to it) stays
  assert.match(rows[0].lvl, /trigger 2,670\.00 · spot 2,683\.60 · 0\.16 ATR away · entry not set yet/);
  assert.doesNotMatch(`${rows[0].lvl} ${rows[0].metric}`, /(^|[^\d,.])0\.00|E 0\.00|SL 0\.00/);
});

test('without the notice (lapsed), the idea row shows the trigger, not E 0.00', () => {
  const rows = watching(M.buildDesk(src([]), {now: NOW}));
  assert.equal(rows.length, 1);
  assert.equal(rows[0].key, 'appr:i1');
  assert.equal(rows[0].metric, 'trigger 2,670.00');                 // old code: '0.00'
  assert.match(rows[0].lvl, /trigger 2,670\.00/);
});
