import {describe, expect, it} from 'vitest';
import {liveOnlyChange} from '../components/market-insight/CandlesChart.jsx';

// T-1121 (live 19 Oct: the Charts tab grew to 14.9 GB): a tick that only moves the forming bar must not trigger a full
// repaint of every series.
describe('tick-only chart changes', () => {
  const bar = (time, close) => ({time, open: close, high: close, low: close, close});
  const hist = [bar(1, 10), bar(2, 11), bar(3, 12)];
  it('same bars with the last one updated, or one bar appended, is a tick-only change', () => {
    expect(liveOnlyChange(hist, [...hist.slice(0, 2), bar(3, 12.5)])).toBe(true);
    expect(liveOnlyChange(hist, [...hist, bar(4, 12.6)])).toBe(true);
  });
  it('a changed earlier bar, a new history or an empty list is a full repaint', () => {
    expect(liveOnlyChange(hist, [bar(1, 10), bar(2, 99), bar(3, 12)])).toBe(false);
    expect(liveOnlyChange(hist, [...hist, bar(4, 1), bar(5, 2)])).toBe(false);
    expect(liveOnlyChange(null, hist)).toBe(false);
    expect(liveOnlyChange(hist, [])).toBe(false);
  });
});

// T-1124 (owner 19 Oct console: 'Value is null' in the Candlestick renderer)
import {drawableCandles} from '../components/market-insight/CandlesChart.jsx';
describe('only complete bars reach the chart', () => {
  it('drops bars with a missing or non-numeric price', () => {
    const ok = {time: 1, open: 1, high: 2, low: 0.5, close: 1.5};
    expect(drawableCandles([ok, {time: 2, open: null, high: 2, low: 1, close: 1}, {time: 3, open: 1, high: 1, low: 1}, {time: 4, open: 'x', high: 1, low: 1, close: 1}, null])).toEqual([ok]);
    expect(drawableCandles(undefined)).toEqual([]);
  });
});
