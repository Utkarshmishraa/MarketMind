// T-1029: trend lines through the server's confirmed swings (lib/chart-history.js trendLines).
import { describe, expect, it } from 'vitest';
import { LEVEL_GROUPS, MAIN_TREND_K, swingPoints, trendLines } from '@/lib/chart-history';

const candles = [{ time: 100 }, { time: 200 }, { time: 300 }, { time: 400 }, { time: 500 }];
const sw = (kind, time, price) => ({ kind, time, price });

describe('trendLines', () => {
  it('draws support through the lowest swing low of each half of the view and extends it to the last candle', () => {
    const { lines, reason } = trendLines([sw('swing_low', 100, 10), sw('swing_low', 200, 11), sw('swing_low', 300, 12)], candles);
    expect(reason).toBe('');
    expect(lines).toHaveLength(1);
    expect(lines[0].id).toBe('trend_support');
    expect(lines[0].points).toEqual([{ time: 100, value: 10 }, { time: 300, value: 12 }, { time: 500, value: 14 }]);
  });

  it('T-1051 live check: the line spans the view, not an hour-long stub through the last two swings', () => {
    // 16 Oct NIFTY 5m: the last two lows (14:25, 14:55) drew a stub at the right edge; the halves' lowest lows span the day
    const lows = [[1000, 23110.5], [2200, 23098.65], [3700, 23087.35], [5600, 23072.35], [7400, 23077.5]].map(([t, p]) => sw('swing_low', t, p));
    const { lines } = trendLines(lows, [{ time: 0 }, { time: 9000 }]);
    expect(lines[0].points.slice(0, 2)).toEqual([{ time: 3700, value: 23087.35 }, { time: 5600, value: 23072.35 }]);
    expect(lines[0].label).toBe('Falling support (swing lows)');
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

// T-1118 (owner 19 Oct: "even when trend is changed trend line stays there")
describe('trend line breaks', () => {
  const bars = (closes) => closes.map(([time, close]) => ({ time, close }));
  it('ends a support line at the first close below it and names the break time', () => {
    // rising support 100 @10, 300 @12 (slope 0.01/s); at 400 the line is 13, the close 12.5 breaks it
    const { lines } = trendLines([sw('swing_low', 100, 10), sw('swing_low', 300, 12)], bars([[100, 10.5], [200, 11.5], [300, 12.5], [400, 12.5], [500, 11]]));
    expect(lines[0].points.at(-1)).toEqual({ time: 400, value: 13 });
    expect(lines[0].broken).toBe(400);
    expect(lines[0].label).toMatch(/^Rising support \(swing lows\) · broken \d\d:\d\d$/);
  });
  it('redraws through the two newer swings after the break', () => {
    // line 100 @10 -> 300 @12 breaks at 400 (close 12.5 < 13); the swings after it (450 @12.6, 470 @12.7) carry the new line
    const swings = [sw('swing_low', 100, 10), sw('swing_low', 300, 12), sw('swing_low', 450, 12.6), sw('swing_low', 470, 12.7)];
    const { lines } = trendLines(swings, bars([[100, 10.5], [300, 12.5], [400, 12.5], [450, 12.7], [470, 12.8], [480, 12.8]]));
    expect(lines[0].points.slice(0, 2)).toEqual([{ time: 450, value: 12.6 }, { time: 470, value: 12.7 }]);
    expect(lines[0].label).toBe('Rising support (swing lows)');
    expect(lines[0].broken).toBeNull();
  });
  it('keeps extending an unbroken line, and a resistance breaks on a close above', () => {
    const ok = trendLines([sw('swing_low', 100, 10), sw('swing_low', 300, 12)], bars([[300, 12.5], [400, 13.2], [500, 14.1]]));
    expect(ok.lines[0].broken).toBeNull();
    expect(ok.lines[0].points.at(-1)).toEqual({ time: 500, value: 14 });
    const res = trendLines([sw('swing_high', 100, 50), sw('swing_high', 300, 48)], bars([[300, 47.5], [400, 47.9], [500, 48.2]]));
    expect(res.lines[0].broken).toBe(400);
  });
});

// T-1122 (owner 19 Oct: "trend line is totally wrong and not dynamic at all")
describe('trend lines from the candles themselves', () => {
  // 5m series: swing lows at 900 (100), 2700 (104), 3900 (106); swing highs at 1800 (112), 3300 (111)
  const lows = [108, 104, 100, 105, 109, 111, 108, 106, 104, 107, 109, 108, 106, 107, 108];
  const series = lows.map((l, i) => ({time: (i + 1) * 300, low: l, high: [110, 108, 104, 108, 111, 112, 110, 109, 107, 109, 111, 110, 108, 109, 110][i], open: l + 1, close: l + 2}));
  it('uses the server fractal rule (k = 2) on the candles', () => {
    expect(swingPoints(series).map(s => [s.kind, s.time])).toEqual([['swing_low', 900], ['swing_high', 1800], ['swing_low', 2700], ['swing_high', 3300], ['swing_low', 3900]]);
  });
  it('draws support through the two most recent swing lows and resistance through the two most recent swing highs', () => {
    const {lines} = trendLines([], series);
    const sup = lines.find(l => l.id === 'trend_support'), res = lines.find(l => l.id === 'trend_resist');
    expect(sup.points.slice(0, 2)).toEqual([{time: 2700, value: 104}, {time: 3900, value: 106}]);
    expect(sup.label).toMatch(/^Rising support/);
    expect(res.points.slice(0, 2)).toEqual([{time: 1800, value: 112}, {time: 3300, value: 111}]);
    expect(res.label).toMatch(/^Falling resistance/);
  });
  it('a newly confirmed swing moves the line (dynamic)', () => {
    const more = [...series, ...[[103, 106], [101, 104], [99, 102], [102, 105], [104, 107]].map(([l, h], i) => ({time: (16 + i) * 300, low: l, high: h, open: l + 1, close: l + 1.5}))];
    const sup = trendLines([], more).lines.find(l => l.id === 'trend_support');
    expect(sup.points[1]).toEqual({time: 18 * 300, value: 99});
  });
});

// T-1123 (owner 19 Oct: "keep the short-term lines and also draw the session's main trend lines from bigger swings")
describe('main trend lines', () => {
  // a falling day: big waves (period 24 bars) on a downward drift, with small 4-bar wiggles on top
  const day = Array.from({length: 75}, (_, i) => {
    const c = 23200 - i * 4 + 40 * Math.sin(i * Math.PI / 12) + 6 * Math.sin(i * Math.PI / 2);
    return {time: (i + 1) * 300, open: c, high: c + 5, low: c - 5, close: c};
  });
  it('draws main lines from swings that stand out from 5 candles on each side, next to the short-term lines', () => {
    const {lines} = trendLines([], day);
    const ids = lines.map(l => l.id);
    expect(ids).toEqual(expect.arrayContaining(['trend_support', 'trend_main_support', 'trend_main_resist']));
    expect(ids).not.toContain('trend_resist');   // every short-term resistance here has closes through it: correctly none
    expect(swingPoints(day, MAIN_TREND_K).length).toBeLessThan(swingPoints(day).length);
    const mainRes = lines.find(l => l.id === 'trend_main_resist');
    expect(mainRes.label).toMatch(/^Main falling resistance/);
    expect(mainRes.points[1].time - mainRes.points[0].time).toBeGreaterThan(10 * 300);   // spans a session-scale move
  });
});
