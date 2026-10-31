// 8 Oct 2026 (live-demo rule): the Orchestrator desk never shows TEST / replay / demo data while the market is live.
// One shared gate (desk-format.js testGate) decides from GET /api/orchestrator/test-mode; desk v2, the classic
// ideas view and the Review "Show TEST data" button all use it, so the TEST switch is disabled with the reason in
// market hours and enabled (and labelled TEST) outside them.
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const F = require('../web/lib/desk-logic/desk-format.js');

const DIR = path.join(__dirname, '..', 'web', 'lib', 'desk-logic');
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

test('Review › Test a day: the gate, never "enabled" alone; a finished run is shown on the desk only through it', () => {
  const R = require('../web/lib/desk-logic/desk-review.js');
  const body = {configured: true, days: ['2026-10-22'], freeze: {held: false, start: '08:15', end: '15:45'},
    runs: [{run_id: 'r1', session: '2026-10-22', state: 'DONE', window: {start: '2026-10-22T09:15:00+05:30', end: '2026-10-22T09:17:00+05:30'}}]};
  assert.equal(R.testDayView(body, LIVE, false).run.disabled, true);
  assert.match(R.testDayView(body, LIVE, false).run.title, /market session is live/);
  assert.equal(R.testDayView(body, LIVE, false).rows[0].canShow, false);
  assert.equal(R.testDayView(body, CLOSED, false).run.disabled, false);
  assert.equal(R.testDayView(body, CLOSED, false).rows[0].canShow, true);
  assert.equal(R.testDayView({...body, freeze: {held: true, start: '08:15', end: '15:45'}}, CLOSED, false).run.disabled, true);
  assert.equal(R.testDayView(body, CLOSED, true).run.title, 'Read-only here: run it on the desk PC');
  assert.deepEqual(R.testDaySteps(body.runs[0].window).map(t => new Date(t).toISOString()),
    ['2026-10-22T03:45:00.000Z', '2026-10-22T03:46:00.000Z', '2026-10-22T03:47:00.000Z']);
  assert.deepEqual(R.testDaySteps(null), []);
});

