// T-459 (alert-flow D10, D11): the segment chip never hides rows silently, and the Done lane says when it shows only the
// newest 200 inbox rows.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {test} = require('node:test');

const dash = path.join(__dirname, '..', 'orchestrator', 'dashboard');
require(path.join(dash, 'desk-format.js'));
const M = require(path.join(dash, 'desk-model.js'));
const FX = require(path.join(dash, 'alerts-fx.js'));
// The fixtures of the main desk-model test, reused as they are (SIMULATED data).
const T = fs.readFileSync(path.join(__dirname, 'test_t389_desk_model.js'), 'utf8');
const fixtures = T.slice(T.indexOf('const NOW ='), T.indexOf('const laneKeys'));
const {src, NOW, qItem} = new Function('M', `${fixtures}; return {src, NOW, qItem};`)(M);

test('approve lane counts the rows the F&O / Stocks chip hides', () => {
  const s = src();
  s.monitor.queue.items.push(qItem('S1', 4, {segment: 'STOCK', category: 'STOCK_IDEA'}), qItem('S2', 6, {segment: 'STOCK', category: 'STOCK_IDEA'}));
  const fno = M.buildDesk(s, {now: NOW, segment: 'FNO'}).lanes.find(l => l.id === 'approve');
  assert.equal(fno.segHidden, 2);
  assert.equal(fno.segOther, 'Stocks');
  const all = M.buildDesk(s, {now: NOW, segment: 'ALL'}).lanes.find(l => l.id === 'approve');
  assert.equal(all.segHidden, 0);
});

test('Ended today (T-612.4, was Done today) flags the 200-row history limit', () => {
  const history = Array.from({length: 200}, (_, i) => ({event_id: `h${i}`, status: 'REJECTED', event_at: new Date(NOW - i * 1000).toISOString()}));
  const done = M.buildDesk(src({history}), {now: NOW}).lanes.find(l => l.id === 'ended');
  assert.equal(done.historyCapped, true);
  assert.equal(M.buildDesk(src(), {now: NOW}).lanes.find(l => l.id === 'ended').historyCapped, false);
});

test('desk-v2.js shows both notes in the lane head count', () => {
  const v2 = fs.readFileSync(path.join(dash, 'desk-v2.js'), 'utf8');
  assert.match(v2, /` · \+\$\{lane\.segHidden\} in \$\{lane\.segOther\}`/);
  assert.match(v2, /lane\.segOther === 'other tabs' \? ` \+\$\{lane\.segHidden\}`/);   // T-603: the other tabs' rows of a lane, counted compactly (full text in the title)
  assert.match(v2, /lane\.historyCapped \? ' · newest 200 shown'/);
});

test('sound note explains runtime reasons a new-idea chime was suppressed', () => {
  const why = FX.chimeSuppressionReason;
  assert.equal(why({flood: true}), 'no chime: flood mode');
  assert.equal(why({muted: true}), 'no chime: sound is muted');
  assert.equal(why({quiet: true}), 'no chime: opening quiet window');
  assert.equal(why({audioReady: false}), 'no chime: enable browser sound');
  assert.equal(why({owner: false}), 'no chime: another tab owns sound');
  assert.equal(why({owner: true, rateAllowed: false}), 'no chime: sound rate limit');
  assert.equal(why({owner: true, rateAllowed: true, coalesced: false}), 'no chime: merged into the current sound batch');
  assert.equal(why({owner: true, rateAllowed: true, coalesced: true, played: false}), 'no chime: browser audio could not play');
});

test('runtime chime notes override a positive rank note on the pending idea row', () => {
  const fx = fs.readFileSync(path.join(dash, 'alerts-fx.js'), 'utf8');
  assert.match(fx, /if \(id && ideaChimeNotes\.has\(id\)\) return ideaChimeNotes\.get\(id\)/);
  assert.match(fx, /rememberIdeaChime\(loud, initialReason\)/);
  assert.match(fx, /rememberIdeaChime\(loud, chimeSuppressionReason\(\{rateAllowed: false\}\)\)/);
  assert.match(fx, /rememberIdeaChime\(loud, chimeSuppressionReason\(\{coalesced: false\}\)\)/);
});
