// T-3097: a closed bar could take about two polls to appear. The old 60 s poll ran at any second of the minute, and a read
// right after a close answered before the server's background top-up was done. The poll now runs just after each whole
// minute (no extra read), plus ONE read when the answer says the top-up is running and the just-closed bar is missing.
import {describe, expect, it} from 'vitest';
import {CANDLE_POLL_MS, DAY_CANDLE_POLL_MS, READ_AFTER_CLOSE_MS, nextCandleReadMs} from '@/components/chart/model';

const BAR_15M = 900;
const CLOSE_MS = Date.parse('2026-11-05T05:00:00Z');   // 10:30 IST, a 15-minute bar's close (SIMULATED)
const barsUpTo = lastTimeSec => [{time: lastTimeSec - BAR_15M}, {time: lastTimeSec}];

/** Every read time of a viewer who opened the chart at `openMs`, with the server's answer per read. */
function reads(openMs, untilMs, answer, timeframe = '15minute') {
  const out = [];
  let at = openMs;
  while (at < untilMs) {
    out.push(at);
    at += nextCandleReadMs(timeframe, {nowMs: at, phase: 'session', ...answer(at)});
  }
  return out;
}

describe('T-3097 the candle read after a bar closes', () => {
  it('reads within seconds of the close however late in the minute the chart was opened, at no more than one read a minute', () => {
    for (const lateSec of [0, 7, 23, 41, 59]) {
      const open = CLOSE_MS - 10 * 60_000 + lateSec * 1000;
      const all = reads(open, CLOSE_MS + 60_000, () => ({candles: barsUpTo(CLOSE_MS / 1000 - BAR_15M)}));
      expect(all).toContain(CLOSE_MS + READ_AFTER_CLOSE_MS);
      // the old poll would have read 11 times in these 11 minutes; the alignment adds at most the first short gap
      expect(all.length).toBeLessThanOrEqual(12);
      const gaps = all.slice(2).map((t, i) => t - all[i + 1]);
      expect(new Set(gaps)).toEqual(new Set([CANDLE_POLL_MS]));
    }
  });

  it('one more read when the top-up is running and the just-closed bar is missing, then back to the minute', () => {
    const closing = CLOSE_MS / 1000 - BAR_15M;   // the bar that just closed starts here
    const answer = at => (at < CLOSE_MS + 2 * READ_AFTER_CLOSE_MS
      ? {candles: barsUpTo(closing - BAR_15M), tailPending: true}    // it is not in the answer yet
      : {candles: barsUpTo(closing), tailPending: false});
    const all = reads(CLOSE_MS + READ_AFTER_CLOSE_MS, CLOSE_MS + 2 * CANDLE_POLL_MS, answer);
    expect(all.slice(0, 3)).toEqual([CLOSE_MS + READ_AFTER_CLOSE_MS, CLOSE_MS + 2 * READ_AFTER_CLOSE_MS, CLOSE_MS + READ_AFTER_CLOSE_MS + CANDLE_POLL_MS]);
  });

  it('a top-up that never finishes adds no read loop', () => {
    const stuck = () => ({candles: barsUpTo(CLOSE_MS / 1000 - 2 * BAR_15M), tailPending: true});
    const all = reads(CLOSE_MS + READ_AFTER_CLOSE_MS, CLOSE_MS + 5 * CANDLE_POLL_MS, stuck);
    expect(all.length).toBeLessThanOrEqual(6);
  });

  it('a pending answer that already holds the closed bar waits for the next minute', () => {
    const now = CLOSE_MS + READ_AFTER_CLOSE_MS;
    expect(nextCandleReadMs('15minute', {nowMs: now, phase: 'session', candles: barsUpTo(CLOSE_MS / 1000 - BAR_15M), tailPending: true})).toBe(CANDLE_POLL_MS);
  });

  it('off-market and for day candles the plain poll stays', () => {
    expect(nextCandleReadMs('15minute', {nowMs: CLOSE_MS + 1234, phase: 'off'})).toBe(CANDLE_POLL_MS);
    expect(nextCandleReadMs('day', {nowMs: CLOSE_MS + 1234, phase: 'session'})).toBe(DAY_CANDLE_POLL_MS);
    expect(nextCandleReadMs('week', {nowMs: CLOSE_MS + 1234, phase: 'session'})).toBe(DAY_CANDLE_POLL_MS);
  });
});
