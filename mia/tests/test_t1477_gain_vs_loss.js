// T-1477 (design review 23 Oct 2026, proposal 1): the Desk "Four questions" said "Gain bigger than loss? Unknown: levels
// missing" while the same card carried entry, stop and targets and the Money card showed their rupees. Root cause: the Desk
// printed the server's answer as it came; the server words it only from the risk gate's reward:risk check or the row's
// reward_risk field, which a card can lack while its payload still has the levels the rupees come from. The Desk now answers
// from the card's own levels when the server could not; "Unknown" stays only when a level is missing. SIMULATED data.
// Run: node --test mia/tests/test_t1477_gain_vs_loss.js
const {test} = require('node:test');
const assert = require('node:assert/strict');
const M = require('../orchestrator/dashboard/desk-model.js');

// the live case of 23 Oct, shape of a /monitor?view=desk row (plain list form): E 43.05, SL 37.00, T1 47.20, T2 51.00,
// T3 54.95, lot 500; the server sent "Unknown: levels missing" with rupees -3025 / +2075 / +3975
const card = (detail, gain = ['GREY', 'Unknown: levels missing']) => ({
  category: 'OPTION_IDEA', status: 'PENDING_APPROVAL',
  payload: {idea_id: 'i-sim', event_type: 'NEW_IDEA', kind: 'OPTION', price: 43.05, detail,
    contract: {tradingsymbol: 'SIMULATED360ONE', lot_size: 500, option_type: 'CE'}},
  plain: {q: [['GREEN', 'Yes: made Rs 10 per lot'], gain, ['GREEN', 'Yes'], ['GREEN', 'Yes']], next: '', rs: [-3025, 2075, 3975, 2]}});
const FULL = {stop: 37, targets: [47.2, 51, 54.95]};
const gainOf = (src, limits) => M.plainOf(src, null, {limits}).answers.find(a => a.id === 'gain_vs_loss');

test('full levels: the answer is the reward:risk in rupees on the gate basis, never "levels missing"', () => {
  const t2 = gainOf(card(FULL), {rr_basis: 't2', min_risk_reward: 1.5});
  assert.doesNotMatch(t2.text, /Unknown|levels missing/);
  assert.equal(t2.text, 'Risk ₹3,025 to make ₹3,975 (second target)');   // 7.95 / 6.05 = 1.31: amber (1.0 up to the 1.5 minimum)
  assert.equal(t2.colour, 'AMBER'); assert.equal(t2.tone, 'care');
  assert.match(t2.basis, /Reward:risk 1\.31 to the second target/);
  const t1 = gainOf(card(FULL), {rr_basis: 't1', min_risk_reward: 1.5});
  assert.equal(t1.text, 'No: risk ₹3,025 to make ₹2,075 (first target)'); assert.equal(t1.colour, 'RED');   // 0.69
  assert.equal(gainOf(card(FULL), {rr_basis: 't1', min_risk_reward: 0.5}).colour, 'GREEN');
  // the Money card's one line beside the rupees
  assert.equal(M.plainOf(card(FULL), null, {limits: {rr_basis: 't2', min_risk_reward: 1.5}}).rr.short, 'gain 1.31× the loss');
});

test('a null stop (or no target) keeps the server Unknown', () => {
  assert.match(gainOf(card({stop: null, targets: [47.2, 51]}), {rr_basis: 't1', min_risk_reward: 1.5}).text, /^Unknown/);
  assert.equal(gainOf(card({stop: null, targets: [47.2, 51]}), {rr_basis: 't1'}).colour, 'GREY');
  assert.match(gainOf(card({stop: 37, targets: []}), {rr_basis: 't1'}).text, /^Unknown/);
  assert.equal(M.plainOf(card({stop: null, targets: [47.2]}), null, {}).rr, null);
});

test("the server's own answer wins when it has one", () => {
  const own = gainOf(card(FULL, ['GREEN', 'Yes: risk Rs 3,025 to make Rs 3,975 (second target)']), {rr_basis: 't2', min_risk_reward: 1.2});
  assert.equal(own.text, 'Yes: risk Rs 3,025 to make Rs 3,975 (second target)'); assert.equal(own.colour, 'GREEN');
});

test('basis t2 without a T2 falls back to the highest target; no minimum configured never shows green', () => {
  const r = M.rewardRiskOf(card({stop: 37, targets: [47.2]}), {at_stop: -3025, at_t1: 2075}, {rr_basis: 't2'});
  assert.equal(r.where, 'first target'); assert.equal(r.colour, 'RED');
  assert.equal(M.rewardRiskOf(card(FULL), {}, {rr_basis: 't2'}).colour, 'AMBER');
  assert.equal(M.rewardRiskOf(card(FULL), {}, {rr_basis: 'blended'}).where, 'the targets on average');
});
