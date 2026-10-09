// FT-42 (T-292): the old desk's backtest line never shows a T1 rate from fewer than 20 trades ("n 1 · T1 100%").
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const path = require('node:path');

test('T1 rate needs n >= 20, otherwise "too few to judge"', () => {
  const src = fs.readFileSync(path.join(__dirname, '..', 'orchestrator', 'dashboard', 'ideas-view.js'), 'utf8');
  assert.match(src, /\(v\.n \?\? 0\) < 20 \? `too few to judge \(n=\$\{v\.n \?\? 0\}\)`/);
});
