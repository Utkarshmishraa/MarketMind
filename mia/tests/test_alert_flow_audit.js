// Alert-flow audit 9 Oct 2026 (docs/reviews/2026-10/alert-flow-audit-2026-10-09.md): nothing the user should see or hear
// is hidden by our own presentation code. SIMULATED fixtures only (never market, account or approval evidence).
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {test} = require('node:test');
const dash = path.join(__dirname, '../orchestrator/dashboard');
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
  const s = src([item('A2', 'APPROACHING'), item('N1', 'IDEA', {risk_gate: {verdict: 'PASS', checks: []}})]);
  s.limits = {idea_gate: {mode: 'enforce'}};   // older payload: no not_approvable_events -> APPROACHING by default
  const desk = M.buildDesk(s, {now: NOW});
  assert.equal(desk.byKey.get('q:A2').approvable, false);
  assert.equal(desk.byKey.get('q:N1').chip.text, 'DECIDE');
  assert.equal(desk.byKey.get('q:N1').approvable, true);
});

test('a second CRITICAL event whose siren was coalesced still gets its own repeats', () => {
  const eff = {severity: 'critical', sound: 'siren', repeat: {every_s: 20, times: 3}};
  const coalesced = fx.armRepeats({plays: 0, nextRepeat: 0}, eff, false, 1000);
  assert.equal(coalesced.plays, 1);                          // old code: plays 0 -> the repeat loop never started
  assert.equal(coalesced.nextRepeat, 1000 + 20000);
  const played = fx.armRepeats({plays: 0, nextRepeat: 0}, eff, true, 1000);
  assert.deepEqual([played.plays, played.nextRepeat], [1, 21000]);
  const soft = fx.armRepeats({plays: 0, nextRepeat: 0}, {severity: 'good', sound: 'coins', repeat: null}, false, 1000);
  assert.deepEqual([soft.plays, soft.nextRepeat], [0, 0]);   // a non-critical sound that did not play is not re-armed
  // the two-STOP case end to end on the pure parts: the first siren opens the window, the second is coalesced away ...
  const s = {};
  assert.equal(fx.coalesce(s, 0, 'siren'), true);
  assert.equal(fx.coalesce(s, 2000, 'siren'), false);
  // ... and ingest now arms its repeats instead of dropping it (wiring)
  const src = fs.readFileSync(path.join(dash, 'alerts-fx.js'), 'utf8');
  assert.match(src, /else if \(eff\.sound\) armRepeats\(rec, eff, maybePlay\(eff\), now\);/);
});

test('alerts-fx flashes reach desk v2 rows: held positions (data-pos) and the approve-lane row of a notice', () => {
  const fxSrc = fs.readFileSync(path.join(dash, 'alerts-fx.js'), 'utf8');
  const v2 = fs.readFileSync(path.join(dash, 'desk-v2.js'), 'utf8');
  assert.match(fxSrc, /\.dv-row\[data-pos="\$\{esc\(eff\.positionId\)\}"\]/);
  assert.match(fxSrc, /\.dv-row\[data-key="q:\$\{esc\(eff\.eventId\)\}"\]/);
  assert.match(v2, /n\.dataset\.pos = row\.positionId/);
});

test('two flags never cut the row status chip (BLOCKED / HELD / DECIDE stays visible)', () => {
  const v2 = fs.readFileSync(path.join(dash, 'desk-v2.js'), 'utf8');
  const start = v2.indexOf('const chips = [...(row.flags');
  const block = v2.slice(start, v2.indexOf('const chipSig', start));
  // run the exact chip code on a row with two flags and a BLOCKED chip
  const run = new Function('row', 'CHIP_TONE', `${block}; return chips;`);
  const tone = f => (f === 'CHASE' || /EXIT|EXPIRES/.test(f) ? 'act' : 'info');
  const chips = run({flags: ['CHASE', 'EXPIRES TODAY'], chip: {text: 'BLOCKED', tone: 'crit'}}, tone);
  assert.equal(chips.length, 2);
  assert.deepEqual(chips.map(c => c[0]), ['CHASE', 'BLOCKED']);
  assert.deepEqual(run({flags: [], chip: {text: 'HELD', tone: 'act'}, snoozed: true}, tone).map(c => c[0]), ['HELD', 'SNOOZED']);   // unchanged when it fits
});

test('contract refusals are named on the desk silenced line', () => {
  const line = M.silencedLine({by_segment: {FNO: {shown: 3, silenced: 1, by_reason: {contract_expired: 1}}}}, 'FNO', {});
  assert.match(line[0].text, /1 contract already expired/);
});

test('entries kept out of the inbox are listed one by one with their rule, per segment, with the remainder counted', () => {
  const silenced = {total: 3, items: [
    {event_id: 'e1', type: 'NEW_IDEA', segment: 'STOCK', at: '2026-10-13T09:45:00+05:30', reason: 'min_score', label: 'INOXWIND'},
    {event_id: 'e2', type: 'IDEA', segment: 'FNO', at: '2026-10-13T09:50:00+05:30', reason: 'duplicate_option', label: 'AXISBANK OCT 1230 CE'}]};
  const all = M.keptForReview(silenced, 'ALL');
  assert.equal(all.rows.length, 2);
  assert.equal(all.more, 1);
  assert.match(all.rows[0].text, /09:45 · New Idea · INOXWIND — score below the minimum/i);
  assert.deepEqual(M.keptForReview(silenced, 'FNO').rows.map(r => r.key), ['e2']);
  assert.deepEqual(M.keptForReview(null, 'ALL'), {rows: [], more: 0});
  // T-1348: the header day line's why? lists them for every segment (desk tabs are gone)
  const model = fs.readFileSync(path.join(dash, 'desk-model.js'), 'utf8');
  assert.match(model, /kept: keptForReview\(monitor\?\.silenced, 'ALL'\)/);
});
