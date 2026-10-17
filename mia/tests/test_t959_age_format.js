'use strict';
const assert = require('node:assert/strict');
const test = require('node:test');
const F = require('../orchestrator/dashboard/desk-format.js');

test('T-959 client and dashboard age labels share the same fixed-clock wording', async () => {
  const client = await import('../athena/app/client/lib/ist-format.js');
  const now = Date.parse('2026-10-17T12:00:00Z');
  const cases = [[45, '45 s'], [100, '2 min'], [7000, '1 h 57 min'], [90000, '16 Oct']];
  for (const [seconds, expected] of cases) {
    assert.equal(client.ageLabel(seconds, now), expected, `client age ${seconds}`);
    assert.equal(F.ageLabel(seconds, now), expected, `dashboard age ${seconds}`);
  }
});