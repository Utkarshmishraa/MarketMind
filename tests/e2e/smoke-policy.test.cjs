const assert = require('node:assert/strict');
const test = require('node:test');
const {isExpectedOptional503Failure} = require('./smoke-policy.cjs');

test('only local optional watch GET 503s are ignored by the browser smoke', () => {
  assert.equal(isExpectedOptional503Failure('503 GET http://127.0.0.1:55980/api/orchestrator/watch/catalogue'), true);
  assert.equal(isExpectedOptional503Failure('503 GET http://127.0.0.1:55980/api/orchestrator/watch/chart?instrument_token=256265'), true);
  assert.equal(isExpectedOptional503Failure('500 GET http://127.0.0.1:55980/api/orchestrator/watch/chart'), false);
  assert.equal(isExpectedOptional503Failure('503 POST http://127.0.0.1:55980/api/orchestrator/watch/chart'), false);
  assert.equal(isExpectedOptional503Failure('503 GET http://127.0.0.1:55980/api/orchestrator/ideas'), false);
  assert.equal(isExpectedOptional503Failure('503 GET http://example.com/api/orchestrator/watch/chart'), false);
});
