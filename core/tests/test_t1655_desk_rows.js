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
  // T-2507 B2: the Desk's buildDesk is desk-rows.js's without your trades (the Charts rail keeps them)
  assert.deepEqual(M.buildDesk({}, {now: 0}).lanes.map(l => l.id), R.LANES.filter(l => l.id !== 'active').map(l => l.id));
  const rows = fs.readFileSync(path.join(dashboard, 'desk-rows.js'), 'utf8');
  assert.ok(!/require\(['"]\.\/desk-model\.js['"]\)/.test(rows), 'desk-rows.js must not need desk-model.js');
  // T-3266: the old Desk's case file and KPI tiles are gone from both
  for (const name of ['caseSteps', 'deskKpiFacts', 'familyEvidence']) assert.ok(!(name in M) && !(name in R), `${name} is deleted`);
  // T-2524: the Desk read table lives in desk-sources.js (the page starts the reads before the Desk chunk loads)
  const S = require(path.join(dashboard, 'desk-sources.js'));
  assert.ok(S.SOURCES && !('SOURCES' in M) && !('SOURCES' in R), 'SOURCES lives only in desk-sources.js');
});

