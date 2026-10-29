// 9 Oct 2026 clarity pass (user: "numbers floating everywhere; an inexperienced trader should understand by looking"):
// the desk's plain layer (desk-format.js plainClosed / plainPosition / plainIdea / plainIdeaRisk). One sentence, labelled
// key figures and a price ladder from figures the case file already shows; UNKNOWN stays UNKNOWN; no advice words.
// Fixtures: the Tracker record of the live 8 Oct NIFTY 13 OCT 22550 PE leg and SIMULATED positions / ideas.
const assert = require('node:assert/strict');
const path = require('node:path');
const {test} = require('node:test');
const F = require(path.join(__dirname, '../web/lib/desk-logic/desk-format.js'));

const REC = {
  id: '6403088057399cfd', tradingsymbol: 'NIFTY26O1322550PE', exchange: 'NFO', name: 'NIFTY 13th w OCT 22550 PE', display_name: 'NIFTY 13th w OCT 22550 PE',
  kind: 'OPTION', underlying: 'NIFTY', expiry: '2026-10-13', strike: 22550.0, option_type: 'PE', side: 'BUY', quantity: 260, lots: 1, lot_size: 65,
  avg_price: 189.9, anchor_entry: 192.0, realised: 18934.5, opened_at: '2026-10-08T05:13:10+00:00', opened_at_basis: 'FIRST_FILL', status: 'CLOSED',
  closed_at: '2026-10-08T05:59:47+00:00', exit_price: 262.725, levels: {status: 'AVAILABLE', stop: 139.0, targets: [230.0, 270.0, 310.0]},
  events: [], user_plan: null, risk_inputs: {status: 'CLOSED', realised_gross: 18934.5, charges: 295.02},
  // T-647: the T-620 per-leg P&L contract the Review card reads (as /personal/closed passes it)
  pnl_contract: 'TRACKER_PNL_CONTRACT_V1', gross_since_entry: 18934.5, charges_since_entry: 295.02, net_since_entry: 18639.48,
  // T-1813: the Tracker's trade R of the leg (personal_trades.closed_r): average entry 189.90 − stop 139.00 = 50.90 per unit
  r_multiple: 1.43, r_gross: 1.43, r_net: 1.41, r_stop: 139.0, r_stop_source: 'MIA_RULE', r_anchor: 189.9, risk_per_unit: 50.9,
};
const ADVICE = /\b(approve|you should|recommend|place (an|the) order|size up)\b/i;

test('closed trade: the user\'s example sentence, net after charges and trade R; key figures in a fixed order', () => {
  // the leg's Tracker figures (T-1935: the Review card that used to pass them on is deleted; nothing drew it)
  const rv = {name: 'NIFTY 13 OCT 22550 PE (weekly)', net: REC.net_since_entry, charges: REC.charges_since_entry, tradeR: REC.r_multiple, rNet: REC.r_net, stop0: REC.r_stop};
  const p = F.plainClosed({name: rv.name, side: REC.side, qty: REC.quantity, lot: REC.lot_size, entry: REC.avg_price, exit: REC.exit_price, gross: REC.realised,
    net: rv.net, charges: rv.charges, tradeR: rv.tradeR, rNet: rv.rNet, stop0: rv.stop0, targets: REC.levels.targets, openedAt: REC.opened_at, closedAt: REC.closed_at});
  assert.equal(p.sentence, `You bought 4 lots (260 qty) of NIFTY 13 OCT 22550 PE (weekly) at ₹189.90 and sold at ₹262.73 — profit ₹18,639.48 after charges (+${rv.rNet.toFixed(2)} trade R).`);
  assert.deepEqual(p.cards.map(c => c.label), ['Entry ₹', 'Exit ₹', 'Stop at entry ₹', 'P&L', 'Trade R']);
  assert.equal(p.cards[3].value, '+₹18,639');
  assert.equal(p.cards[3].tone, 'up');
  assert.match(p.cards[3].sub, /after ₹295\.02 charges/);
  assert.deepEqual(p.ladder.map(r => r.label), ['Target 2', 'Exit', 'Target 1', 'Entry', 'Stop at entry']);
  assert.equal(p.ladder.find(r => r.label === 'Stop at entry').rupees, '−₹13,234');   // (139 − 189.9) × 260, before charges
  assert.doesNotMatch(p.sentence, ADVICE);
});

test('closed trade without a side or charges: never guesses "bought"; UNKNOWN stays UNKNOWN with its reason', () => {
  const p = F.plainClosed({name: 'X', entry: 120, exit: 101.5, gross: -1200, rUnknown: 'the stop at entry is not in the closed-trade data'});
  assert.equal(p.sentence, 'This trade went in at ₹120.00 and out at ₹101.50 — loss ₹1,200 before charges (charges UNKNOWN; trade R UNKNOWN: the stop at entry is not in the closed-trade data).');
  assert.equal(p.cards.find(c => c.label === 'Stop at entry ₹').value, 'UNKNOWN');
  assert.equal(p.ladder, null, 'fewer than three prices: no ladder');
});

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
