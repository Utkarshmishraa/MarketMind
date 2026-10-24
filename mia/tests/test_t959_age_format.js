'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const F = require('../web/lib/desk-logic/desk-format.js');

const ROOT = path.resolve(__dirname, '..', '..');
const FORMATTERS = [
  'mia/web/lib/desk-logic/desk-model.js',
  'mia/web/lib/desk-logic/desk-view.js',
  'mia/web/lib/desk-logic/desk-watch.js',
  'mia/web/lib/desk-logic/context-panel.js',
];

test('T-959 Desk age thresholds live in desk-format.js', () => {
  const legacy = /(?:\bs|\bsec|\bseconds|\bv)\s*<\s*(?:60|90|120|3600|5400|7200)\s*\?\s*`/g;
  const duplicates = FORMATTERS.flatMap(file => {
    const source = fs.readFileSync(path.join(ROOT, file), 'utf8');
    return [...source.matchAll(legacy)].map(match => `${file}:${source.slice(0, match.index).split('\n').length}`);
  });
  assert.deepEqual(duplicates, []);
});

test('T-959 client and dashboard age labels share the same fixed-clock wording', async () => {
  const client = await import('../web/lib/ist-format.js');
  const now = Date.parse('2026-10-17T12:00:00Z');
  const cases = [[45, '45 s'], [100, '1 min'], [179, '2 min'], [7000, '1 h 56 min'], [90000, '16 Oct']];   // T-1524: floored
  for (const [seconds, expected] of cases) {
    assert.equal(client.ageLabel(seconds, now), expected, `client age ${seconds}`);
    assert.equal(F.ageLabel(seconds, now), expected, `dashboard age ${seconds}`);
  }
});
