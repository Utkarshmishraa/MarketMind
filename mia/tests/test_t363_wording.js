// T-363 (audit W3-S wording list, D-006, D-009): no certainty / enforcement / conviction wording in the Orchestrator dashboard
// or in the outbound message builders. Source-text scan (SIMULATED nothing: it reads files). Negations such as
// "no statistical edge" are allowed through the lookbehind in the patterns.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {test} = require('node:test');
const root = path.join(__dirname, '..', 'orchestrator');
const dashDir = path.join(root, 'dashboard');
const files = [...fs.readdirSync(dashDir).filter(f => /\.(js|json|html|css)$/.test(f)).map(f => path.join(dashDir, f)),
  path.join(root, 'ideas', 'messages.py')];
const FORBIDDEN = [
  /enter the trade now/i, /trade activated/i, /potential returns?/i, /conviction/i, /strong buy/i, /strong sell/i,
  /(?<!no )statistical edge/i, /high.probability/i, /(?<!not )guarantee/i, /sure.?shot/i, /Backtest evidence is present/,
  /risk-gate ceilings still decide/i, /Risk gate PASS/, /certainty\s*\d/i, /\bPROVEN\b(?<!UNPROVEN)/,
];
test('no forbidden certainty / conviction / enforcement strings in the dashboard or message builders', () => {
  const hits = [];
  for (const f of files) {
    const text = fs.readFileSync(f, 'utf8');
    for (const re of FORBIDDEN) { const m = re.exec(text); if (m) hits.push(`${path.basename(f)}: ${m[0]}`); }
  }
  assert.deepEqual(hits, []);
});
test('outbound messages keep the evidence status and "Education, not advice"', () => {
  const text = fs.readFileSync(path.join(root, 'ideas', 'messages.py'), 'utf8');
  assert.match(text, /UNPROVEN/); assert.match(text, /Education, not advice/); assert.match(text, /ENTRY LEVEL REACHED/);
});
test('the approval card shows a real risk verdict and never a green PASS with unavailable checks', () => {
  const text = fs.readFileSync(path.join(dashDir, 'ideas-view.js'), 'utf8');
  assert.match(text, /function gateVerdict/); assert.match(text, /UNAVAILABLE/); assert.match(text, /INCOMPLETE/);
  assert.match(text, /LOSES MONEY in MIA's own backtest/);
});
