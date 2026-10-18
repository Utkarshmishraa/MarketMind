// T-1054 (owner 18 Oct: "Desk is not showing any past ideas... are we hiding the results where stop loss was hit?"): the
// Ended lane can show an earlier day: every idea that fired that day, one row each, with how it ended. Stops are rows like
// wins; an idea still running at the close says OPEN AT CLOSE; an idea held out of the alerts is labelled. SIMULATED.
const assert = require('node:assert/strict');
const path = require('node:path');
const {test} = require('node:test');
const M = require(path.join(__dirname, '../orchestrator/dashboard/desk-model.js'));

const at = (day, hm) => `${day}T${hm}:00+05:30`;
const idea = (id, status, events, over = {}) => ({idea_id: id, symbol: id.toUpperCase(), kind: 'EQUITY', status, entry: 100, stop: 95, targets: [110],
  events: events.map(([type, day, hm]) => ({type, at: at(day, hm)})), approval: {inbox_status: 'PENDING_APPROVAL', approved: false, link_state: null}, ...over});

const IDEAS = [
  idea('win', 'CLOSED', [['NEW_IDEA', '2026-10-16', '09:30'], ['TARGET_HIT', '2026-10-16', '11:00']]),
  idea('loss', 'CLOSED', [['NEW_IDEA', '2026-10-16', '10:00'], ['STOP_HIT', '2026-10-16', '10:40']], {approval: {inbox_status: null}}),
  idea('open', 'ACTIVE', [['NEW_IDEA', '2026-10-16', '14:00']]),
  idea('other-day', 'CLOSED', [['NEW_IDEA', '2026-10-15', '10:00'], ['STOP_HIT', '2026-10-15', '11:00']]),
];

test('an earlier day lists every idea that fired then, stops and still-open ideas included', () => {
  const rows = M.pastDayRows(IDEAS, '2026-10-16');
  const by = Object.fromEntries(rows.map(r => [r.ideaId, r]));
  assert.deepEqual(Object.keys(by).sort(), ['loss', 'open', 'win']);
  assert.equal(by.win.chip.text, 'TARGET ✓');
  assert.equal(by.loss.chip.text, 'STOPPED');
  assert.match(by.loss.sub, /held out of the alerts/);
  assert.equal(by.open.chip.text, 'OPEN AT CLOSE');
  assert.ok(rows.every(r => r.lane === 'ended'));
  assert.deepEqual(M.endedCounts(rows).by, {target: 1, stopped: 1, 'open at close': 1});
});

test('the desk model swaps the Ended lane to the picked day and titles it with the date', () => {
  const now = Date.parse('2026-10-18T17:00:00+05:30');
  const desk = M.buildDesk({monitor: {active: [], queue: {items: []}}, ideas: [], history: [], endedDay: '2026-10-16', pastIdeas: IDEAS}, {now});
  const ended = desk.lanes.find(l => l.id === 'ended');
  assert.equal(ended.title, 'Ended');   // owner 19 Oct: the head stays one line; counts are the results line
  assert.equal(ended.summary, '1 target · 1 stopped · 1 open at close');
  assert.equal(ended.total ?? ended.rows.length, 3);
  const loading = M.buildDesk({monitor: {active: [], queue: {items: []}}, ideas: [], history: [], endedDay: '2026-10-16', pastIdeas: null}, {now});
  assert.match(loading.lanes.find(l => l.id === 'ended').empty, /Loading the ideas of 2026-10-16/);
  const today = M.buildDesk({monitor: {active: [], queue: {items: []}}, ideas: [], history: [], endedDay: '', pastIdeas: IDEAS}, {now});
  assert.equal(today.lanes.find(l => l.id === 'ended').title, 'Ended');
});

test('looking back, a lapsed idea shows how it ended (the decision is the note), so stops are counted as stops', () => {
  const lapsed = idea('lap', 'CLOSED', [['NEW_IDEA', '2026-10-16', '09:30'], ['STOP_HIT', '2026-10-16', '13:45']], {approval: {inbox_status: 'LAPSED'}});
  const [row] = M.pastDayRows([lapsed], '2026-10-16');
  assert.equal(row.chip.text, 'STOPPED');
  assert.match(row.sub, /you let it lapse/);
  assert.deepEqual(M.endedCounts([row]).by, {stopped: 1});
});
