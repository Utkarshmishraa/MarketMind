// T-3272 Charts rebuild (owner 8 Nov 2026): mounted, the Charts page makes ONE chart read (the prepared chart view), opens
// on NIFTY at once (no wait on the positions read) and reads no candles, trade journal, OI or Ideas list beside it. Fails
// on the old page: it waited for the positions, then read the candles, the older page, the journal and the Ideas list.
// Mounted with React's client renderer on the mini DOM; the view is stubbed to its chart slot (the page's reads are what
// is tested), mocked reads, a stub chart library, a fixed clock. Every candle is SIMULATED.
import {describe, expect, it, vi} from 'vitest';
import {act} from 'react';
import {QueryClient, QueryClientProvider} from '@tanstack/react-query';
import {installMiniDom} from './support/mini-dom.js';
import {configContext} from './support/config-context.js';

const reads = vi.hoisted(() => []);
const made = vi.hoisted(() => { let resolve; const promise = new Promise(r => { resolve = r; }); return {promise, resolve}; });
vi.mock('lightweight-charts', () => {
  const stub = new Proxy(function stubFn() {}, {
    get: (_t, k) => (k === 'then' ? undefined : k === Symbol.toPrimitive ? () => 0 : k === Symbol.iterator ? function* none() {} : stub),
    apply: () => stub,
  });
  return {createChart: () => { made.resolve(); return stub; }, CandlestickSeries: {}, HistogramSeries: {}, LineSeries: {}, createSeriesMarkers: () => stub};
});
vi.mock('../components/chart/ChartsView.jsx', () => ({ChartsView: (p) => p.chartSlot}));
const CANDLES = vi.hoisted(() => Array.from({length: 30}, (_, i) => {
  const time = Math.floor(Date.parse('2026-11-06T09:15:00+05:30') / 1000) + i * 900;
  return {time, open: 100 + i, high: 101 + i, low: 99 + i, close: 100.5 + i, volume: 10};
}));
vi.mock('../lib/get-json.js', () => ({getJson: async (url) => {
  reads.push(String(url));
  if (String(url).includes('/zerodha/chart/view')) {
    return {chart: {symbol: 'NIFTY', candles: CANDLES, source: 'kite', levels: {}, is_index: true, range_start: CANDLES[0].time},
      underlying: null, alerts: {status: 'AVAILABLE', reason: '', items: []}, journal: null, oi: null};
  }
  return {items: []};
}}));
vi.mock('../hooks/query-core', async (original) => ({...(await original()), useDataset: () => ({data: undefined, isSuccess: false})}));
vi.mock('../lib/shell-session.js', async (original) => ({...(await original()), useShellSession: () => null}));
vi.mock('../lib/api-client.js', () => ({subscribeLivePricesStream: () => ({close() {}})}));

const NOW = Date.parse('2026-11-06T15:27:30+05:30');
const {schedule, calendar, staleSeconds} = configContext();
const config = {schedule, calendar, staleSeconds, rules: {}};

describe('T-3272 the mounted Charts page', () => {
  it('makes ONE chart read at once, with no candles, journal, OI or Ideas list read beside it', async () => {
    vi.useFakeTimers({now: NOW, toFake: ['Date', 'setInterval', 'clearInterval', 'setTimeout', 'clearTimeout']});
    try {
      installMiniDom();
      globalThis.localStorage = {getItem: () => null, setItem() {}, removeItem() {}};
      globalThis.requestAnimationFrame = fn => setTimeout(fn, 16);
      globalThis.ResizeObserver = class { observe() {} disconnect() {} };
      globalThis.location = {search: '', pathname: '/charts', origin: 'http://localhost', href: 'http://localhost/chart'};
      globalThis.IS_REACT_ACT_ENVIRONMENT = true;
      const {createRoot} = await import('react-dom/client');
      const {default: ChartsPage} = await import('../components/chart/ChartsPage.jsx');
      const client = new QueryClient({defaultOptions: {queries: {retry: false}}});
      const root = createRoot(document.createElement('div'));
      reads.length = 0;
      act(() => root.render(<QueryClientProvider client={client}><ChartsPage config={config} /></QueryClientProvider>));
      await act(async () => { await made.promise; });
      await act(async () => { await vi.advanceTimersByTimeAsync(2_000); });
      const chartReads = reads.filter(u => /zerodha|kite|oi\/analytics|ideas\/(list|monitor|inbox)/.test(u));
      expect(chartReads).toHaveLength(1);
      expect(chartReads[0]).toMatch(/\/zerodha\/chart\/view\?symbol=NIFTY&interval=15minute&range=1D$/);   // NIFTY at once, no wait on positions
      act(() => root.unmount());
      client.clear();
    } finally { vi.useRealTimers(); delete globalThis.IS_REACT_ACT_ENVIRONMENT; }
  });
});
