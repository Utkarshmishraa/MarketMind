// T-1059 / T-1062 (owner 19 Oct, from the friend's audit ledger): Results by day rows show entry -> exit time and how long,
// and open the moment: an index option in Insight Price vs OI (that day, strike, entry minute), anything else on the
// Charts page at the entry; an option's premium levels are never drawn on the underlying's chart. SIMULATED rows.
const assert = require('node:assert/strict');
const path = require('node:path');
const {test} = require('node:test');
const R = require(path.join(__dirname, '../web/lib/desk-logic/desk-review.js'));
const F = require(path.join(__dirname, '../web/lib/desk-logic/desk-format.js'));

// T-1923 (owner-approved Desk Review cut to 3 views): Results by day is no longer its own section; it is part of Today.
test('Results by day is part of the Today review view', () => {
  assert.equal(R.SECTIONS.find(s => s.id === 'outcomes'), undefined);
  const today = R.SECTIONS.find(s => s.id === 'today');
  assert.equal(today.title, 'Today');
  assert.match(today.blurb, /results by day/);
});

test('entry -> exit time and duration', () => {
  assert.equal(R.spanText({entry_at: '2026-10-16T09:30:00+05:30', exit_at: '2026-10-16T11:00:00+05:30', minutes_to_outcome: 90}, F), '09:30 → 11:00 1 h 30 min');
  assert.equal(R.spanText({entry_at: '2026-10-16T14:00:00+05:30'}, F), '14:00 → still open');
});

test('an index option opens Price vs OI at the entry minute; a stock option opens the chart without premium levels', () => {
  const nifty = R.momentHref({symbol: 'NIFTY', tradingsymbol: 'NIFTY26O2023150CE', strike: 23150, option_type: 'CE', entry_at: '2026-10-16T10:15:00+05:30', entry: 120, stop: 100, targets: [140]});
  const q = new URL(nifty, 'http://x');
  assert.equal(q.pathname, '/market-insight');
  assert.deepEqual(Object.fromEntries(q.searchParams), {view: 'pvo', index: 'NIFTY', date: '2026-10-16', strike: '23150CE', at: '10:15'});
  const stockOpt = new URL(R.momentHref({symbol: 'BDL', tradingsymbol: 'BDL26OCT1140CE', strike: 1140, option_type: 'CE', entry_at: '2026-10-16T09:46:00+05:30', entry: 6.6, stop: 4.6, targets: [8.15]}), 'http://x');
  assert.equal(stockOpt.pathname, '/chart');
  assert.equal(stockOpt.searchParams.get('symbol'), 'BDL');
  assert.equal(stockOpt.searchParams.get('entry'), null, 'premium levels never go on the stock chart');
  const stock = new URL(R.momentHref({symbol: 'IRFC', tradingsymbol: null, entry_at: '2026-10-16T09:30:00+05:30', entry: 77.69, stop: 80.4, targets: [75.75]}), 'http://x');
  assert.deepEqual([stock.searchParams.get('entry'), stock.searchParams.get('stop'), stock.searchParams.get('t1')], ['77.69', '80.4', '75.75']);
  assert.equal(R.momentHref({symbol: 'X'}), null);
});
