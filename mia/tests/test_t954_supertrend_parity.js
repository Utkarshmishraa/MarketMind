'use strict';
// T-954: the Orchestrator dashboard's chart overlay (Ideas / Replay / Related charts, dashboard.js MIA_OVERLAYS) draws the
// ONE Supertrend formula: the served line where the chart endpoint serves it, else (Replay's browser-built bars) an exact
// port held to the server's values in mia/tests/fixtures/supertrend_parity.json. The old overlay seeded ATR from
// TR[1..n], drew from bar n and always started bullish, so its line differed from / flipped a bar off the server's.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const {test} = require('node:test');

const SRC = fs.readFileSync(path.join(__dirname, '../orchestrator/dashboard/dashboard.js'), 'utf8');
const CASES = JSON.parse(fs.readFileSync(path.join(__dirname, 'fixtures/supertrend_parity.json'), 'utf8')).cases;

function overlays() {
  const start = SRC.indexOf('window.MIA_OVERLAYS = (function');
  const end = SRC.indexOf('\n})();', start) + '\n})();'.length;
  assert.ok(start >= 0 && end > start, 'MIA_OVERLAYS block found in dashboard.js');
  const context = {window: {}, localStorage: {getItem: () => null, setItem() {}}, document: {}};
  vm.runInNewContext(SRC.slice(start, end), context);
  return context.window.MIA_OVERLAYS;
}
const bars = c => c.close.map((close, i) => ({time: 1000 + i * 300, open: close, high: c.high[i], low: c.low[i], close}));
function fakeChart() {
  const lines = [];
  return {lines, addLineSeries(options) { const s = {options, data: null, setData(d) { this.data = d; }, applyOptions() {}}; lines.push(s); return s; }};
}

test('T-954: the dashboard Supertrend reproduces the server value and direction on every fixture bar', () => {
  const O = overlays();
  assert.equal(typeof O.supertrend, 'function');
  for (const c of CASES) {
    const got = new Map(O.supertrend(bars(c), c.period, c.multiplier).map(p => [p.time, p]));
    c.expected.forEach((exp, i) => {
      const p = got.get(1000 + i * 300);
      if (exp === null) { assert.equal(p, undefined, `${c.name} bar ${i}: drawn before bar 2n`); return; }
      assert.ok(p, `${c.name} bar ${i}: missing`);
      assert.ok(Math.abs(p.value - exp[0]) < 1e-6, `${c.name} bar ${i}: ${p.value} != server ${exp[0]}`);
      assert.equal(p.dir, exp[1], `${c.name} bar ${i}: direction`);
    });
  }
});

test('T-954: a chart whose endpoint serves the Supertrend draws the served line and direction, not a browser copy', () => {
  const O = overlays();
  const chart = fakeChart();
  const entry = O.add(chart, [], null);
  const candles = bars(CASES[0]);
  // served values deliberately differ from what the browser would compute: the drawn line must be the served one
  const served = {supertrend: candles.slice(20).map((b, i) => ({time: b.time, value: 50 + i})),
    signals: candles.slice(20).map((b, i) => ({time: b.time, supertrend_direction: i % 2 ? -1 : 1}))};
  O.update(entry, candles, served);
  const st = chart.lines.find(s => s.options.lineWidth === 2);
  assert.deepEqual(JSON.parse(JSON.stringify(st.data)), candles.slice(20).map((b, i) => ({time: b.time, value: 50 + i, color: i % 2 ? '#ef4444' : '#22c55e'})));
});

test('T-954: browser-built bars (Replay) get the server formula, coloured by direction', () => {
  const O = overlays();
  const chart = fakeChart();
  const entry = O.add(chart, [], null);
  const c = CASES.find(x => x.name === 'random_walk_7_3');
  O.update(entry, bars(c));
  const st = chart.lines.find(s => s.options.lineWidth === 2);
  const want = c.expected.map((e, i) => e && {time: 1000 + i * 300, value: e[0], color: e[1] === 1 ? '#22c55e' : '#ef4444'}).filter(Boolean);
  assert.equal(st.data.length, want.length);
  st.data.forEach((p, i) => {
    assert.equal(p.time, want[i].time); assert.equal(p.color, want[i].color);
    assert.ok(Math.abs(p.value - want[i].value) < 1e-6);
  });
});
