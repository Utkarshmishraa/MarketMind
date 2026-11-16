// Owner 12 Nov 2026 (live): "chart keeps getting recentered when new candle is loaded" (Charts page, Desk quick view and
// option-pair panes). A newly closed candle must never move a view the trader zoomed or scrolled: the library's own
// shiftVisibleRangeOnNewBar follows the right edge only when the view was already there, so the app must call no
// fitContent / setVisibleLogicalRange / setVisibleRange and no price-scale refocus on that repaint.
// Root causes (fail on the old code): the Charts page re-applied a pinned level's price range on every closed-candle
// paint (use-chart-canvas), and every full repaint of a pair pane re-imposed the pair's saved window
// (CandlesChart -> timeSync.reapply), even on a pane that already showed it.
import { describe, it, expect, vi, beforeAll, beforeEach } from 'vitest';
import { act, createElement } from 'react';
import { installMiniDom } from './support/mini-dom.js';

const lib = vi.hoisted(() => ({ charts: [] }));
vi.mock('@/lib/chart-interaction', async (importOriginal) => ({
  ...(await importOriginal()),   // T-3570: the never-throwing range helpers stay real
  chartInteractionOptions: o => o, defaultWindow: () => null, stepCrosshairIndex: () => null, zoomChart() {},
  wireChartInteraction: () => () => {}, wireTouchPan: () => () => {},
}));
vi.mock('@/lib/chart-library', () => {
  const series = () => ({ setData: vi.fn(), update: vi.fn(), data: () => [], createPriceLine: () => ({}), removePriceLine() {}, applyOptions() {} });
  const createChart = () => {
    const subs = [];
    const time = { fitContent: vi.fn(), setVisibleLogicalRange: vi.fn(), setVisibleRange: vi.fn(), getVisibleRange: () => null,
      getVisibleLogicalRange: () => null, options: () => ({}), subscribeVisibleLogicalRangeChange: f => subs.push(f),
      unsubscribeVisibleLogicalRangeChange() {} };
    const scales = {};
    const priceScale = id => (scales[id] ||= { applyOptions: vi.fn(), setAutoScale: vi.fn(), setVisibleRange: vi.fn(), width: () => 72 });
    const chart = { addSeries: series, timeScale: () => time, priceScale, panes: () => [], applyOptions() {}, remove() {},
      subscribeCrosshairMove() {}, unsubscribeCrosshairMove() {}, time, scales, subs };
    lib.charts.push(chart);
    return chart;
  };
  return { loadChartLibrary: async () => ({ createChart, CandlestickSeries: {}, HistogramSeries: {}, LineSeries: {},
    createSeriesMarkers: () => ({ setMarkers() {} }) }) };
});

globalThis.ResizeObserver = globalThis.ResizeObserver || class { observe() {} disconnect() {} };
globalThis.requestAnimationFrame = globalThis.requestAnimationFrame || (f => setTimeout(f, 0));

const T0 = 1794900600;   // a session minute (IST 09:15 on a weekday)
const bars = n => Array.from({ length: n }, (_, i) => ({ time: T0 + i * 300, open: 100 + i, high: 102 + i, low: 99 + i, close: 101 + i, volume: 10 }));
const derived = n => ({ closed: bars(n), zones: [], indicators: {}, lines: [], markers: [], trend: { lines: [] },
  rules: { other: { ok: true }, vwap: { ok: true }, volume: { ok: true } } });
const flush = () => act(async () => { await new Promise(r => setTimeout(r, 0)); await new Promise(r => setTimeout(r, 0)); });
const viewCalls = c => [c.time.fitContent, c.time.setVisibleLogicalRange, c.time.setVisibleRange].reduce((n, f) => n + f.mock.calls.length, 0);
const resetSpies = c => { [c.time.fitContent, c.time.setVisibleLogicalRange, c.time.setVisibleRange].forEach(f => f.mockClear());
  Object.values(c.scales).forEach(s => { s.setAutoScale.mockClear(); s.setVisibleRange.mockClear(); }); };

let createRoot;
beforeAll(async () => { globalThis.IS_REACT_ACT_ENVIRONMENT = true; installMiniDom(); ({ createRoot } = await import('react-dom/client')); });
beforeEach(() => { lib.charts = []; });

