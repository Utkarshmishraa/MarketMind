// T-856 (owner 16 Oct: CGPOWER OCT 850 CE twice in "To approve · one row per idea"): several pending entry events of one
// idea -> the newest one, with the count of older events. SIMULATED items.
const assert = require('node:assert/strict');
const path = require('node:path');
const {test} = require('node:test');
const M = require(path.join(__dirname, '../orchestrator/dashboard/desk-model.js'));

const item = (id, at, ideaId, type) => ({event_id: id, status: 'PENDING_APPROVAL', category: 'OPTION_IDEA', event_at: at,
  payload: {idea_id: ideaId, event_type: type, contract: {tradingsymbol: 'CGPOWER26OCT850CE'}}});

test('the newest entry event of an idea wins; older ones are counted', () => {
  const m = M.newestEntryPerIdea([item('a', '2026-10-16T13:50:00+05:30', 'i1', 'IDEA'), item('b', '2026-10-16T14:00:00+05:30', 'i1', 'ACTIVATED'),
    item('c', '2026-10-16T13:00:00+05:30', 'i2', 'IDEA')]);
  assert.equal(m.get('i1').item.event_id, 'b');
  assert.equal(m.get('i1').older, 1);
  assert.equal(m.get('i2').older, 0);
});
