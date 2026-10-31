// 2026-10-07 desk-trader review MUST-FIX items 1 and 2 (SIMULATED alert groups; never market or approval evidence).
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {test} = require('node:test');
const root = path.join(__dirname, '..', 'ideas');   // T-2508: the orchestrator service folder is ideas
const DESK = path.join(__dirname, '..', 'web', 'lib', 'desk-logic');

// item 1 (the old layout's Alerts/day cap in alerts-panel.js) was retired with that layout on 21 Oct.
test('item 2: no "use LIMIT orders" or "(limit)" buy-above wording; buy-above says stop-limit', () => {
  const messages = fs.readFileSync(path.join(root, 'ideas', 'messages.py'), 'utf8');
  const files = [path.join(root, 'ideas', 'messages.py'), ...fs.readdirSync(DESK).filter(f => /\.(js|json|html)$/.test(f)).map(f => path.join(DESK, f))];
  for (const f of files) assert.doesNotMatch(fs.readFileSync(f, 'utf8'), /use LIMIT orders|Prefer limit orders/i, path.basename(f));
  assert.doesNotMatch(messages, /\{verb\} \{money\(event\.price\)\} \(limit\)/);
  assert.match(messages, /stop-limit: trigger/);
});
