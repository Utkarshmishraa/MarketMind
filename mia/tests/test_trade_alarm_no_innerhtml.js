// T-455 (13c, desk review 7 Oct #10): trade-alarm.js builds its icon without innerHTML, and the early-exit label says
// what the warning is (review the position, not a stop) instead of quoting a study result.
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const path = require('node:path');

const dash = path.join(__dirname, '..', 'orchestrator', 'dashboard');
const read = f => fs.readFileSync(path.join(dash, f), 'utf8');

test('trade-alarm.js has no innerHTML', () => {
  assert.doesNotMatch(read('trade-alarm.js'), /innerHTML/);
  // T-909: its speaker icon (the only node it built with createElementNS) went with its speaker button
  assert.match(read('trade-alarm.js'), /document\.createElement\('aside'\)/);
});

test('early-exit label says review the position, not a stop, and drops the "lost R" claim', () => {
  for (const f of ['alerts-fx.js', 'ideas-view.js']) {
    const src = read(f);
    assert.doesNotMatch(src, /lost R/, f);
    assert.match(src, /Early-exit warning: review the position \(not a stop; uncalibrated\)/, f);
  }
});
