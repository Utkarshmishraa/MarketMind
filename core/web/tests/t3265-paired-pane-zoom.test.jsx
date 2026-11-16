// T-3265 (owner 8 Nov 2026: "only click on option charts allow us to zoom in and out, not on underlying"): in a paired
// chart the main pane is LiveChart (click-to-focus zoom wired) and the other pane is CandlesChart, which had no zoom wiring
// and the library's mouse-wheel zoom off, so the underlying pane could not be zoomed. CandlesChart now wires the same
// interaction (lib/chart-interaction wireChartInteraction) and removes it with the chart. Fails on the old code: never wired.
import { describe, it, expect, vi, beforeEach, beforeAll } from 'vitest';
import { act } from 'react';
import { installMiniDom } from './support/mini-dom.js';

const wired = vi.hoisted(() => ({ calls: [], unwired: 0 }));
vi.mock('@/lib/chart-interaction', async (importOriginal) => ({
  ...(await importOriginal()),   // T-3570: the never-throwing range helpers stay real
  wireChartInteraction: (chart, el) => { wired.calls.push({ chart, el }); return () => { wired.unwired += 1; }; },
}));
vi.mock('@/lib/chart-library', () => {
  const series = () => ({ setData() {}, update() {}, createPriceLine: () => ({}), removePriceLine() {}, applyOptions() {} });
  const chart = () => ({ addSeries: series, timeScale: () => ({ fitContent() {}, getVisibleLogicalRange: () => null, setVisibleLogicalRange() {},
    subscribeVisibleLogicalRangeChange() {}, unsubscribeVisibleLogicalRangeChange() {} }), priceScale: () => ({ applyOptions() {} }),
    applyOptions() {}, remove() {}, subscribeCrosshairMove() {}, unsubscribeCrosshairMove() {} });
  return { loadChartLibrary: async () => ({ createChart: chart, CandlestickSeries: {}, HistogramSeries: {}, LineSeries: {}, createSeriesMarkers: () => ({ setMarkers() {} }) }) };
});

globalThis.ResizeObserver = globalThis.ResizeObserver || class { observe() {} disconnect() {} };

let createRoot;
describe('T-3265 the other pane of a paired chart zooms like the main one', () => {
  beforeAll(async () => { globalThis.IS_REACT_ACT_ENVIRONMENT = true; installMiniDom(); ({ createRoot } = await import('react-dom/client')); });
  beforeEach(() => { wired.calls = []; wired.unwired = 0; });

  it('wires click / Ctrl + wheel zoom on the chart and removes it with the chart', async () => {
    const { default: CandlesChart } = await import('@/components/market-insight/CandlesChart');
    const candles = [{ time: 1794127800, open: 1, high: 2, low: 0.5, close: 1.5 }];
    const root = createRoot(document.createElement('div'));
    await act(async () => { root.render(<CandlesChart candles={candles} contractKey="paired:underlying:DIVISLAB" height={300} />); });
    await act(async () => { await new Promise(r => setTimeout(r, 0)); });
    expect(wired.calls.length).toBe(1);
    expect(wired.calls[0].el).toBeTruthy();
    act(() => root.unmount());
    expect(wired.unwired).toBe(1);
  });
});
