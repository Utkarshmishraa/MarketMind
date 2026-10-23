// Owner 23 Oct 09:55 ("Desk cards are still shuffling and disappearing"): the Ideas list was sorted by the LIVE distance
// to the entry, so every quote re-ordered it. Cards now sit in distance bands (within 1 %, within 3 %, further), newest
// first inside a band... revised the same day: OLDEST first inside a band, so a new card lands below the ones you read.
const assert = require('node:assert/strict');
const path = require('node:path');
const {test} = require('node:test');

const dash = path.join(__dirname, '..', 'orchestrator', 'dashboard');
require(path.join(dash, 'desk-format.js'));
const M = require(path.join(dash, 'desk-model.js'));

const row = (key, distPct, sortAt, lane = 'entrywait') => ({key, distPct, sortAt, lane});
// T-1401: the ideas waiting for their entry are their own section (Waiting for entry); Decide now ranks first, then bands
const keys = (rows, lane = 'entry') => M.orderLane(lane, rows).map(r => r.key);

test('a price move inside a band keeps the order (old code re-sorted on every quote)', () => {
  const before = keys([row('A', 2.9, 100), row('B', 1.2, 300), row('C', 2.0, 200)]);
  const after = keys([row('A', 1.3, 100), row('B', 2.8, 300), row('C', 2.1, 200)]);   // the same three, new quotes
  assert.deepEqual(before, ['A', 'C', 'B']);   // all within 3 %: oldest first, so a new card lands below
  assert.deepEqual(after, before);
});

test('crossing a band edge moves the card; nearer bands lead; unknown distance last', () => {
  assert.deepEqual(keys([row('far', 5, 300), row('near', 0.5, 100), row('mid', 2, 200), row('unk', null, 400)]),
    ['near', 'mid', 'far', 'unk']);
});

test('lane rank still leads: waiting-for-your-buy before decide (Decide now), and Decide now before Waiting for entry', () => {
  assert.deepEqual(keys([row('a', 4, 1, 'approve'), row('w', 9, 1, 'waiting')], 'decide'), ['w', 'a']);
  assert.deepEqual(keys([row('a', 2.9, 100, 'approve'), row('b', 1.2, 300, 'approve'), row('c', 0.4, 200, 'approve')], 'decide'), ['c', 'a', 'b'], 'bands, oldest first inside a band');
  const ids = M.LANES.map(l => l.id);
  assert.ok(ids.indexOf('decide') < ids.indexOf('entry'));
});

test('a newly arrived card lands below the cards already in its band', () => {
  const before = keys([row('A', 2.0, 100), row('B', 2.5, 200)]);
  const after = keys([row('A', 2.0, 100), row('B', 2.5, 200), row('NEW', 2.2, 300)]);
  assert.deepEqual(after.slice(0, before.length), before);
  assert.equal(after.at(-1), 'NEW');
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
