// T-1029: trend lines through the server's confirmed swings (lib/chart-history.js trendLines).
import { describe, expect, it } from 'vitest';
import { LEVEL_GROUPS, trendLines } from '@/lib/chart-history';

const candles = [{ time: 100 }, { time: 200 }, { time: 300 }, { time: 400 }, { time: 500 }];
const sw = (kind, time, price) => ({ kind, time, price });

describe('trendLines', () => {
  it('draws rising support through the last two swing lows and extends it to the last candle', () => {
    const { lines, reason } = trendLines([sw('swing_low', 100, 10), sw('swing_low', 200, 11), sw('swing_low', 300, 12)], candles);
    expect(reason).toBe('');
    expect(lines).toHaveLength(1);
    expect(lines[0].id).toBe('trend_support');
    expect(lines[0].points).toEqual([{ time: 200, value: 11 }, { time: 300, value: 12 }, { time: 500, value: 14 }]);
  });

  it('draws falling resistance through the last two swing highs', () => {
    const { lines } = trendLines([sw('swing_high', 200, 50), sw('swing_high', 400, 46)], candles);
    expect(lines.map(l => l.id)).toEqual(['trend_resist']);
    expect(lines[0].points.at(-1)).toEqual({ time: 500, value: 44 });
  });

  it('T-1051: falling support and rising resistance are drawn too, named by slope (the old rule drew nothing in a range)', () => {
    const { lines } = trendLines([sw('swing_low', 100, 12), sw('swing_low', 300, 11), sw('swing_high', 100, 40), sw('swing_high', 300, 45)], candles);
    expect(lines.map(l => [l.id, l.label])).toEqual([['trend_support', 'Falling support (swing lows)'], ['trend_resist', 'Rising resistance (swing highs)']]);
  });

  it('draws nothing and says why when the swings are too few', () => {
    const none = trendLines([sw('swing_low', 100, 10)], candles);
    expect(none.lines).toEqual([]);
    expect(none.reason).toMatch(/No trend line/);
  });

  it('uses only swings inside the visible range and is a toggle in the Levels groups', () => {
    const { lines } = trendLines([sw('swing_low', 100, 9), sw('swing_low', 300, 10), sw('swing_low', 400, 12)], candles, { from: 250, to: 500 });
    expect(lines[0].points[0]).toEqual({ time: 300, value: 10 });
    expect(LEVEL_GROUPS.some(g => g.id === 'trend' && g.defaultOn)).toBe(true);
  });
});
