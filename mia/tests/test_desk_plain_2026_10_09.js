// 9 Oct 2026 clarity pass (user: "numbers floating everywhere; an inexperienced trader should understand by looking"):
// the desk's plain layer (desk-format.js plainIdea / plainIdeaRisk; T-2507 B2: open positions are Trades', no Desk copy). One sentence, labelled
// key figures and a price ladder from figures the case file already shows; UNKNOWN stays UNKNOWN; no advice words.
// Fixtures: SIMULATED positions / ideas.
const assert = require('node:assert/strict');
const path = require('node:path');
const {test} = require('node:test');
const F = require(path.join(__dirname, '../web/lib/desk-logic/desk-format.js'));

const ADVICE = /\b(approve|you should|recommend|place (an|the) order|size up)\b/i;

test('idea: the entry condition in words, per-lot rupees, advisory risk; no approve / order wording', () => {
  const p = F.plainIdea({entry: 100, stop: 80, targets: [130, 150], lot: 65, option: true});
  assert.equal(p.sentence, 'The idea: enter only if the premium trades above ₹100.00. Stop ₹80.00, first target ₹130.00. If the stop is hit, 1 lot loses about ₹1,300 before charges.');
  assert.equal(p.cards.find(c => c.label === 'Stop ₹').sub, '−₹1,300 per lot');
  const r = F.plainIdeaRisk({loss_per_lot_all_in: 1432.9, loss_per_lot_all_in_r: 0.24, lots_that_fit: 1, worst_case_per_lot: 6512.4}, 6000);
  assert.equal(r.sentence, 'With 1 lot, if the stop is hit you lose about ₹1,433 including charges and slippage.');
  assert.equal(r.cards.find(c => c.label === 'Lots that fit').sub, 'advisory only');
  // T-882: no '1 R' key card (no personal risk budget); the facts card is the cash one lot costs
  assert.equal(F.plainIdeaRisk({}, null).cards.find(c => c.label === 'Cash per lot').value, 'UNKNOWN');
  assert.ok(!F.plainIdeaRisk({}, null).cards.some(c => c.label === '1 R'));
  for (const t of [p.sentence, r.sentence, ...Object.values(F.PLAIN_TERMS)]) assert.doesNotMatch(t, ADVICE);
});
