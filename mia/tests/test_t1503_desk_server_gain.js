// T-1503 (replaces the T-1477 Desk fallback): "Is the possible gain bigger than the possible loss?" is answered once, by the
// server (orchestrator/ideas/plain_facts.q_gain_vs_loss measures the card's own entry, stop and targets on the configured
// basis when the gate did not). The Desk shows that answer as it comes: no second reward:risk calculation in the browser.
// Old code (480aa57c): the Desk replaced a grey server answer with its own figure from /ideas/config. SIMULATED data.
// Run: node --test mia/tests/test_t1503_desk_server_gain.js
const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const M = require('../orchestrator/dashboard/desk-model.js');

const DASH = path.join(__dirname, '..', 'orchestrator', 'dashboard');
const card = gain => ({
  category: 'OPTION_IDEA', status: 'PENDING_APPROVAL',
  payload: {idea_id: 'i-sim', event_type: 'NEW_IDEA', kind: 'OPTION', price: 43.05, detail: {stop: 37, targets: [47.2, 51, 54.95]},
    contract: {tradingsymbol: 'SIMULATED360ONE', lot_size: 500, option_type: 'CE'}},
  plain: {q: [['GREEN', 'Yes: made Rs 10 per lot'], gain, ['GREEN', 'Yes'], ['GREEN', 'Yes']], next: '', rs: [-3025, 2075, 3975, 2]}});
const gainOf = src => M.plainOf(src, null).answers.find(a => a.id === 'gain_vs_loss');

test("the server's gain answer is shown verbatim, whatever its colour", () => {
  for (const [colour, text, tone] of [['AMBER', 'Risk Rs 3,025 to make Rs 3,975 (second target)', 'care'],
    ['RED', 'No: risk Rs 3,025 to make Rs 2,075 (first target)', 'bad'],
    ['GREY', 'Unknown: levels missing', 'unk']]) {
    const a = gainOf(card([colour, text]));
    assert.equal(a.text, text); assert.equal(a.colour, colour); assert.equal(a.tone, tone);
  }
});

test('the full detail form is shown verbatim with its basis', () => {
  const src = {...card(['GREY', 'x']), plain: {questions: [{id: 'gain_vs_loss', colour: 'GREY', answer_text: 'Unknown: levels missing',
    basis: 'unknown: entry or stop missing on this card'}], rupees: {at_stop: null, at_t1: 2075}}};
  const a = gainOf(src);
  assert.equal(a.text, 'Unknown: levels missing'); assert.equal(a.basis, 'unknown: entry or stop missing on this card');
});

test('no reward:risk calculation remains in the Desk', () => {
  assert.equal(M.rewardRiskOf, undefined);
  assert.equal('rr' in M.plainOf(card(['GREY', 'Unknown: levels missing']), null), false);
  const model = fs.readFileSync(path.join(DASH, 'desk-model.js'), 'utf8');
  const v2 = fs.readFileSync(path.join(DASH, 'desk-v2.js'), 'utf8');
  assert.doesNotMatch(model, /rewardRiskOf|RR_TARGET_WORDS/);
  assert.doesNotMatch(v2, /money-rr|plainOf\([^)]*limits/);
});

// T-1522: the card's reward:risk is the server's figure (router reward_risk, the gate's basis); without it the Desk shows
// none and never measures one to T1 itself. Old code: levelsOfItem fell back to |T1 - entry| / |entry - stop| (0.69).
test('levelsOfItem shows the server reward:risk only', () => {
  const src = card(['GREY', 'x']);
  assert.equal(M.levelsOfItem(src, null).rr, null);
  assert.equal(M.levelsOfItem(src, null).rrUsed, null);
  const served = {...src, reward_risk: 1.31, rr_used: 'T2'};
  assert.equal(M.levelsOfItem(served, null).rr, 1.31);
  assert.equal(M.levelsOfItem(served, null).rrUsed, 'T2');
});
