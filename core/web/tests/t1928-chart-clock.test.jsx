// T-1928 (live 28-29 Oct: Charts "takes 60 s to finish", the page's settle beacon cut at its 60 s limit with no read in
// flight): the Charts page ran its own 1 s clock and re-derived the whole chart (levels, trend lines, freeze zones, the
// closed-candle split: ~25 ms on 200 candles) and re-rendered the page on every second and every live tick, a 50-85 ms
// long task each second, so the page never went quiet. Now the heavy derivation follows the data and the app's minute
// clock; the age, the retry countdown and the live price are a cheap step (chartNow) that reads the wall clock when the
// page renders, and the page reads it again the second a LIVE price turns STALE.
// Mounted with React's client renderer on the mini DOM (tests/support/mini-dom.js); mocked reads, a stub chart library,
// a fixed clock (Thu 29 Oct 10:30:05 IST, a trading day in the real session schedule). Every candle and tick is SIMULATED.
import {afterAll, beforeAll, describe, expect, it, vi} from 'vitest';
import {act} from 'react';
import {installMiniDom} from './support/mini-dom.js';
import {configContext} from './support/config-context.js';

const NOW = Date.parse('2026-10-29T10:30:05+05:30');
const count = vi.hoisted(() => ({derive: 0, view: 0, onTick: null}));

vi.mock('../components/chart/derive.js', async (original) => {
  const real = await original();
  return {...real, deriveChart: (...args) => { count.derive += 1; return real.deriveChart(...args); }};
});
vi.mock('../components/chart/ChartsView.jsx', () => ({ChartsView: (p) => { count.view += 1; return p.chartSlot; }}));
// The page creates its chart after `await import('lightweight-charts')`. Even with the module already loaded, Vitest's
// module runner answers that import through real I/O (an id resolve with the main process), which fake time cannot
// advance: on a slow disk (a run from /mnt/d) a fake-time wait loop ran out in ~1 ms of real time before the chart existed,
// so the page had not subscribed yet. The test waits on the real event instead: the stub's createChart settles `made`.
const made = vi.hoisted(() => { let resolve; const promise = new Promise(r => { resolve = r; }); return {promise, resolve}; });
// a chart library stub: every call answers the stub (the page only draws through it)
vi.mock('lightweight-charts', () => {
  const stub = new Proxy(function stubFn() {}, {
    get: (_t, k) => (k === 'then' ? undefined : k === Symbol.toPrimitive ? () => 0 : k === Symbol.iterator ? function* none() {} : stub),
    apply: () => stub,
  });
  return {createChart: () => { made.resolve(); return stub; }, CandlestickSeries: {}, HistogramSeries: {}, LineSeries: {}, createSeriesMarkers: () => stub};
});
const DATA = vi.hoisted(() => ({personalPositions: {data: {items: []}, isSuccess: true}, other: {data: undefined, isSuccess: true}}));
vi.mock('../hooks/query-core', async (original) => ({...(await original()), useDataset: (name) => DATA[name] || DATA.other}));   // T-2320: the Insight query keys stay real
vi.mock('../lib/shell-session.js', async (original) => ({...(await original()), useShellSession: () => null}));
vi.mock('../lib/api-client.js', () => ({subscribeLivePricesStream: (fn) => { count.onTick = fn; return {close() {}}; }}));
const CANDLES = vi.hoisted(() => {
  const out = [];
  const start = Math.floor(Date.parse('2026-10-28T09:15:00+05:30') / 1000);
  for (let i = 0; i < 25; i += 1) out.push({time: start + i * 900, open: 25000 + i, high: 25010 + i, low: 24990 + i, close: 25005 + i, volume: 0});
  const today = Math.floor(Date.parse('2026-10-29T09:15:00+05:30') / 1000);
  for (let i = 0; i < 5; i += 1) out.push({time: today + i * 900, open: 25100 + i, high: 25110 + i, low: 25090 + i, close: 25105 + i, volume: 0});
  return out;
});
// the one chart view read (components/chart/use-chart-view.js) answers the candles and an empty ideas part
vi.mock('../lib/get-json.js', () => ({getJson: async () => ({chart: {symbol: 'NIFTY', candles: CANDLES, source: 'kite', levels: {}, is_index: true},
  underlying: null, alerts: {status: 'AVAILABLE', reason: '', items: []}, journal: null, oi: null})}));

let createRoot, LiveChart, QueryClient, QueryClientProvider, chartNow, deriveChart, resolveView;
const {schedule, calendar, staleSeconds} = configContext();
const config = {schedule, calendar, staleSeconds, rules: {}};

