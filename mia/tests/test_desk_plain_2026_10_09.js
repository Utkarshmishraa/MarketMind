// 9 Oct 2026 clarity pass (user: "numbers floating everywhere; an inexperienced trader should understand by looking"):
// the desk's plain layer (desk-format.js plainPosition / plainIdea / plainIdeaRisk). One sentence, labelled
// key figures and a price ladder from figures the case file already shows; UNKNOWN stays UNKNOWN; no advice words.
// Fixtures: SIMULATED positions / ideas.
const assert = require('node:assert/strict');
const path = require('node:path');
const {test} = require('node:test');
const F = require(path.join(__dirname, '../web/lib/desk-logic/desk-format.js'));

const ADVICE = /\b(approve|you should|recommend|place (an|the) order|size up)\b/i;

test('open position: sentence, the loss at the stop in ₹ (no personal 1R, T-924), the ladder highest first', () => {
  const pos = {side: 'BUY', quantity: 65, lots: 1, lot_size: 65, avg_price: 100, ltp: 112, pnl: 780, stop: 90, current_stop: 90, targets: [130, 150], r_multiple_now: 1.2};
  const p = F.plainPosition(pos, {oneR: 6000});   // an old caller's oneR is ignored (T-882 / T-924)
  assert.equal(p.sentence, 'You bought 1 lot (65 qty) at ₹100.00 (average). It is now ₹112.00 — open profit ₹780 before charges (+1.20 trade R).');
  assert.equal(p.risk.text, 'If the price falls to the stop ₹90.00, you lose about ₹650 before charges.');
  const withLeg = F.plainPosition(pos, {oneR: 6000, leg: {pnl_at_stop: -724.5}});
  assert.match(withLeg.risk.text, /you lose about ₹724\.5 including charges\.$/);
  assert.deepEqual(p.ladder.map(r => [r.label, r.value, r.rupees]), [['Target 2', '150.00', '+₹3,250'], ['Target 1', '130.00', '+₹1,950'], ['Now', '112.00', '+₹780'], ['Entry', '100.00', ''], ['Stop', '90.00', '−₹650']]);
  const sold = F.plainPosition({...pos, side: 'SELL', stop: 110, current_stop: 110, ltp: 95, pnl: 325}, {oneR: 6000});
  assert.match(sold.sentence, /^You sold 1 lot/);
  assert.match(sold.risk.text, /^If the price rises to the stop ₹110\.00/);
});

test('open position without a stop or a price: UNKNOWN in words, never zero', () => {
  const p = F.plainPosition({side: 'BUY', quantity: 65, avg_price: 71.35, pnl: null});
  assert.equal(p.risk.text, 'No stop is set, so the possible loss cannot be measured and no stop alert can fire.');
  assert.equal(p.risk.unknown, true);
  assert.match(p.sentence, /The price now is UNKNOWN\./);
  assert.equal(p.cards.find(c => c.label === 'Stop ₹').value, 'UNKNOWN');
  assert.equal(p.cards.find(c => c.label === 'Trade R now').value, 'UNKNOWN');
  const stale = F.plainPosition({side: 'BUY', quantity: 65, avg_price: 100, ltp: 104, pnl: 260, stop: 90}, {stale: true, asOf: '11:02:10'});
  assert.match(stale.sentence, /The last price was ₹104\.00 \(STALE as of 11:02:10\)/);
  assert.equal(stale.cards.find(c => c.label === 'P&L now').tone, 'stale', 'a stale P&L is never coloured up/down');
});

test('idea: the entry condition in words, per-lot rupees, advisory risk; no approve / order wording', () => {
  const p = F.plainIdea({entry: 100, stop: 80, targets: [130, 150], lot: 65, option: true});
  assert.equal(p.sentence, 'The idea: enter only if the premium trades above ₹100.00. Stop ₹80.00, first target ₹130.00. If the stop is hit, 1 lot loses about ₹1,300 before charges.');
  assert.equal(p.cards.find(c => c.label === 'Stop ₹').sub, '−₹1,300 per lot');
  const r = F.plainIdeaRisk({loss_per_lot_all_in: 1432.9, loss_per_lot_all_in_r: 0.24, lots_that_fit: 1, worst_case_per_lot: 6512.4}, 6000);
  assert.equal(r.sentence, 'With 1 lot, if the stop is hit you lose about ₹1,432.9 including charges and slippage.');
  assert.equal(r.cards.find(c => c.label === 'Lots that fit').sub, 'advisory only');
  // T-882: no '1 R' key card (no personal risk budget); the facts card is the cash one lot costs
  assert.equal(F.plainIdeaRisk({}, null).cards.find(c => c.label === 'Cash per lot').value, 'UNKNOWN');
  assert.ok(!F.plainIdeaRisk({}, null).cards.some(c => c.label === '1 R'));
  for (const t of [p.sentence, r.sentence, ...Object.values(F.PLAIN_TERMS)]) assert.doesNotMatch(t, ADVICE);
});
