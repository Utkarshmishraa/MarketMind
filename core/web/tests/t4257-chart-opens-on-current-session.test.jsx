// T-4257 (owner 20 Nov 2026: "charts are loading far from behind, not the current value, it shows way back data on initial
// load"). Server reads are current (every candle read ends 19 Nov); the web side lost the window. Root cause: on Range 1D in
// the first minutes of a session today's first candle is still forming, so it is not drawn: `defaultWindow` (the range's first
// bar to the newest) found no bar at or after the range start, the chart FITTED EVERY LOADED CANDLE (the six sessions the server
// adds for the indicators, ending yesterday) and, marked as opened, never opened on today when its first candle closed.
// Now the newest drawn session opens meanwhile, the range's own window opens as soon as its first bar is drawn, and neither
// moves a chart the trader has moved. SIMULATED candles; the chart library is a stand-in that records the calls.
import {describe, it, expect, vi, beforeAll, beforeEach} from 'vitest';
import {act, createElement} from 'react';
import {installMiniDom} from './support/mini-dom.js';
import {defaultWindow, openingWindow, rangeStartDrawn} from '../lib/chart-interaction';
import {RIGHT_OFFSET} from '../lib/chart-time-sync';

const lib = vi.hoisted(() => ({charts: []}));
vi.mock('@/lib/chart-interaction', async importOriginal => ({
  ...(await importOriginal()),   // the window rules stay real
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
const EARLIER = ['2026-11-12', '2026-11-13', '2026-11-16', '2026-11-17', '2026-11-18'].flatMap(d => session(d));   // 125 bars
const TODAY = '2026-11-19';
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

/** The Charts page's one chart on Range 1D: `closed` its closed candles; the range starts at today's 09:15 (the page passes the
 *  newest session of ALL the candles read, the forming one too). */
function mount() {
  const timeSync = createTimeSync();
  let api = null;
  function Host({closed}) {
    api = useChartCanvas({decided: true, timeSync, d: derived(closed), drawnLive: null, pairAlign: null, alignSig: '', indOn: {}, show: undefined,
      groupsOn: {}, viewKey: 'NIFTY|NSE|15minute|1D', timeframe: '15minute', rangeStart: sec(TODAY, '09:15')});
    return createElement('div', {ref: api.containerRef});
  }
  const root = createRoot(document.createElement('div'));
  const render = closed => act(async () => { root.render(createElement(Host, {closed})); });
  return {render, root, api: () => api};
}

describe('T-4257 a chart opens on the current session, never on every loaded candle', () => {
  it("today's first candle still forming: the newest drawn session opens (not a fit of six), then today's window as it closes", async () => {
    const page = mount();
    await page.render(EARLIER);                                   // 09:16: the 09:15 bar is forming, so only earlier sessions are drawn
    await flush();
    const chart = lib.charts[0];
    expect(chart.time.fitContent).not.toHaveBeenCalled();         // old code: one fit of all 125 bars, five sessions ending yesterday
    expect(windows(chart)).toEqual([{from: 100, to: 124 + RIGHT_OFFSET}]);   // yesterday's session, the newest there is

    await page.render([...EARLIER, ...session(TODAY, 1)]);        // 09:30: today's first candle closed
    await flush();
    expect(windows(chart).at(-1)).toEqual({from: 125, to: 125 + RIGHT_OFFSET});   // today's window, as the range asks
    expect(windows(chart).at(-1)).toEqual(defaultWindow([...EARLIER, ...session(TODAY, 1)].map(c => c.time), sec(TODAY, '09:15'), RIGHT_OFFSET));
    expect(chart.time.fitContent).not.toHaveBeenCalled();

    chart.time.setVisibleLogicalRange.mockClear();
    await page.render([...EARLIER, ...session(TODAY, 2)]);        // a later candle closing moves nothing
    await flush();
    expect(viewCalls(chart)).toBe(0);
    act(() => page.root.unmount());
  });

  it('a trader who has zoomed before today\'s first candle closes keeps his view', async () => {
    const page = mount();
    await page.render(EARLIER);
    await flush();
    const chart = lib.charts[0];
    await act(async () => { page.api().onZoom('out'); });
    chart.time.setVisibleLogicalRange.mockClear();
    await page.render([...EARLIER, ...session(TODAY, 1)]);
    await flush();
    expect(viewCalls(chart)).toBe(0);
    act(() => page.root.unmount());
  });

  it('Fit before the first candle closes opens the same newest session', async () => {
    const page = mount();
    await page.render(EARLIER);
    await flush();
    const chart = lib.charts[0];
    chart.time.setVisibleLogicalRange.mockClear();
    await act(async () => { page.api().onZoom('fit'); });
    expect(windows(chart)).toEqual([{from: 100, to: 124 + RIGHT_OFFSET}]);
    expect(chart.time.fitContent).not.toHaveBeenCalled();
    act(() => page.root.unmount());
  });

  it('the window rules: the range start drawn or not, and the newest session of the drawn bars', () => {
    const times = [...EARLIER, ...session(TODAY, 3)].map(c => c.time);
    expect(rangeStartDrawn(times, sec(TODAY, '09:15'))).toBe(true);
    expect(rangeStartDrawn(EARLIER.map(c => c.time), sec(TODAY, '09:15'))).toBe(false);   // the forming bar is not drawn
    expect(rangeStartDrawn(times, null)).toBe(true);                                      // no range start: nothing is owed
    expect(rangeStartDrawn([], sec(TODAY, '09:15'))).toBe(false);
    expect(openingWindow(EARLIER.map(c => c.time), sec(TODAY, '09:15'), 4)).toEqual({from: 100, to: 128});
    expect(openingWindow([sec('2026-11-17', '00:00'), sec('2026-11-18', '00:00')], sec('2026-11-19', '00:00'), 4)).toBeNull();   // day bars: no session to open on
    expect(openingWindow([], sec(TODAY, '09:15'), 4)).toBeNull();
  });
});
