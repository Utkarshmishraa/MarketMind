// 8 Oct 2026 (live-demo rule): the Orchestrator desk never shows TEST / replay / demo data while the market is live.
// One shared gate (desk-format.js testGate) decides from GET /api/orchestrator/test-mode; desk v2, the classic
// ideas view and the Review "Show TEST data" button all use it, so the TEST switch is disabled with the reason in
// market hours and enabled (and labelled TEST) outside them.
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const F = require('../orchestrator/dashboard/desk-format.js');

const DIR = path.join(__dirname, '..', 'orchestrator', 'dashboard');
const src = name => fs.readFileSync(path.join(DIR, name), 'utf8');

const LIVE = {enabled: true, active: false, available: false, market_live: true, reason: 'MARKET_SESSION_LIVE',
  disabled_reason: 'TEST data is off while the market session is live (pre-open to the F&O close, or an unverified session). It switches on again after the close.',
  label: 'TEST / HISTORICAL REPLAY', market_session: 'ACTIVE'};
const CLOSED = {enabled: true, active: true, available: true, market_live: false, reason: 'ENABLED', disabled_reason: null,
  label: 'TEST / HISTORICAL REPLAY', market_session: 'POST_MARKET'};

test('market live: TEST data unavailable, with the reason for the disabled switch', () => {
  const g = F.testGate(LIVE);
  assert.equal(g.available, false);
  assert.match(g.reason, /market session is live/);
});

test('outside market hours: TEST data available and labelled', () => {
  const g = F.testGate(CLOSED);
  assert.equal(g.available, true);
  assert.equal(g.reason, '');
  assert.equal(g.label, 'TEST / HISTORICAL REPLAY');
  assert.match(F.TEST_TITLE, /REPLAY \/ TEST DATA/);
});

test('fails closed: no status, a broken body or an older server that is merely enabled is NOT available', () => {
  for (const s of [null, undefined, 'x', {}]) assert.equal(F.testGate(s).available, false);
  assert.equal(F.testGate({enabled: true, active: false, reason: 'MARKET_SESSION_LIVE'}).available, false);
  assert.match(F.testGate({enabled: true, active: false, reason: 'MARKET_SESSION_LIVE'}).reason, /market session live/);
  assert.equal(F.testGate({enabled: true, active: true}).available, true);   // older server: active is the flag
});

test('desk v2: the TEST switch is driven by the gate (disabled + reason in market hours; auto-off)', () => {
  const s = src('desk-v2.js');
  assert.match(s, /bTest\.disabled = !g\.available; bTest\.title = g\.available \? F\.TEST_TITLE : g\.reason;/);
  assert.match(s, /ui\.test = Boolean\(on && F\.testGate\(data\.testMode\)\.available\)/);
  assert.match(s, /if \(!F\.testGate\(d\)\.available && ui\.test\) setTest\(false\)/);
  assert.doesNotMatch(s, /ui\.test = Boolean\(on && data\.testMode\?\.enabled\)/);   // the old "enabled is enough" rule
  // T-1607: the banner words live in ONE shared builder (desk-view.js testBanner); both Desks call it, none copies it
  assert.match(s, /V\.testBanner\(data\.testMode\)/);
  assert.doesNotMatch(s, /TEST DATA · /);
  const V = require('../orchestrator/dashboard/desk-view.js');
  const line = V.testBanner({label: 'TEST / HISTORICAL REPLAY', replay: {default_sessions: ['2026-10-20']}});
  assert.match(line, /^TEST DATA · TEST \/ HISTORICAL REPLAY \(2026-10-20\) · never forwarded, never approvable/);
  assert.match(V.testBanner(null), /^TEST DATA · replay \(\)/);   // no status: still labelled TEST DATA
  assert.match(fs.readFileSync(path.join(__dirname, '..', 'web', 'components', 'desk', 'DeskTools.jsx'), 'utf8'), /V\.testBanner\(test\.mode\)/);
});

test('Review: the gate, never "enabled" alone', () => {
  const rv = src('desk-review.js');
  // T-1607: one TEST runs view for both Desks (desk-review.js testRunsView): Show TEST data follows the gate
  assert.match(rv, /show: \{disabled: !gate\.available,/);
  assert.match(rv, /showBtn\.disabled = v\.show\.disabled;/);
  const R = require('../orchestrator/dashboard/desk-review.js');
  assert.equal(R.testRunsView(LIVE, false).show.disabled, true);
  assert.match(R.testRunsView(LIVE, false).show.title, /market session is live/);
  assert.equal(R.testRunsView(CLOSED, false).show.disabled, false);
});

// T-811: fb9f4599 (13 Oct, "Fail closed for unverified live signals", client spec t739-no-sample-chart) removed the
// sample CE / PE chart button entirely; the old assertions checked a server gate on a button that no longer exists.
test('UI sample charts are gone from the desk: no sample button or loader, and the release panel says so', () => {
  assert.doesNotMatch(src('index.html'), /sample-option-charts|Load sample CE \+ PE charts/);
  // T-1607: release readiness is desk-review.js releaseView (both Desks; release-ui.js is gone)
  assert.doesNotMatch(src('desk-review.js'), /sample-option-charts|data\.sample\.enabled/);
  const R = require('../orchestrator/dashboard/desk-review.js');
  const blocks = R.releaseView({mode: 'SHADOW', status: 'BLOCKED', sample: {market_session: 'CLOSED'}, gates: [], warning: 'SIMULATED warning.'});
  assert.match(blocks[blocks.length - 1].text, /Simulated UI samples are disabled\./);
});