beforeAll(async () => {
  vi.useFakeTimers({now: NOW, toFake: ['Date', 'setInterval', 'clearInterval', 'setTimeout', 'clearTimeout']});
  installMiniDom();
  const store = new Map();
  globalThis.localStorage = {getItem: k => (store.has(k) ? store.get(k) : null), setItem: (k, v) => store.set(k, String(v)), removeItem: k => store.delete(k)};
  globalThis.requestAnimationFrame = fn => setTimeout(fn, 16);
  globalThis.ResizeObserver = class { observe() {} disconnect() {} };
  globalThis.location = {search: '', pathname: '/charts', origin: 'http://localhost', href: 'http://localhost/chart'};
  globalThis.IS_REACT_ACT_ENVIRONMENT = true;
  ({createRoot} = await import('react-dom/client'));
  ({QueryClient, QueryClientProvider} = await import('@tanstack/react-query'));
  ({default: LiveChart} = await import('../components/chart/ChartsPage.jsx'));
  ({chartNow, deriveChart} = await import('../components/chart/derive.js'));
  ({resolveView} = await import('../components/chart/model.js'));
});
afterAll(() => { vi.useRealTimers(); delete globalThis.IS_REACT_ACT_ENVIRONMENT; });

const flush = ms => act(async () => { await vi.advanceTimersByTimeAsync(ms); });

describe('T-1928: the Charts page goes quiet once drawn', () => {
  it('no second and no live tick re-derives the chart; the page renders on a tick only', async () => {
    const client = new QueryClient({defaultOptions: {queries: {retry: false}}});
    const root = createRoot(document.createElement('div'));
    act(() => root.render(<QueryClientProvider client={client}><LiveChart config={config} /></QueryClientProvider>));
    // the page opens on NIFTY at once and the stub chart is created (a dynamic import: real I/O, awaited as such);
    // then the history read answers and the page subscribes to the price stream (fake time and microtasks only)
    await act(async () => { await made.promise; });
    for (let n = 0; n < 40 && typeof count.onTick !== 'function'; n += 1) await flush(200);
    expect(count.derive).toBeGreaterThan(0);
    expect(typeof count.onTick).toBe('function');
    await flush(4_800);
    count.derive = 0; count.view = 0;
    for (let s = 0; s < 10; s += 1) await flush(1_000);  // 10:30:10 -> 10:30:20, second by second: nothing changed
    expect(count.derive).toBe(0);   // old code: 10 (its own 1 s clock re-derived everything every second)
    expect(count.view).toBe(0);     // old code: 10 page renders
    act(() => count.onTick({ws: {connected: true}, prices: [{symbol: 'NIFTY', exchange: 'NSE', ltp: 25111, ageSeconds: 0}]}));
    await flush(10);
    expect(count.view).toBeGreaterThan(0);   // the tick is shown...
    expect(count.derive).toBe(0);            // ...without re-deriving the chart (old code: once per tick)
    count.view = 0;
    await flush(60_000);                     // the minute turns: the chart is derived again, once
    expect(count.derive).toBeGreaterThanOrEqual(1);
    expect(count.derive).toBeLessThanOrEqual(2);
    act(() => root.unmount());
    client.clear();
  });
});

describe('T-1928: chartNow, the cheap clock step', () => {
  const payload = {symbol: 'NIFTY', candles: CANDLES, source: 'kite', levels: {}, is_index: true};
  const minute = Math.floor(Date.parse('2026-10-29T10:30:00+05:30') / 1000);
  let view, base;
  beforeAll(() => {
    view = resolveView({kind: 'index', symbol: 'NIFTY'}, []);
    base = deriveChart({payload, timeframe: '15minute', nowSec: minute, receivedSec: minute - 30, config, view, groupsOn: {}});
  });

  it('ages at the exact second, not at the minute the chart was derived', () => {
    const at = chartNow(base, {nowSec: minute + 40, config, view, symbol: 'NIFTY', exchange: ''});
    expect(at.age.secs).toBe(70);
    expect(at.closed).toBe(base.closed);   // the derived chart is reused as it is
  });

  it('a live tick says LIVE until received + the stale limit, and names that second (staleAt)', () => {
    const tick = {ltp: 25111, at: minute + 10, received: minute + 10, connected: true, symbol: 'NIFTY', exchange: 'NSE'};
    const live = chartNow(base, {nowSec: minute + 20, config, view, liveTick: tick, symbol: 'NIFTY', exchange: ''});
    expect(live).toMatchObject({lastPrice: 25111, age: {tone: 'LIVE'}, staleAt: minute + 10 + (staleSeconds || 120)});
    const late = chartNow(base, {nowSec: live.staleAt, config, view, liveTick: tick, symbol: 'NIFTY', exchange: ''});
    expect(late.age.tone).toBe('STALE');
    expect(late.staleAt).toBeNull();
  });

  it('the retry countdown and the loading line come from the clock step', () => {
    expect(chartNow(base, {nowSec: minute, config, view, error: 'HTTP 500', retryAt: (minute + 5) * 1000}).empty.text)
      .toBe('Chart unavailable: HTTP 500 · retrying in 5 s');
    expect(chartNow(base, {nowSec: minute, config, view, loaded: false}).empty.kind).toBe('loading');
  });
});
