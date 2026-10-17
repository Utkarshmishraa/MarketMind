// T-934: populated Desk words stay readable when a scan score is absent.
const assert = require('node:assert/strict');
const path = require('node:path');
const F = require(path.join(__dirname, '../orchestrator/dashboard/desk-format.js'));

const pick = F.plainPick({symbol: 'SIMSTK1', side: 'SELL', status: 'WATCHING',
  trigger: {kind: '20D_LOW', level: 95}, levels: {entry: 95, stop: 100, targets: [85]}});
const score = pick.cards.find(card => card.label === 'Score');
assert.equal(score.value, 'not scored yet');
assert.equal(score.sub, 'not scored yet');
