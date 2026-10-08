// Demo rehearsal 9 Oct 2026 (docs/designs/screens/2026-10-09-rehearsal): ISSUE fixes on the desk's data / model layer.
// Fixtures are SIMULATED, shaped like the live NIFTY 22200 CE carried leg of the rehearsal.
const assert = require('node:assert/strict');
const path = require('node:path');
const {test} = require('node:test');
const F = require(path.join(__dirname, '../orchestrator/dashboard/desk-format.js'));

// The desk computed (ltp - avg_price) / (avg_price - rule stop) = −0.43 while the Tracker's risk_now said −0.15 (from
// its anchor entry and the stop recorded at entry). One source: the Tracker's r_multiple_now via /monitor.
const LEG = {side: 'BUY', quantity: 75, lots: 1, lot_size: 75, avg_price: 120, ltp: 93.6, stop: 58.6, current_stop: 58.6,
  targets: [180], pnl: null, pnl_basis: 'KITE_NET_AVERAGE_NO_FILLS', r_multiple_now: -0.15};

test('open position: trade R is the Tracker\'s r_multiple_now, never recomputed from the average and the rule stop', () => {
  const p = F.plainPosition(LEG, {});
  assert.equal(p.cards.find(c => c.label === 'Trade R now').value, '−0.15');
  assert.match(p.sentence, /\(−0\.15 trade R\)/);
  const none = F.plainPosition({...LEG, r_multiple_now: null}, {});
  assert.equal(none.cards.find(c => c.label === 'Trade R now').value, 'UNKNOWN', 'no Tracker figure: UNKNOWN, not a desk guess');
});

test('open P&L UNKNOWN: the price ladder carries no rupee figure either (one basis with the P&L line)', () => {
  const p = F.plainPosition(LEG, {});
  assert.equal(p.cards.find(c => c.label === 'P&L now').value, 'UNKNOWN');
  assert.match(p.sentence, /profit or loss UNKNOWN/);
  assert.ok(p.ladder, 'the ladder still shows the prices');
  assert.ok(p.ladder.every(r => r.rupees === ''), 'no "Now −₹1,979" while the P&L says UNKNOWN');
  const known = F.plainPosition({...LEG, pnl: -1980}, {});
  assert.equal(known.ladder.find(r => r.label === 'Now').rupees, '−₹1,980');
});

// NIFTY "—" in the strip while BANKNIFTY showed: with no pipeline candle and no live observation, NIFTY uses the same
// Kite index quote as BANKNIFTY (labelled), or says "unavailable: <reason>" in the tooltip.
function niftyFallback() {
  const fs = require('node:fs'), vm = require('node:vm');
  const src = fs.readFileSync(path.join(__dirname, '../orchestrator/dashboard/dashboard.js'), 'utf8');
  const start = src.indexOf('function renderNiftyFromIndices');
  const end = src.indexOf('\n}\n', start) + 3;
  const nodes = {};
  const document = {getElementById: id => (nodes[id] = nodes[id] || {textContent: '—', title: '', className: ''})};
  const ctx = {document};
  vm.runInNewContext(`${src.slice(start, end)}; this.fn = renderNiftyFromIndices;`, ctx);
  return {fn: ctx.fn, nodes};
}

test('NIFTY header: the Kite index quote (as BANKNIFTY) when there is no pipeline candle; else unavailable with a reason', () => {
  const {fn, nodes} = niftyFallback();
  fn({indices: [{symbol: 'NIFTY', last: 24812.35, change: -41.2, timestamp: '2026-10-08T15:29:59+05:30'}, {symbol: 'BANKNIFTY', last: 54515.05}]});
  assert.equal(nodes['nifty-price'].textContent, (24812.35).toLocaleString('en-IN', {maximumFractionDigits: 2}));
  assert.equal(nodes['nifty-change'].textContent, '−41.20');
  assert.match(nodes['nifty-price'].title, /Kite via MIA Insight data .* as of 2026-10-08T15:29:59/);
  fn({indices: [{symbol: 'BANKNIFTY', last: 54515.05}], orchestrator: {note: 'Kite not logged in'}});
  assert.equal(nodes['nifty-price'].textContent, '—');
  assert.equal(nodes['nifty-price'].title, 'NIFTY unavailable: no pipeline candle yet and no Kite index quote (Kite not logged in)');
  fn(null);
  assert.match(nodes['nifty-price'].title, /unavailable: .*MIA Insight data not answering/);
});
