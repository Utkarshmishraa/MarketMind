// T-3886 reopened (live 19 Nov 2026, build 66cda2d3): one chart on Range 1D opened on the newest session, but a pair
// (one of My trades, e.g. NIFTY NOV 25500 CE under NIFTY 50) still opened on six sessions, 11 to 18 Nov, while its footer
// said '26 candles · 09:15-15:45 IST · 130 earlier candles'. Root cause: the chart opened on the range's window, then the
// pair's shared bar times arrived and that repaint fitted every loaded candle (a fit of its own, not the window Fit and
// the single chart use). Now the same window opens again on the aligned bars, and only while the trader has not moved the
// chart; a candle closing never moves it. SIMULATED candles; the chart library is a stand-in that records the calls.
import {describe, it, expect, vi, beforeAll, beforeEach} from 'vitest';
import {act, createElement} from 'react';
import {installMiniDom} from './support/mini-dom.js';
import {barsInserted, defaultWindow} from '../lib/chart-interaction';
import {RIGHT_OFFSET} from '../lib/chart-time-sync';
import {timesSignature} from '../components/chart/pairing';

const lib = vi.hoisted(() => ({charts: []}));
vi.mock('@/lib/chart-interaction', async importOriginal => ({
  ...(await importOriginal()),   // the window rule (defaultWindow, barsInserted, setLogicalRange) stays real
  chartInteractionOptions: o => o, wireChartInteraction: () => () => {}, wireTouchPan: () => () => {},
}));
vi.mock('@/lib/chart-library', () => {
  const series = () => { let rows = []; return {setData: vi.fn(list => { rows = list; }), update: vi.fn(), data: () => rows, createPriceLine: () => ({}), removePriceLine() {}, applyOptions() {}}; };
  const createChart = () => {
    const time = {fitContent: vi.fn(), setVisibleLogicalRange: vi.fn(), setVisibleRange: vi.fn(), getVisibleRange: () => null,
      getVisibleLogicalRange: () => null, options: () => ({}), subscribeVisibleLogicalRangeChange() {}, unsubscribeVisibleLogicalRangeChange() {}};
    const scales = {};
    const priceScale = id => (scales[id] ||= {applyOptions: vi.fn(), setAutoScale: vi.fn(), setVisibleRange: vi.fn(), width: () => 72});
    const chart = {addSeries: series, timeScale: () => time, priceScale, panes: () => [], applyOptions() {}, remove() {},
      subscribeCrosshairMove() {}, unsubscribeCrosshairMove() {}, time, scales};
    lib.charts.push(chart);
    return chart;
  };
  return {loadChartLibrary: async () => ({createChart, CandlestickSeries: {}, HistogramSeries: {}, LineSeries: {}, createSeriesMarkers: () => ({setMarkers() {}})})};
});

globalThis.ResizeObserver = globalThis.ResizeObserver || class { observe() {} disconnect() {} };
globalThis.requestAnimationFrame = globalThis.requestAnimationFrame || (f => setTimeout(f, 0));

const sec = (day, hm) => Math.floor(Date.parse(`${day}T${hm}:00+05:30`) / 1000);
const bar = time => ({time, open: 100, high: 102, low: 99, close: 101, volume: 10});
/** `n` 15-minute bars of one session from 09:15. */
const session = (day, n = 25) => Array.from({length: n}, (_, i) => bar(sec(day, '09:15') + i * 900));
const EARLIER = ['2026-11-11', '2026-11-12', '2026-11-13', '2026-11-16', '2026-11-17'].flatMap(d => session(d));
const TODAY = '2026-11-18';
const derived = closed => ({closed, zones: [], indicators: {}, lines: [], markers: [], trend: {lines: []},
  rules: {other: {ok: true}, vwap: {ok: true}, volume: {ok: true}}});
const flush = () => act(async () => { await new Promise(r => setTimeout(r, 0)); await new Promise(r => setTimeout(r, 0)); });
const windows = c => c.time.setVisibleLogicalRange.mock.calls.map(([w]) => w);
const viewCalls = c => c.time.fitContent.mock.calls.length + c.time.setVisibleLogicalRange.mock.calls.length + c.time.setVisibleRange.mock.calls.length;

let createRoot, useChartCanvas, createTimeSync;
beforeAll(async () => {
  globalThis.IS_REACT_ACT_ENVIRONMENT = true;
  installMiniDom();
  ({createRoot} = await import('react-dom/client'));
  ({useChartCanvas} = await import('@/components/chart/use-chart-canvas'));
  ({createTimeSync} = await import('@/lib/chart-time-sync'));
});
beforeEach(() => { lib.charts = []; });

