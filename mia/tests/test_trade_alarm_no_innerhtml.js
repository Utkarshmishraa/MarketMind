// T-455 (13c, desk review 7 Oct #10): the early-exit label says what the warning is (review the position, not a stop)
// instead of quoting a study result. (T-1645: trade-alarm.js, whose icon this also checked, is deleted with the old Desk.)
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const path = require('node:path');

const dash = path.join(__dirname, '..', 'orchestrator', 'dashboard');
const read = f => fs.readFileSync(path.join(dash, f), 'utf8');

test('early-exit label says review the position, not a stop, and drops the "lost R" claim', () => {
  for (const f of ['alerts-fx.js']) {
    const src = read(f);
    assert.doesNotMatch(src, /lost R/, f);
    assert.match(src, /Early-exit warning: review the position \(not a stop; uncalibrated\)/, f);
  }
});
