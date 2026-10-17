// T-938: the old dashboard's index tooltips and the related-charts latest-quote line printed raw ISO times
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
const RAW = /2026-10-08T|09:59:59Z/;

function dashboardFn(name) {
  const src = source('dashboard.js');
  const start = src.indexOf(`function ${name}`);
  const end = src.indexOf('\n}\n', start) + 3;
  const nodes = {};
  const document = {getElementById: id => (nodes[id] = nodes[id] || {textContent: '—', title: '', className: ''})};
  const ctx = {document, window: {MIA_FMT: F}};
  vm.runInNewContext(`${src.slice(start, end)}; this.fn = ${name};`, ctx);
  return {fn: ctx.fn, nodes};
}

test('BANK NIFTY and NIFTY tooltips: "as of 8 Oct 15:29 IST", never the raw timestamp', () => {
  const bank = dashboardFn('renderBankNifty');
  bank.fn({indices: [{symbol: 'BANKNIFTY', last: 54515.05, change: 12.5, percent_change: 0.02, timestamp: AT}]});
  assert.equal(bank.nodes['bn-quote'].title, 'BANK NIFTY · Kite via MIA Insight data · as of 8 Oct 15:29 IST');
  const nifty = dashboardFn('renderNiftyFromIndices');
  nifty.fn({indices: [{symbol: 'NIFTY', last: 24812.35, change: -41.2, timestamp: AT}]});
  assert.match(nifty.nodes['nifty-price'].title, / · as of 8 Oct 15:29 IST$/);
  assert.doesNotMatch(bank.nodes['bn-quote'].title + nifty.nodes['nifty-price'].title, RAW);
});

test('today\'s quote time reads HH:MM IST (the desk vocabulary)', () => {
  const now = new Date().toISOString();
  const bank = dashboardFn('renderBankNifty');
  bank.fn({indices: [{symbol: 'BANKNIFTY', last: 54515.05, timestamp: now}]});
  assert.equal(bank.nodes['bn-quote'].title, `BANK NIFTY · Kite via MIA Insight data · as of ${F.hhmm(now)} IST`);
});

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
