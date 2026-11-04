'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const F = require('../web/lib/desk-logic/desk-format.js');

const ROOT = path.resolve(__dirname, '..', '..');
const TARGETS = [
  'core/web/lib/desk-logic/alerts-fx.js',
  'core/web/lib/desk-logic/desk-model.js',
  'core/web/lib/desk-logic/desk-review.js',
  'core/web/lib/desk-logic/desk-ai.js',
  'core/web/lib/desk-logic/desk-watch.js',
];

test('T-960 dashboard files use desk-format.js for every visible time', () => {
  const violations = TARGETS.flatMap(file => {
    const source = fs.readFileSync(path.join(ROOT, file), 'utf8');
    const calls = [...source.matchAll(/toLocaleTimeString\s*\(|toLocaleDateString\s*\(|Intl\.DateTimeFormat|hour12\s*:|hourCycle\s*:/g)];
    return calls.map(match => `${file}:${source.slice(0, match.index).split('\n').length}`);
  });
  assert.deepEqual(violations, []);
});

test('the shared dashboard clock uses h23 and renders just after midnight as 00:05', () => {
  const source = fs.readFileSync(path.join(ROOT, 'core/web/lib/desk-logic/desk-format.js'), 'utf8');
  assert.match(source, /hourCycle:\s*'h23'/);
  assert.doesNotMatch(source, /hour12\s*:/);
  assert.equal(F.istClock('2026-10-16T18:35:00Z'), '00:05');
  assert.equal(F.istClock(Date.parse('2026-10-16T18:35:00Z')), '00:05');
});
