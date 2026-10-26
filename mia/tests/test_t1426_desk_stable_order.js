// Owner 23 Oct 09:55 ("Desk cards are still shuffling and disappearing"): the Ideas list was sorted by the LIVE distance
// to the entry, so every quote re-ordered it. T-2009 (owner 26 Oct: "the latest alert is always on top"): every lane lists
// its cards by the trigger / alert time the card shows, NEWEST first; a card with no trigger time after the timed ones
// (newest idea time first). Nothing live is read, so a quote never moves a card (the distance bands are retired).
const assert = require('node:assert/strict');
const path = require('node:path');
const {test} = require('node:test');

const dash = path.join(__dirname, '..', 'web', 'lib', 'desk-logic');
require(path.join(dash, 'desk-format.js'));
const M = require(path.join(dash, 'desk-model.js'));

const row = (key, distPct, triggerAt, sortAt = triggerAt || 0, lane = 'entrywait') => ({key, distPct, triggerAt, sortAt, lane});
const keys = (rows, lane = 'entry') => M.orderLane(lane, rows).map(r => r.key);

test('a price move never changes the order (old code re-sorted on every quote)', () => {
  const before = keys([row('A', 2.9, 100), row('B', 1.2, 300), row('C', 2.0, 200)]);
  const after = keys([row('A', 0.3, 100), row('B', 7.8, 300), row('C', null, 200)]);   // the same three, new quotes
  assert.deepEqual(before, ['B', 'C', 'A']);   // newest trigger first
  assert.deepEqual(after, before);
});

test('a card with no trigger time comes after the timed ones, newest idea time first', () => {
  assert.deepEqual(keys([row('old', 1, null, 50), row('t1', 5, 100), row('new', 1, null, 400), row('t2', 0.5, 300)]), ['t2', 't1', 'new', 'old']);
});

test('every lane uses the one rule (Ready to take too: no waiting-first or past-stop-last rank)', () => {
  assert.deepEqual(keys([row('a', 4, 200, 200, 'approve'), row('w', 9, 100, 100, 'waiting')], 'decide'), ['a', 'w']);
  assert.deepEqual(keys([row('x', 1, 10), row('y', 1, 20)], 'done'), ['y', 'x']);
  assert.deepEqual(keys([row('x', 1, 10), row('y', 1, 20)], 'care'), ['y', 'x']);
});

test('a newly arrived alert lands on top and the cards below keep their order', () => {
  const before = keys([row('A', 2.0, 100), row('B', 2.5, 200)]);
  const after = keys([row('A', 2.0, 100), row('B', 2.5, 200), row('NEW', 2.2, 300)]);
  assert.deepEqual(after.slice(1), before);
  assert.equal(after[0], 'NEW');
});

test('Hard to exit placement is sticky: the opposite verdict must hold for 2 refreshes', () => {
  const st = new Map(), k = 'q:1';
  assert.equal(M.stickyVerdict(st, k, true, 1), true);    // first seen: shown as it is
  assert.equal(M.stickyVerdict(st, k, false, 2), true);   // one flip: no move
  assert.equal(M.stickyVerdict(st, k, true, 3), true);    // flipped back: still no move
  assert.equal(M.stickyVerdict(st, k, false, 4), true);   // flip 1 of 2
  assert.equal(M.stickyVerdict(st, k, false, 4), true);   // same refresh rendered again: no new evidence
  assert.equal(M.stickyVerdict(st, k, false, 5), false);  // held for 2 refreshes: moves
});
