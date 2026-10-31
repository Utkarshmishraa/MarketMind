// User decision 8 Oct 2026 (second risk opinion §3, DECISION-LEDGER NOTE ~23:15): the desk v2 day strip shows entries vs
// the advisory trades_per_day (flag from the 10th entry) as plain facts (D-006: nothing blocked). T-993: the give-back
// from a realised-only peak is retired here (Trades' Profit given back reads the recorded best point of the day net).
// SIMULATED Tracker day blocks; pure model tests (no DOM).
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {test} = require('node:test');
const dash = path.join(__dirname, '../web/lib/desk-logic');
const M = require(path.join(dash, 'desk-model.js'));

const FLAG = '10th entry today — your advisory limit is 10; trades 11+ lost ₹29,908.00 in total on 5-8 Oct. Information only: nothing is blocked.';
const DAY = {entries_today: 10,
  entries_advisory: {limit: 10, entries_today: 10, reached: true, text: FLAG, source: 'guardrails.yaml trades_per_day',
    basis: 'entry = a leg opened today (first fill); legs carried in from an earlier day are not entries'}};

test('entries vs the advisory limit: the 10th entry flags, with the counting basis; below it, no flag', () => {
  const f = M.dayStripFacts(DAY);
  assert.equal(f.entries.text, 'Entries 10/10 !');
  assert.equal(f.entries.reached, true);
  assert.equal(f.entries.flag, FLAG);
  assert.match(f.entries.title, /^10th entry today .*Counting basis: entry = a leg opened today/);
  const below = M.dayStripFacts({...DAY, entries_today: 9, entries_advisory: {...DAY.entries_advisory, reached: false, text: null}});
  assert.equal(below.entries.text, 'Entries 9/10');
  assert.equal(below.entries.flag, null);
});

test('missing figures say so in words, never a zero', () => {
  const none = M.dayStripFacts(null);
  assert.equal(none.giveBack, undefined);   // T-993: retired
  assert.equal(none.entries.text, 'Entries —');
  const unknown = M.dayStripFacts({entries_today: 3});
  assert.equal(unknown.entries.text, 'Entries 3');
});

