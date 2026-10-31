// T-872 / T-870: every Desk idea row carries its family's rule basis and measured edge (GET /family-evidence shape,
// ideas/family_evidence.py). SIMULATED rows and study numbers only; display only, never a gate (D-006).
const assert = require('node:assert/strict');
const path = require('node:path');
const {test} = require('node:test');
const M = require(path.join(__dirname, '../web/lib/desk-logic/desk-model.js'));

const NOW = Date.parse('2026-10-16T11:30:00+05:30');
const iso = minAgo => new Date(NOW - minAgo * 60000).toISOString();
const schedule = {segments: {FO: {continuous: ['09:15', '15:30']}, INDEX: {continuous: ['09:15', '15:30']}, CM_CAS: {continuous: ['09:15', '15:15']}}, verified: true, new_alerts_allowed: true};
const session = {mode: 'LIVE', label: 'In session', calendar_verified: true, closes_in_seconds: 4 * 3600, schedule};
const contract = (sym, underlying) => ({tradingsymbol: sym, option_type: 'CE', lot_size: 65, underlying, strike: 900, instrument_token: 91, expiry: '2026-10-27'});
const qItem = (id, underlying, over = {}) => ({event_id: id, status: 'PENDING_APPROVAL', category: 'OPTION_IDEA', segment: 'FNO', title: id, event_at: iso(5), message: 'SIMULATED',
  payload: {symbol: underlying, event_type: 'ACTIVATED', price: 100, idea_id: `i-${id}`, contract: contract(`${underlying}26OCT900CE`, underlying),
    detail: {stop: 80, targets: [130], reasons: ['SIMULATED reason']}}, risk_gate: {verdict: 'PASS', checks: []}, ...over});
const edge = (verdict, measure, ns, over = {}) => ({group: 'STOCK_CE', group_label: 'stock CE entries', verdict, verdict_reason: 'SIMULATED', measure, no_skill_rate: ns,
  ci: [0.53, 0.59], n: null, sessions: 8, split: 'held_out', layer: 'MODELLED', as_of: '2026-10-16', source: 'docs/reviews/SIMULATED.md', study: 'SIMULATED study',
  measure_name: 'underlying T1 before stop (live rules, B0)', no_skill_basis: 'timed driftless walk',
  development: {verdict: 'BELOW_CHANCE', measure: 0.538, no_skill_rate: 0.593, ci: [0.50, 0.57], n: null, sessions: 25, split: 'development', layer: 'MODELLED', as_of: '2026-10-16'}, ...over});
const FE = {never_a_gate: true, verdict_rule: 'SIMULATED rule', families: {
  STAGED_BREAKOUT: {family: 'STAGED_BREAKOUT', label: 'Staged option breakout (CE)', basis: 'rules fitted to 15 alerts of an external app', source: 'core/config/ideas.yaml staged',
    status: 'MEASURED_BELOW_CHANCE', primary_group: 'stock', edge: edge('BELOW_CHANCE', 0.559, 0.603),
    groups: {stock: edge('BELOW_CHANCE', 0.559, 0.603), NIFTY: edge('AT_CHANCE', 0.464, 0.519, {group: 'NIFTY', group_label: 'NIFTY staged entries', ci: [0.35, 0.58], sessions: 121, n: 69, development: null, verdict_reason: 'the 95 % interval includes the no-skill rate: no edge shown'})}},
  BREAKOUT: {family: 'BREAKOUT', label: 'Stock breakout', basis: '20-session high break; values fitted to 3 external alerts', source: 'core/config/ideas.yaml',
    status: 'UNPROVEN', primary_group: null, edge: {verdict: 'NOT_MEASURED', verdict_reason: 'no T1-versus-chance study of this group in the repo', measure: null}, groups: {}}}};
const ideas = [{idea_id: 'i-STG', family: 'STAGED_BREAKOUT', symbol: 'CGPOWER', kind: 'OPTION', status: 'ACTIVE', contract: contract('CGPOWER26OCT900CE', 'CGPOWER')},
  {idea_id: 'i-IDX', family: 'STAGED_BREAKOUT', symbol: 'NIFTY', kind: 'OPTION', status: 'ACTIVE', contract: contract('NIFTY26OCT900CE', 'NIFTY')}];
const queue = [qItem('STG', 'CGPOWER'), qItem('IDX', 'NIFTY'), qItem('NOFAM', 'TCS'),
  qItem('EQ', 'INFY', {category: 'STOCK_IDEA', segment: 'STOCK', payload: {symbol: 'INFY', event_type: 'NEW_IDEA', price: 1500, idea_id: 'i-EQ', kind: 'EQUITY', side: 'BUY',
    detail: {stop: 1480, targets: [1540], reasons: ['SIMULATED']}, backtest_gate: {family: 'BREAKOUT', verdict: 'N/A'}}})];
const src = familyEvidence => ({monitor: {active: [], waiting: [], queue: {items: queue, blocked: [], held: [], watch: []}, alerts: [], alerts_policy: {enabled: false}},
  session, ideas, limits: {idea_gate: {mode: 'enforce', min_override_chars: 10, non_overridable_checks: []}}, familyEvidence});
