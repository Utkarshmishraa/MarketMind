// T-871 (owner 16 Oct: "Equity should tell which stock to buy only, with SL, target and vision like short term long
// term"): the Equity tab offers no SELL, and each horizon has one honest name (Flash = 0-10 sessions, positional: the
// old label 'FLASH (intraday)' was wrong; Short Term = 1-3 months). SIMULATED rows.
const assert = require('node:assert/strict');
const path = require('node:path');
const {test} = require('node:test');
const M = require(path.join(__dirname, '../orchestrator/dashboard/desk-model.js'));

test('horizons: Flash is SHORT TERM (0-10 sessions), never intraday; Short Term is POSITIONAL (1-3 months)', () => {
  assert.equal(M.horizonOf({payload: {detail: {horizon: 'FLASH'}}}, null, null), 'SHORT TERM (0-10 sessions)');   // old: 'FLASH (intraday)'
  assert.equal(M.horizonOf({payload: {detail: {horizon: 'SHORT_TERM'}}}, null, null), 'POSITIONAL (1-3 months)');
  assert.equal(M.horizonOf({message: 'We are converting this to Short Term (POSITIONAL 1-3 months).'}, null, null), 'POSITIONAL (1-3 months)');
  assert.doesNotMatch(M.horizonOf({payload: {detail: {horizon: 'FLASH'}}}, null, null), /intraday|long term/i);
});