/** The Charts page's one chart as the contract pane of a pair: `closed` its candles, `align` the pair's shared bar times. */
function mount() {
  const timeSync = createTimeSync();
  let api = null;
  function Host({closed, align}) {
    api = useChartCanvas({decided: true, timeSync, d: derived(closed), drawnLive: null, pairAlign: align, alignSig: timesSignature(align), indOn: {}, show: undefined,
      groupsOn: {}, viewKey: 'NIFTY26NOV25500CE|NFO|15minute|1D', timeframe: '15minute', rangeStart: sec(TODAY, '09:15')});
    return createElement('div', {ref: api.containerRef});
  }
  const root = createRoot(document.createElement('div'));
  const render = (closed, align = null) => act(async () => { root.render(createElement(Host, {closed, align})); });
  return {render, root, api: () => api};
}

describe('T-3886 a pair on Range 1D opens on the newest session, as one chart does', () => {
  it('the pair\'s shared bars arriving reopen the range window on them: never a fit of every loaded candle', async () => {
    // the option traded in 20 of today's 25 candles; its underlying has all 25 and one more candle in every earlier session
    const option = [...EARLIER, ...session(TODAY).filter((_, i) => i % 5 !== 1)];
    const underlyingTimes = [...EARLIER.map(c => c.time), ...['2026-11-11', '2026-11-12', '2026-11-13', '2026-11-16', '2026-11-17'].map(d => sec(d, '15:30')),
      ...session(TODAY).map(c => c.time)];
    const shared = [...new Set([...option.map(c => c.time), ...underlyingTimes])].sort((a, b) => a - b);
    const page = mount();
    await page.render(option);
    await flush();
    const chart = lib.charts[0];
    const opening = defaultWindow(option.map(c => c.time), sec(TODAY, '09:15'), RIGHT_OFFSET);
    expect(opening).toEqual({from: 125, to: 144 + RIGHT_OFFSET});
    expect(windows(chart)).toEqual([opening]);                 // the first paint: today's session (the single-chart fix)
    chart.scales.right.setAutoScale.mockClear();

    await page.render(option, shared);                         // the pair's bar times arrive: 10 bars now stand between the old ones
    await flush();
    expect(chart.time.fitContent).not.toHaveBeenCalled();      // old code: one fit of all 155 bars, six sessions
    expect(windows(chart).at(-1)).toEqual({from: 130, to: 154 + RIGHT_OFFSET});   // today's first bar of the shared bars to the newest
    expect(windows(chart).at(-1)).toEqual(defaultWindow(shared, sec(TODAY, '09:15'), RIGHT_OFFSET));
    expect(chart.scales.right.setAutoScale).not.toHaveBeenCalled();   // the time window alone: a price scale the trader pinned stays

    // Fit gives the same window
    chart.time.setVisibleLogicalRange.mockClear();
    await act(async () => { page.api().onZoom('fit'); });
    expect(windows(chart)).toEqual([{from: 130, to: 154 + RIGHT_OFFSET}]);
    expect(chart.time.fitContent).not.toHaveBeenCalled();
    act(() => page.root.unmount());
  });

  it('a candle closing on a pair moves nothing, also when the shared bars were there from the first paint', async () => {
    const closed = [...EARLIER, ...session(TODAY, 10)];
    const page = mount();
    await page.render(closed, closed.map(c => c.time));
    await flush();
    const chart = lib.charts[0];
    expect(windows(chart)).toEqual([{from: 125, to: 134 + RIGHT_OFFSET}]);
    chart.time.setVisibleLogicalRange.mockClear();
    const next = [...EARLIER, ...session(TODAY, 11)];
    await page.render(next, next.map(c => c.time));
    await flush();
    expect(viewCalls(chart)).toBe(0);                          // old code: the pair's fit was still owed and ran here
    act(() => page.root.unmount());
  });

  it('once the trader has zoomed, later shared bars leave the view alone', async () => {
    const option = [...EARLIER, ...session(TODAY, 20)];
    const page = mount();
    await page.render(option);
    await flush();
    const chart = lib.charts[0];
    await act(async () => { page.api().onZoom('out'); });
    chart.time.setVisibleLogicalRange.mockClear();
    await page.render(option, [...option.map(c => c.time), sec('2026-11-17', '15:30')].sort((a, b) => a - b));
    await flush();
    expect(viewCalls(chart)).toBe(0);
    act(() => page.root.unmount());
  });

  it('bars put between the drawn ones are told from newer bars at the right edge', () => {
    const drawn = {count: 3, last: 30};
    expect(barsInserted(drawn, [10, 20, 30, 40])).toBe(false);       // a candle closed
    expect(barsInserted(drawn, [10, 15, 20, 30])).toBe(true);        // a bar between
    expect(barsInserted(drawn, [5, 10, 20, 30])).toBe(true);         // a bar before
    expect(barsInserted(drawn, [10, 20, 30])).toBe(false);
    expect(barsInserted(null, [10, 20])).toBe(false);
    expect(barsInserted({count: 0, last: undefined}, [10, 20])).toBe(false);
  });
});
