// T-1574 (owner 24 Oct 2026: the Desk moves into the web app, staged): the pure pieces both Desks now share, moved out of
// desk-v2.js into desk-model.js / desk-view.js (the React Desk in core/web/components/desk imports them). Run on the old
// Desk's SIMULATED HTTP fixture (tests/e2e/desk-fixture.cjs) with its fixed clock T0; never market or account data.
const assert = require('node:assert/strict');
const path = require('node:path');
const {test, before, after} = require('node:test');
const dash = path.join(__dirname, '../web/lib/desk-logic');
const M = require(path.join(dash, 'desk-model.js'));
const {SOURCES} = require(path.join(dash, 'desk-sources.js'));   // T-2524: the Desk's read table
const {createServer, T0} = require(path.join(__dirname, '../../tests/e2e/desk-fixture.cjs'));

let fx, src, desk;
before(async () => {
  fx = createServer();
  await new Promise(r => fx.server.listen(0, '127.0.0.1', r));
  const base = `http://127.0.0.1:${fx.server.address().port}`;
  const get = async u => (await fetch(base + u)).json();
  const reads = {};
  // T-3266: the shared table is what the Charts Desk list reads (monitor, ideas, history); the old Desk's config and
  // alert-history reads went with it
  for (const [name, s] of Object.entries(SOURCES)) reads[name] = await get(s.url);
  src = ({...reads, ideas: reads.ideas.items, history: M.decidedEntriesToday(reads.history.items, T0),
    limits: null, alertHistory: []});
  desk = M.buildDesk(src, {now: T0, isAcked: () => false, isSnoozed: () => false});
});
after(() => fx.server.close());

test('rowView: at most two chips, the row\'s status chip always among them; line 3 is the held numbers first', () => {
  const v = M.rowView({kind: 'pick', name: 'SIM', flags: ['Price ran past entry', 'INDEX FROZEN'], chip: {text: 'BLOCKED', tone: 'crit'}});
  assert.deepEqual(v.chips.map(c => [c.text, c.tone]), [['Price ran past entry', 'act'], ['BLOCKED', 'crit']]);
  assert.equal(M.rowView({kind: 'pick', name: 'SIM', holdLine: 'H', lvl: 'L'}).line3, 'L');   // T-1580: levels first, the hold line only without levels
  assert.equal(M.rowView({kind: 'pick', name: 'SIM', tier: 'critical'}).glyph, 'critical');
});

