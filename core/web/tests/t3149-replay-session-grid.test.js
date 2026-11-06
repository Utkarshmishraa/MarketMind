// T-3149: the Day replay's bars group from the session's real open the report names, never a 09:15 literal. Fails on the old
// code: a Muhurat (8 Nov 2026, open 14:20: NSE/FAOP/76940, NSE/CMTR/76941) 15-minute bucket opened at 14:15, before the market.
// Timelines are SIMULATED.
import { describe, expect, it } from 'vitest';
import desk from '../lib/desk-logic/desk-review.js';

const row = (day, hm, close) => ({candle: {open_time: `${day}T${hm}:00+05:30`, open: close, high: close + 1, low: close - 1, close}});
const clock = bar => new Date((bar.time + 19800) * 1000).toISOString().slice(11, 16);
const fives = (day, hh, mm, n) => Array.from({length: n}, (_, i) => {
  const t = hh * 60 + mm + 5 * i;
  return row(day, `${String(Math.floor(t / 60)).padStart(2, '0')}:${String(t % 60).padStart(2, '0')}`, 100 + i);
});

describe('replayBars', () => {
  it('starts a Muhurat 15-minute bucket at the real open', () => {
    const line = fives('2026-11-08', 14, 20, 11);
    const bars = desk.replayBars(line, line.length - 1, 15, '14:20');
    expect(bars.map(clock)).toEqual(['14:20', '14:35', '14:50', '15:05']);
    expect(bars[0]).toMatchObject({open: 100, close: 102});
  });
  it('keeps a normal day exactly', () => {
    const line = fives('2026-11-06', 9, 15, 15);
    expect(desk.replayBars(line, 14, 15, '09:15').map(clock)).toEqual(['09:15', '09:30', '09:45', '10:00', '10:15']);
    expect(desk.replayBars(line, 14, 60, '09:15').map(clock)).toEqual(['09:15', '10:15']);
    expect(desk.replayBars(line, 14, 5, '09:15')).toHaveLength(15);
  });
  it('draws nothing when the open is not known, and says so', () => {
    const line = fives('2026-11-07', 9, 15, 3);
    for (const open of [undefined, null, '', '9:15', 'soon', '25:00']) expect(desk.replayBars(line, 2, 15, open)).toEqual([]);
    expect(desk.REPLAY_TEXT.noOpen('2026-11-07')).toContain('open time is not known');
  });
});
