// T-340 Trade coach: checklist logic (SIMULATED fixtures) and content integrity. Education only: nothing here approves anything.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {test} = require('node:test');
const dash = path.join(__dirname, '../orchestrator/dashboard');
const coach = require(path.join(dash, 'coach.js'));
const content = JSON.parse(fs.readFileSync(path.join(dash, 'coach-content.json'), 'utf8'));
const limits = {min_risk_reward: 1.5};   // T-882 / T-924: no personal 1R exists; SIMULATED value
const good = () => ({
  item: {liquidity: {verdict: 'OK', spread_pct: 0.8},
    sizing: {fit: 'FITS', lots_that_fit: 2, unit: 'lots', planned_risk_per_lot: 900, break_even_hit_rate_after_costs: 0.41},
    backtest: {primary: 'k', layers: {k: {symbol: {development: {n: 40, t1_rate: 0.55, expectancy_rupees: 120}}}}},
    // T-874: the owner's opening no-trade window is retired (no opening_window check, no quiet-window item)
    risk_gate: {checks: [{name: 'last_entry_time', status: 'PASS'}, {name: 'fo_ban', status: 'PASS'}]}},
  levels: {rr: 1.8, lotRisk: 900}, limits});
const ids = content.checklist.items.map(i => i.id);

test('all good: every item passes', () => {
  const r = coach.evaluateChecklist(good());
  for (const id of ids) assert.equal(r[id].status, 'pass', id);
  assert.match(r.reward_risk.detail, /break-even win rate after costs 41%/);
  assert.equal(r.stop_risk.detail, 'Rs 900 lost on one lot if the stop is hit (charges + slippage included)');
});
const failures = {
  reward_risk: c => { c.levels.rr = 1.2; },
  quote: c => { c.item.liquidity.verdict = 'THIN'; },
  backtest: c => { c.item.backtest = {layers: {}}; },
  last_entry: c => { c.item.risk_gate.checks[0].status = 'FAIL'; },
  ban: c => { c.item.risk_gate.checks[1].status = 'FAIL'; },
  lots: c => { c.item.sizing = {...c.item.sizing, fit: 'DOES_NOT_FIT', lots_that_fit: 0}; },
};
// T-924: stop_risk is a fact (known / UNAVAILABLE) with no personal amount to fail against, so it has no warn case
for (const id of ids.filter(x => x in failures)) test(`single failure: ${id} warns and nothing else changes`, () => {
  const c = good(); failures[id](c);
  const r = coach.evaluateChecklist(c);
  assert.equal(r[id].status, 'warn');
  for (const other of ids.filter(x => x !== id)) assert.equal(r[other].status, 'pass', other);
});
test('unknown values are unknown, never pass', () => {
  const r = coach.evaluateChecklist({item: {}, levels: {}, limits: {}});
  for (const id of ids) assert.equal(r[id].status, 'unknown', id);
  const c = good(); c.limits = {}; assert.equal(coach.evaluateChecklist(c).reward_risk.status, 'unknown');
  const d = good(); delete d.item.liquidity; assert.equal(coach.evaluateChecklist(d).quote.status, 'unknown');
  const e = good(); e.item.risk_gate.checks[0].status = 'UNAVAILABLE'; assert.equal(coach.evaluateChecklist(e).last_entry.status, 'unknown');
  assert.ok(!ids.includes('quiet_window'));   // T-874
  const f = good(); delete f.item.backtest; assert.equal(coach.evaluateChecklist(f).backtest.status, 'unknown');
});
test('T-924: stop risk is the one-lot all-in loss as a fact; a 1R or per-trade field in the limits is ignored; unknown is UNAVAILABLE', () => {
  const old = good(); old.limits = {min_risk_reward: 1.5, max_risk_per_trade_rupees: 100, one_r_rupees: 100};
  const r = coach.evaluateChecklist(old);
  assert.equal(r.stop_risk.status, 'pass'); assert.doesNotMatch(r.stop_risk.detail, /1R|within|above/i);
  assert.ok(!('stop_risk' in failures) && ids.includes('stop_risk'));
  const g = good(); delete g.item.sizing.planned_risk_per_lot; g.levels.lotRisk = 10;   // gross lot risk is never the input
  assert.equal(coach.evaluateChecklist(g).stop_risk.status, 'unknown');
  const h = good(); delete h.item.sizing.break_even_hit_rate_after_costs;
  const d = coach.evaluateChecklist(h).reward_risk.detail;
  assert.match(d, /after costs UNAVAILABLE \(about 36% before costs\)/);
  assert.doesNotMatch(JSON.stringify(coach.evaluateChecklist({item: {}, levels: {}, limits: {}})), /Rs 0\b/);
});
test('missing backtest evidence says so', () => {
  assert.match(coach.backtestFacts({backtest: {primary: 'k', layers: {k: {symbol: {development: {n: 0}}}}}}).detail, /No backtest evidence/);
  assert.match(coach.backtestFacts({backtest: {primary: 'k', layers: {k: {symbol: {development: {n: 12, t1_rate: 0.5, expectancy_rupees: 5}}}}}}).detail, /small sample/);
});
test('T-363: backtest passes only with n >= minimum AND a non-negative expectancy after costs (audit X6a)', () => {
  const bt = dev => ({backtest: {primary: 'k', layers: {k: {symbol: {development: dev}}}}});
  const neg = coach.backtestFacts(bt({n: 120, t1_rate: 0.22, expectancy_rupees: -400}));   // X6a repro: a losing history
  assert.equal(neg.status, 'warn'); assert.match(neg.detail, /Evidence: negative/); assert.match(neg.detail, /LOSES MONEY/);
  const small = coach.backtestFacts(bt({n: 12, t1_rate: 0.6, expectancy_rupees: 50}));
  assert.equal(small.status, 'warn'); assert.match(small.detail, /Evidence: insufficient/);
  assert.equal(coach.backtestFacts(bt({n: 40, t1_rate: 0.6})).status, 'warn');   // no expectancy figure: not a pass
  assert.equal(coach.backtestFacts(bt({n: 40, t1_rate: 0.6, expectancy_rupees: 0})).status, 'pass');
  assert.equal(coach.backtestFacts(bt({n: 40, expectancy_rupees: 10}), 50).status, 'warn');   // configured minimum from the host
  assert.equal(coach.backtestFacts(bt({n: 60, expectancy_rupees: 10}), 50).status, 'pass');
});
test('stage mapping', () => {
  assert.equal(coach.stageFor('approval', {}), 'READY_TO_DECIDE');
  assert.equal(coach.stageFor('pick', {status: 'NEAR'}), 'WATCHING');
  assert.equal(coach.stageFor('pick', {status: 'TRIGGERED'}), 'READY_TO_DECIDE');
  assert.equal(coach.stageFor('pick', {status: 'ACTIVE'}), 'ENTERED');
  assert.equal(coach.stageFor('pick', {status: 'T1'}), 'EXITING');
  assert.equal(coach.stageFor('pick', {status: 'STOP'}), 'CLOSED');
  assert.equal(coach.stageFor('position', {early_exit: {active: [{}]}}), 'EXITING');
  assert.equal(coach.stageFor('position', {closing: true}), 'CLOSED');
  assert.equal(coach.stageFor('position', {}), 'ENTERED');
});
test('content: ids unique, every reference exists, every entry referenced, no promises', () => {
  const fields = Object.keys(content.fields);
  const refs = new Set(coach.referencedIds());
  for (const s of Object.values(content.stages)) {
    for (const id of [...s.look_at, ...Object.values(s.by_kind || {}).flat()]) { assert.ok(content.fields[id], `stage ref ${id}`); refs.add(id); }
  }
  for (const i of content.checklist.items) { assert.ok(content.fields[i.field], i.field); refs.add(i.field); }
  for (const s of content.tracking_guide.steps) { assert.ok(content.fields[s.field], s.field); refs.add(s.field); }
  for (const id of refs) assert.ok(content.fields[id], `referenced id missing: ${id}`);
  for (const id of fields) assert.ok(refs.has(id), `unreferenced entry: ${id}`);
  for (const id of coach.referencedIds()) assert.ok(content.fields[id], `finder id ${id}`);
  const all = [...content.checklist.items.map(i => i.id), ...content.tracking_guide.steps.map(s => s.id)];
  assert.equal(new Set(all).size, all.length);
  for (const [id, f] of Object.entries(content.fields)) for (const k of ['label', 'why', 'good', 'bad', 'if_bad']) assert.ok(f[k] && f[k].length > (k === 'label' ? 3 : 10), `${id}.${k}`);
  assert.deepEqual(Object.keys(content.stages), coach.STAGES);
  assert.match(content.disclaimer, /^Education, not advice/);
  assert.equal(typeof content.version, 'number');
  assert.match(content.disclaimer, /not a SEBI-registered investment adviser/);
  assert.equal(content.discipline.basics_title, 'Before your first trade');
  assert.ok(content.discipline.basics.length >= 7 && /91 percent/.test(content.discipline.basics[0]) && /MIS/.test(content.discipline.basics.join(' ')));
  assert.ok(!/plan was not followed|already inside your plan|add only to a winner/i.test(JSON.stringify(content)), 'false or conflicting teaching copy');
  const text = JSON.stringify(content).toLowerCase();
  for (const banned of ['guaranteed', 'sure shot', 'you should buy', 'you should sell', 'risk-free', 'will profit', 'accuracy of']) assert.ok(!text.includes(banned), banned);
});
test('coach.js is DOM-safe: no innerHTML / eval / order calls / extra network', () => {
  const js = fs.readFileSync(path.join(dash, 'coach.js'), 'utf8');
  for (const banned of ['innerHTML', 'insertAdjacentHTML', 'eval(', 'document.write', 'place_order', 'modify_order', 'cancel_order', 'setInterval', 'sessionStorage']) assert.ok(!js.includes(banned), banned);
  assert.deepEqual([...js.matchAll(/fetch\(([^,)]+)/g)].map(m => m[1]), ["'/coach-content.json'"]);
});