describe('a new closed candle keeps the trader\'s view (owner 12 Nov)', () => {
  it('Charts page: after a scroll and a pinned level, the next candle calls no fit, no window and no price refocus', async () => {
    const { useChartCanvas } = await import('@/components/chart/use-chart-canvas');
    const { createTimeSync } = await import('@/components/chart/time-sync');
    const timeSync = createTimeSync();
    let api = null;
    function Host({ d }) {
      api = useChartCanvas({ decided: true, timeSync, d, drawnLive: null, pairAlign: null, alignSig: '', indOn: {}, show: undefined,
        groupsOn: {}, viewKey: 'NIFTY|5minute', timeframe: '5minute', rangeStart: null });
      return createElement('div', { ref: api.containerRef });
    }
    const root = createRoot(document.createElement('div'));
    await act(async () => { root.render(createElement(Host, { d: derived(30) })); });
    await flush();
    const chart = lib.charts[0];
    expect(chart.time.fitContent).toHaveBeenCalledTimes(1);   // the first paint of the view fits once
    await act(async () => { api.focusLevel({ price: 120, title: 'PDH' }); });
    expect(chart.scales.right.setVisibleRange).toHaveBeenCalledTimes(1);   // the click pins the scale once
    resetSpies(chart);   // the trader now scrolls / drags the price scale (the library alone moves the view)
    await act(async () => { root.render(createElement(Host, { d: derived(31) })); });
    await flush();
    expect(viewCalls(chart)).toBe(0);
    expect(chart.scales.right.setVisibleRange).not.toHaveBeenCalled();
    expect(chart.scales.right.setAutoScale).not.toHaveBeenCalled();
    act(() => root.unmount());
  });

  it('pair pane: a pane that already shows the pair window is not re-windowed by a full repaint with one more candle', async () => {
    const { default: CandlesChart } = await import('@/components/market-insight/CandlesChart');
    const { createTimeSync } = await import('@/components/chart/time-sync');
    const timeSync = createTimeSync();
    const root = createRoot(document.createElement('div'));
    const render = (n, lines) => root.render(createElement(CandlesChart, { candles: bars(n), contractKey: 'paired:contract:X', height: 300, lines, timeSync }));
    await act(async () => { render(30, []); });
    await flush();
    const pane = lib.charts[0];
    // the trader scrolls the main chart of the pair: the pane takes that window once
    const lead = { timeScale: () => lead.ts, ts: { subscribeVisibleLogicalRangeChange: f => { lead.change = f; }, unsubscribeVisibleLogicalRangeChange() {},
      getVisibleRange: () => null, getVisibleLogicalRange: () => null, options: () => ({}) }, priceScale: () => ({ width: () => 72 }), applyOptions() {} };
    timeSync.add(lead, { leader: true });
    lead.change({ from: 5, to: 20 });
    expect(pane.time.setVisibleLogicalRange).toHaveBeenCalledWith({ from: 5, to: 20 });
    resetSpies(pane);
    // one more closed candle, with props that force the full repaint (a fresh lines array, as GivenPane passes)
    await act(async () => { render(31, []); });
    await flush();
    expect(viewCalls(pane)).toBe(0);
    act(() => root.unmount());
  });

  it('pair pane: a pane whose history could not take the window yet still takes it when its candles arrive', async () => {
    const { createTimeSync } = await import('@/components/chart/time-sync');
    const timeSync = createTimeSync();
    let refuse = true;
    const ts = { setVisibleLogicalRange: vi.fn(() => { if (refuse) throw new Error('no data'); }), subscribeVisibleLogicalRangeChange() {},
      unsubscribeVisibleLogicalRangeChange() {}, getVisibleRange: () => null, getVisibleLogicalRange: () => null, options: () => ({}) };
    const pane = { timeScale: () => ts, priceScale: () => ({ width: () => 72 }), applyOptions() {} };
    const lead = { timeScale: () => lead.ts, ts: { subscribeVisibleLogicalRangeChange: f => { lead.change = f; }, unsubscribeVisibleLogicalRangeChange() {},
      getVisibleRange: () => null, getVisibleLogicalRange: () => null, options: () => ({}) }, priceScale: () => ({ width: () => 72 }), applyOptions() {} };
    timeSync.add(pane, {});
    timeSync.add(lead, { leader: true });
    lead.change({ from: 5, to: 20 });
    refuse = false;
    timeSync.reapply(pane);
    expect(ts.setVisibleLogicalRange).toHaveBeenCalledTimes(2);
    timeSync.reapply(pane);   // it now shows the window: later repaints leave it alone
    expect(ts.setVisibleLogicalRange).toHaveBeenCalledTimes(2);
  });
});
