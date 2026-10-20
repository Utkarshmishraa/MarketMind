// T-1124 (owner 19 Oct console: lightweight-charts 'Value is null'): no incomplete bar reaches any chart paint.
import { describe, expect, it } from 'vitest';
import { splitForming } from '../components/chart-v2/model';
import { cleanCandles } from '../components/market-insight/CandlesChart';

const bar = (time, close = 100) => ({ time, open: 100, high: 101, low: 99, close });

describe('T-1124 complete bars only', () => {
  it('the main chart drops a bar with a null, NaN or missing price before it is painted', () => {
    const list = [bar(60), { ...bar(120), close: null }, { ...bar(180), high: NaN }, { time: 240, open: 1, high: 2, low: 1 }, bar(300)];
    const { closed, forming } = splitForming(list, '1m', 10_000);
    expect([...closed, ...(forming ? [forming] : [])].map(c => c.time)).toEqual([60, 300]);
  });
  it('Insight charts reject NaN and Infinity as well as null', () => {
    expect(cleanCandles([bar(60), { ...bar(120), low: NaN }, { ...bar(180), open: Infinity }, { ...bar(240), time: NaN }]).map(c => c.time)).toEqual([60]);
  });
});
