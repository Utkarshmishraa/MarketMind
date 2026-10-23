// Owner 23 Oct 09:55 ("Desk cards are still shuffling and disappearing"): the Ideas list was sorted by the LIVE distance
// to the entry, so every quote re-ordered it. Cards now sit in distance bands (within 1 %, within 3 %, further), newest
// first inside a band: a price move inside a band never changes the order.
const assert = require('node:assert/strict');
const path = require('node:path');
const {test} = require('node:test');

const dash = path.join(__dirname, '..', 'orchestrator', 'dashboard');
require(path.join(dash, 'desk-format.js'));
const M = require(path.join(dash, 'desk-model.js'));

const row = (key, distPct, sortAt, lane = 'entrywait') => ({key, distPct, sortAt, lane});
const keys = rows => M.orderLane('ideas', rows).map(r => r.key);

test('a price move inside a band keeps the order (old code re-sorted on every quote)', () => {
  const before = keys([row('A', 2.9, 100), row('B', 1.2, 300), row('C', 2.0, 200)]);
  const after = keys([row('A', 1.3, 100), row('B', 2.8, 300), row('C', 2.1, 200)]);   // the same three, new quotes
  assert.deepEqual(before, ['B', 'C', 'A']);   // all within 3 %: newest first
  assert.deepEqual(after, before);
});

test('crossing a band edge moves the card; nearer bands lead; unknown distance last', () => {
  assert.deepEqual(keys([row('far', 5, 300), row('near', 0.5, 100), row('mid', 2, 200), row('unk', null, 400)]),
    ['near', 'mid', 'far', 'unk']);
});

test('lane rank still leads: waiting-for-your-buy before decide before waiting-for-entry', () => {
  assert.deepEqual(keys([row('e', 0.1, 1, 'entrywait'), row('a', 4, 1, 'approve'), row('w', 9, 1, 'waiting')]), ['w', 'a', 'e']);
});
