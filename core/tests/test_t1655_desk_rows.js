// T-1655: the Desk list's row model lives in desk-rows.js (moved out of desk-model.js so the Charts list loads only what
// builds the list). desk-model.js reads it, never copies it: every binding it takes is the same object, and the one clock
// both halves share (T-802 deskNow) is set by caseSteps as before. SIMULATED inputs, fixed clocks.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {test} = require('node:test');
const dashboard = path.join(__dirname, '../web/lib/desk-logic');
const R = require(path.join(dashboard, 'desk-rows.js'));
const M = require(path.join(dashboard, 'desk-model.js'));

test('T-1655 desk-model.js re-exports the list bindings of desk-rows.js (same objects, no copy)', () => {
  for (const name of ['decidedEntriesToday', 'FOLDED_BY_DEFAULT', 'sectionOf', 'RETIRED_ALERT_TYPES', 'INDEX_SPOT_NAMES'])
    assert.equal(M[name], R[name], name);
  // T-2507 B2: the Desk's buildDesk and LANES are desk-rows.js's without your trades (the Charts rail keeps them)
  assert.deepEqual(M.LANES, R.LANES.filter(l => l.id !== 'active'));
  assert.deepEqual(M.LANES.map(l => l.id), ['decide', 'watch', 'done']);
  const rows = fs.readFileSync(path.join(dashboard, 'desk-rows.js'), 'utf8');
  assert.ok(!/require\(['"]\.\/desk-model\.js['"]\)/.test(rows), 'desk-rows.js must not need desk-model.js');
  for (const name of ['caseSteps', 'deskKpiFacts']) assert.ok(M[name] && !(name in R), `${name} stays in desk-model.js`);
  // T-2524: the Desk read table lives in desk-sources.js (the page starts the reads before the Desk chunk loads)
  const S = require(path.join(dashboard, 'desk-sources.js'));
  assert.ok(S.SOURCES && !('SOURCES' in M) && !('SOURCES' in R), 'SOURCES lives only in desk-sources.js');
});

test('T-1655 caseSteps and buildDesk set the one clock the moved stamps read (T-802)', () => {
  const iso = '2026-10-22T05:00:00Z';   // 10:30 IST on 22 Oct
  const src = {picks: {picks: [{slot: 1, symbol: 'SIMULATED', side: 'SELL', status: 'WATCHING', trigger: {kind: '20D_LOW', level: 62.5},
    levels: {entry: 62.5, stop: 66.5, targets: [60.5, null, null]}, ltp: 63.0, distance_pct: 0.79, distance_atr: 0.08, score: 82.8, why: []}]}};
  const row = M.buildDesk(src, {now: Date.parse('2026-10-22T06:00:00Z')}).byKey.get('pick:1');
  assert.ok(row);
  assert.equal(R.stamp(iso), '10:30');   // same IST day: time only
  M.caseSteps(row, src, {now: Date.parse('2026-10-23T06:00:00Z')});
  assert.match(R.stamp(iso), /^22 Oct 10:30$/);   // the next day: the date shows, so caseSteps set the shared clock
});
