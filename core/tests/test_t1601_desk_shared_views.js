// T-1601 (part A): the pure pieces of the Review sections (desk-review.js outcomesView ... watchingView: one view, drawn
// by the React Desk's ReviewBlocks). T-2507: the NIFTY plan view moved to the Dashboard (the Desk links to it) and the
// Market context card is deleted (the Option strike context line replaces it), so their tests are gone with them.
// SIMULATED inputs only; fixed clock.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {test} = require('node:test');
const dash = path.join(__dirname, '../web/lib/desk-logic');
const R = require(path.join(dash, 'desk-review.js'));

test('Review views: results by day, why no alert, flaws, alert history, and watching as blocks (T-1923: the Where things moved map is deleted; T-1935: the views no screen drew are deleted)', () => {
  const out = R.outcomesView({session: 'SIMULATED', as_of: '2026-10-16T11:30:00+05:30', note: 'SIMULATED',
    summary: {counts: {triggered: 2, t1_before_stop: 1, entered: 1}, win_rate: 1, excluded_from_live: {SIMULATED: 2}},
    items: [{tradingsymbol: 'NIFTY26OCT25100CE', symbol: 'NIFTY', strike: 25100, option_type: 'CE', family: 'ORB', entry: 100, stop: 80, targets: [130], outcome: 'T1_BEFORE_STOP', entry_at: '2026-10-16T10:00:00+05:30', provenance: 'SIMULATED'},
      {tradingsymbol: 'SIMSTK1', symbol: 'SIMSTK1', outcome: 'NOT_ENTERED', triggered_at: '2026-10-16T10:05:00+05:30'}]}, '2026-10-16');
  assert.match(out.status, /^Session SIMULATED · updated 11:30 IST/);
  assert.equal(out.blocks[0].t, 'banner');
  const list = out.blocks.find(b => b.t === 'rlist');
  assert.equal(list.items[0].summary[1].text, 'NIFTY26OCT25100CE');
  assert.match(list.items[0].summary.find(c => c.href).href, /^\/chart\?symbol=NIFTY&kind=index&contract=NIFTY26OCT25100CE/);   // Part 9: one path
  assert.equal(list.items[1].t, 'fold');
  assert.equal(list.items[1].summary, '1 idea never reached an entry (no result)');
  const quiet = R.quietView({families: [{family: 'PULLBACK', ideas: 4, alerted: 1, held: 3, gate: {verdict: 'HOLD'}, verdict: 'held'}], as_of: '2026-10-16T11:30:00+05:30'}, '2026-10-16');
  assert.deepEqual(quiet.blocks[0].rowData, [{family: 'PULLBACK'}]);
  assert.deepEqual(quiet.blocks[0].rows[0].slice(1), ['4', '1', '3', 'HOLD', 'held']);
  assert.equal(R.quietView({state: 'UNAVAILABLE', reason: 'x'}).status, null);
  const flaws = R.flawsView({status: 'OK', label: 'PAPER', sessions: ['2026-10-21'], chains: 5, tags: [{tag: 'WICK_ACTIVATION', kind: 'TUNABLE', meaning: 'm', chains: {TAGGED: 1, CLEAR: 1, UNAVAILABLE: 0}, unavailable_reasons: [{n: 2, reason: 'r'}], tagged: null, untagged: null}], candidates: {}});
  // T-2532: the status on the face is short; the span and the repeats rule are its tooltip
  assert.equal(flaws.status, 'PAPER · 5 alerts');
  assert.equal(flaws.statusTitle, 'PAPER · 2026-10-21 · 5 alerts (repeats counted once)');
  const cards = flaws.blocks[0];
  assert.equal(cards.testid, 'flaw-cards');
  assert.deepEqual(cards.items.map(c => c.testid), ['flaw-WICK_ACTIVATION', 'flaw-candidates']);
  assert.deepEqual(cards.items[0].tag, ['tunable', 'info']);
  // T-2532: one glance block per flaw; why an alert could not be checked is the 'Could not check' row's drawer list
  assert.equal(cards.items[0].blocks[0].t, 'glance');
  assert.deepEqual(cards.items[0].blocks[0].rows.find(r => r.k === 'unavailable').items, ['2 × r']);
  assert.equal(R.flawsView({status: 'EMPTY', reason: 'none yet'}).blocks[0].text, 'Not available yet: none yet');
  const al = R.alertsView({count: 1, by_tier: {critical: 1}, items: [{event_at: '2026-10-16T11:29:00+05:30', tier: 'critical', event_type: 'STOP_HIT', tradingsymbol: 'X', shown: true, capped: true, summary: 's'}]}, 10);
  assert.equal(al.capText, 'Alerts/day cap: 10 (change it in the ? menu; your own-trade alerts are never capped)');
  // Part 9: the last cell opens the alert on Charts at its time (the one alert link)
  assert.deepEqual(al.blocks[0].rows[0], ['11:29', 'critical', 'stop hit', 'X', 'shown · capped', 's',
    {href: '/chart?symbol=X&kind=stock&tf=5minute&date=2026-10-16&at=2026-10-16T05%3A59%3A00.000Z&replay=stop+hit', text: 'Chart ›'}]);
  assert.equal(R.alertsCsvHref('/api/ideas', '2026-10-16'), '/api/ideas/alerts/history.csv?date=2026-10-16');
  const w = R.watchingView([{key: 'pick:1', kind: 'pick', name: 'SIMSTK1', sub: 'sub', metric: null, chip: {text: 'WATCHING'}, flags: []}]);
  assert.deepEqual(w.blocks[0].rows[0], ['Pick', {select: 'pick:1', text: 'SIMSTK1'}, 'sub', '—', 'WATCHING']);
  assert.equal(R.watchingView([]).blocks[0].t, 'empty');
  assert.equal(R.mapView, undefined);
  assert.equal(R.MAP, undefined);
  assert.equal(R.summaryView, undefined, 'T-2507: Review > Today shows idea outcomes only (no day summary)');
});

test('the old Desk draws every ported section from these views (no inline copy)', () => {
  const src = fs.readFileSync(path.join(dash, 'desk-review.js'), 'utf8');
  for (const v of ['outcomesView', 'quietView', 'flawsView', 'alertsView', 'watchingView']) {
    assert.match(src, new RegExp(`renderBlocks\\(\\s*(?:\\w+\\(|v\\.|${v})|${v}\\(`), v);
  }
  assert.equal((src.match(/const FLAW_TITLES = /g) || []).length, 1);
  assert.equal((src.match(/const OUTCOME = /g) || []).length, 1);
});