const rowOf = (desk, id) => desk.byKey.get(`q:${id}`);

test('a staged idea row carries its basis and "below chance" with the held-out numbers (T-870 acceptance)', () => {
  const r = rowOf(M.buildDesk(src(FE), {now: NOW}), 'STG');
  const f = r.familyEvidence;
  assert.equal(f.family, 'STAGED_BREAKOUT');
  assert.equal(f.basis, 'rules fitted to 15 alerts of an external app');
  assert.equal(f.verdict, 'BELOW_CHANCE');
  assert.equal(f.text, 'Measured: below chance (55.9% vs 60.3%, 8 held-out sessions, MODELLED)');
  assert.ok(f.text.split(/\s+/).length <= 12, 'one short chip (desk rule: at most 12 words)');
  assert.match(f.tip, /rules fitted to 15 alerts of an external app/);
  assert.match(f.tip, /55\.9% vs 60\.3% \[53\.0%-59\.0%\] · held-out, 8 sessions, n not in the source · MODELLED · as of 2026-10-16/);
  assert.match(f.tip, /Development: 53\.8% vs 59\.3%/);
  assert.match(f.tip, /never a gate/);
  assert.doesNotMatch(`${f.text} ${f.tip}`, /\bproven\b|validated by/i);
});

test('the case file Evidence card lists the rule basis and the measured line', () => {
  const desk = M.buildDesk(src(FE), {now: NOW});
  const row = rowOf(desk, 'STG');
  const ev = M.caseSteps(row, src(FE), {now: NOW}).find(s => s.id === 'evidence');
  const line = k => ev.lines.find(l => l.k === k);
  assert.equal(line('Rule basis').v, 'rules fitted to 15 alerts of an external app');
  assert.equal(line('Measured').v, 'below chance (55.9% vs 60.3%, 8 held-out sessions, MODELLED)');
  assert.equal(line('Measured').tone, 'act');
});

test('an index underlying reads its own group; an unmeasured family says so; a cash idea reads the payload family', () => {
  const desk = M.buildDesk(src(FE), {now: NOW});
  // T-870 review: a point below no-skill whose interval includes it is "no edge shown", never "below chance"
  const idx = rowOf(desk, 'IDX').familyEvidence;
  assert.equal(idx.text, 'Measured: no edge shown (46.4% vs 51.9%, 121 held-out sessions, MODELLED)');
  assert.equal(idx.verdict, 'AT_CHANCE');
  assert.match(idx.tip, /Verdict: no edge shown, the 95 % interval includes the no-skill rate/);
  assert.doesNotMatch(idx.text, /below/);
  const eq = rowOf(desk, 'EQ').familyEvidence;
  assert.equal(eq.family, 'BREAKOUT');
  assert.equal(eq.text, 'Measured: not measured');
  assert.equal(eq.basis, '20-session high break; values fitted to 3 external alerts');
  assert.match(eq.tip, /no T1-versus-chance study/);
  assert.equal(rowOf(desk, 'NOFAM').familyEvidence.text, 'Measured: family not stated');
});

test('never blank, never "proven": loading before the first answer, unavailable after a failed read', () => {
  assert.equal(rowOf(M.buildDesk(src(undefined), {now: NOW}), 'STG').familyEvidence.text, 'Measured: loading…');
  const down = rowOf(M.buildDesk(src({error: 'HTTP 503'}), {now: NOW}), 'STG').familyEvidence;
  assert.equal(down.text, 'Measured: unavailable');
  assert.equal(down.state, 'unavailable');
  assert.match(down.tip, /HTTP 503/);
  const evLines = M.caseSteps(rowOf(M.buildDesk(src({error: 'HTTP 503'}), {now: NOW}), 'STG'), src({error: 'x'}), {now: NOW}).find(s => s.id === 'evidence').lines;
  assert.equal(evLines.find(l => l.k === 'Measured').v, 'unavailable');
});

test('never a gate: the verdict changes no lane, chip, approval or row shape; non-idea rows get no field', () => {
  const pick = d => d.rows.map(r => ({key: r.key, lane: r.lane, chip: r.chip, approval: r.approval, approvable: r.approvable, tier: r.tier}));
  const without = M.buildDesk(src(undefined), {now: NOW}), measured = M.buildDesk(src(FE), {now: NOW});
  assert.deepEqual(pick(measured), pick(without));
  assert.deepEqual(measured.rows.map(r => r.key).sort(), without.rows.map(r => r.key).sort(), 'nothing hidden');
  const withPos = src(FE);
  withPos.monitor.active = [{key: 'p1', position_id: 'p1', tradingsymbol: 'NIFTY26OCT25000CE', exchange: 'NFO', kind: 'OPTION', quantity: 65, avg_price: 100, ltp: 101, opened_at: iso(10)}];
  const pos = require(path.join(__dirname, '../web/lib/desk-logic/desk-rows.js')).buildDesk(withPos, {now: NOW}).byKey.get('pos:p1');   // the Charts rail's row
  assert.equal(pos.familyEvidence, undefined);
});
