// T-938: the related-charts latest-quote line printed (the old layout's index tooltips went with it, 21 Oct) raw ISO times
// ("as of 2026-10-08T15:29:59+05:30"). They now use the desk's one IST formatter (desk-format.js stamp: "HH:MM" today,
// "8 Oct 15:29" on another day) with an IST label. 17 Oct (T-960 gate fix): the day lost its leading zero ("08 Oct" -> "8 Oct")
// so the Desk prints the same date as the client's one IST format (lib/ist-format.js istDate "5 Oct"). SIMULATED fixtures; never market evidence.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const {test} = require('node:test');

const DASH = path.join(__dirname, '../orchestrator/dashboard');
const F = require(path.join(DASH, 'desk-format.js'));
const source = name => fs.readFileSync(path.join(DASH, name), 'utf8').replace(/\r\n/g, '\n');
const AT = '2026-10-08T09:59:59Z';   // 15:29:59 IST, another day than the test run

function relatedCharts(quotesBody) {
  const made = [], events = new Map();
  const node = () => ({style: {}, textContent: '', children: [], isConnected: true, appendChild(n) { this.children.push(n); },
    before() {}, replaceChildren() { this.children = []; }, setAttribute() {}, addEventListener() {},
    closest() { return {hidden: false}; }, getBoundingClientRect() { return {width: 400}; }});
  const document = {hidden: false, createElement() { const n = node(); made.push(n); return n; }, getElementById: node};
  const series = {setData() {}, createPriceLine() { return {applyOptions() {}}; }};
  const window = {MIA_FMT: F, readMarketJson: async response => response.json(), addEventListener: (name, fn) => events.set(name, fn),
    MIA_IST: {tick() { return ''; }}, MIA_OVERLAYS: {add() { return {}; }, update() {}},
    MIA_CHART: {create() { return {remove() {}, addCandlestickSeries: () => series}; }}, fitMarketChart() {}};
  const fetch = async url => ({ok: true, json: async () => url.includes('/related?')
    ? {items: [{instrument_token: 1, provider_symbol: 'SIMULATED:NIFTY'}]}
    : url.includes('/quotes?') ? quotesBody : {candles: []}});
  vm.runInNewContext(source('related-charts.js'), {document, window, fetch, URLSearchParams, Promise, Map, Number, setInterval() {}});
  return {made, events};
}
const flush = async () => { for (let i = 0; i < 25; i++) await new Promise(resolve => setImmediate(resolve)); };

test('related charts: the latest-quote line shows the IST stamp of observed_at (else as_of), never the raw ISO', async () => {
  for (const [body, label] of [
    [{as_of: '2026-10-08T10:05:00Z', quotes: [{instrument: 'SIMULATED:NIFTY', status: 'VALID', last_price: 24812.35, observed_at: AT}]}, 'observed_at'],
    [{as_of: AT, quotes: [{instrument: 'SIMULATED:NIFTY', status: 'VALID', last_price: 24812.35}]}, 'as_of']]) {
    const {made, events} = relatedCharts(body);
    await events.get('watch-contract')({detail: {instrument_token: 1}});
    await flush();
    const line = made.map(n => n.textContent).find(t => t.startsWith('Latest quote'));
    assert.equal(line, 'Latest quote: 24812.35 · 8 Oct 15:29 IST · 5s polling', label);
  }
});

test('desk-format.js loads before dashboard.js and related-charts.js (they call MIA_FMT.stamp)', () => {
  const html = source('index.html');
  const at = name => html.indexOf(`src="${name}"`);
  assert.ok(at('/desk-format.js') > 0 && at('/desk-format.js') < at('dashboard.js') && at('/desk-format.js') < at('/related-charts.js'));
});
