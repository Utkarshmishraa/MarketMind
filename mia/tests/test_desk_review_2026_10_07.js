// 2026-10-07 desk-trader review MUST-FIX items 1 and 2 (SIMULATED alert groups; never market or approval evidence).
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {test} = require('node:test');
const root = path.join(__dirname, '..', 'orchestrator');
// T-811: LF-normalised so the source regexes also hold on a Windows (CRLF) checkout.
const lf = file => fs.readFileSync(file, 'utf8').replace(/\r\n/g, '\n');
const ideasView = lf(path.join(root, 'dashboard', 'ideas-view.js'));
const alertsPanel = lf(path.join(root, 'dashboard', 'alerts-panel.js'));

test('item 1: the Alerts/day cap never hides alerts about the user\'s own open / taken trades', () => {
  const src = /function capEligible\(g\) \{.*\}\n/.exec(alertsPanel);
  assert.ok(src, 'capEligible helper present');
  const capEligible = new Function(`${src[0]}; return capEligible;`)();
  for (const ev of ['TARGET_1_HIT', 'STOP_TRAILED', 'EARLY_EXIT_WARNING', 'STOP_HIT']) {
    assert.equal(capEligible({latest: {event_type: ev, position_id: 'P1'}}), false, ev);
    assert.equal(capEligible({latest: {event_type: ev, category: 'PERSONAL_TRADE'}}), false, ev);
    assert.equal(capEligible({latest: {event_type: ev, category: 'TRADE'}}), false, ev);
  }
  assert.equal(capEligible({latest: {event_type: 'ACTIVATED', category: 'IDEA'}}), true);
  // both the slot count and the collapse decision go through the helper
  assert.match(alertsPanel, /g\.tier === 'action' && isToday\(g\) && capEligible\(g\)\)\.sort/);
  assert.match(alertsPanel, /isToday\(g\) && capEligible\(g\) && !capSlots\.has\(g\.id\)\) capped\.push/);
});

test('item 2: no "use LIMIT orders" or "(limit)" buy-above wording; buy-above says stop-limit', () => {
  const messages = fs.readFileSync(path.join(root, 'ideas', 'messages.py'), 'utf8');
  const files = [path.join(root, 'ideas', 'messages.py'), ...fs.readdirSync(path.join(root, 'dashboard')).filter(f => /\.(js|json|html)$/.test(f)).map(f => path.join(root, 'dashboard', f))];
  for (const f of files) assert.doesNotMatch(fs.readFileSync(f, 'utf8'), /use LIMIT orders|Prefer limit orders/i, path.basename(f));
  assert.doesNotMatch(messages, /\{verb\} \{money\(event\.price\)\} \(limit\)/);
  assert.match(messages, /stop-limit: trigger/);
});
