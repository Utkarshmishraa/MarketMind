// User decision 8 Oct 2026 (second risk opinion §3, DECISION-LEDGER NOTE ~23:15): the desk v2 day strip shows the
// give-back from today's peak and entries vs the advisory trades_per_day (flag from the 10th entry) as plain facts
// (D-006: no threshold on the give-back, nothing blocked). SIMULATED Tracker day blocks; pure model tests (no DOM).
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {test} = require('node:test');
const dash = path.join(__dirname, '../orchestrator/dashboard');
const M = require(path.join(dash, 'desk-model.js'));

const FLAG = '10th entry today — your advisory limit is 10; trades 11+ lost ₹29,908.00 in total on 5-8 Oct. Information only: nothing is blocked.';
const DAY = {entries_today: 10, peak_realised_net: 5000, peak_realised_net_at: '2026-10-08T05:10:00+00:00', given_back_from_peak: 4000,
  given_back_from_peak_r: 2, given_back_pct_of_peak: 80, give_back_basis: "today's CLOSED legs only, in exit order (FIFO from fills), net of charges",
  entries_advisory: {limit: 10, entries_today: 10, reached: true, text: FLAG, source: 'guardrails.yaml trades_per_day',
    basis: 'entry = a leg opened today (first fill); legs carried in from an earlier day are not entries'}};

test('give-back from the peak: rupees, percent and the peak time, with its basis (T-887: no R against a 1R)', () => {
  const f = M.dayStripFacts(DAY);
  assert.equal(f.giveBack.ok, true);
  assert.match(f.giveBack.text, /^Back ₹4,000(\.00)?$/);
  assert.doesNotMatch(f.giveBack.title, /\bR\b|1R/); assert.equal(f.giveBack.r, null);
  assert.match(f.giveBack.title, /Given back from today's peak: ₹4,000(\.00)?, 80 % of the peak\. Peak realised net \+₹5,000(\.00)? at 10:40 IST/);
  assert.match(f.giveBack.title, /CLOSED legs only.*nothing is blocked \(D-006\)/);
});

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
  assert.equal(none.giveBack.text, 'Given back —');
  assert.match(none.giveBack.title, /UNAVAILABLE/);
  assert.equal(none.entries.text, 'Entries —');
  const unknown = M.dayStripFacts({entries_today: 3, give_back_reason: 'a closed leg has no fills (realised unknown)'});
  assert.match(unknown.giveBack.title, /no fills/);
  assert.equal(unknown.entries.text, 'Entries 3');
});

test('stripFacts carries the facts from GET /monitor closed_today.day; desk v2 renders them in the strip', () => {
  const sf = M.stripFacts({monitor: {closed_today: {day: DAY}, active: []}, budget: {one_r: 2000}}, Date.now());
  assert.equal(sf.discipline.entries.reached, true);
  const v2 = fs.readFileSync(path.join(dash, 'desk-v2.js'), 'utf8');
  // T-612.7 (user Q3, 9 Oct ~20:05: no P&L or trade bookkeeping on the desk): no P&L pill; the discipline pill keeps the
  // advisory entries count (a decision input) and drops the give-back from the peak (a P&L figure)
  assert.match(v2, /tools\.append\([^;]*pLoad[^;]*pDisc/);   // T-1401: the Desk's tools line (status pills are the shell's)
  assert.doesNotMatch(v2, /pDay/);
  assert.match(v2, /setText\(pDisc, disc\.entries\.text\)/);
  assert.doesNotMatch(v2, /giveBack/);
});
