// T-1452 (owner 19 Oct 09:30: "chart ws not working not fetching correct value"): a recorded stream tape (SIMULATED
// packets in the server's /zerodha/prices/stream shape) replayed through the chart's tick path. The drawn last candle
// must end on the stream LTP and keep the forming bar's real open / high / low. Fails on the old code: on 1m
// (`minute`) no live candle was built at all, and a pane fed with closed candles only opened the bar at the first tick.
import { describe, expect, it } from 'vitest';
import { liveBar, liveIntervalSeconds, nextLiveCandle } from '../components/chart/live-candle.js';
import { tickFor, withLiveCandle } from '../components/chart/pane-data.js';
import { closedCandles } from '../components/chart/model.js';

const sec = hms => Math.floor(Date.parse(`2026-10-19T${hms}+05:30`) / 1000);
const iso = hms => new Date(sec(hms) * 1000).toISOString();
const NOW_MS = sec('09:31:58') * 1000;
const SESSION = { schedule: { date: '2026-10-19', state: 'OPEN', verified: true, segments: { CM_CAS: { continuous: ['09:15', '15:15'] } } } };   // SIMULATED

function history(step, untilHms) {   // the history read at 09:31:58: closed bars and the bar under way (SIMULATED)
  const out = [];
  for (let t = sec('09:15:00'), i = 0; t <= sec(untilHms); t += step, i += 1) {
    out.push({ time: t, open: 25100 + i, high: 25110 + i, low: 25090 + i, close: 25105 + i, volume: 1000 + i });
  }
  return out;
}
const TAPE = [   // NIFTY ticks between 09:31:05 and 09:31:57, as the stream sent them
  ['09:31:05', 25118.4], ['09:31:20', 25131.9], ['09:31:41', 25084.05], ['09:31:57', 25122.75],
].map(([at, ltp]) => ({ source: 'KITE_WEBSOCKET', ws: { connected: true },
  prices: [{ symbol: 'NIFTY 50', exchange: 'NSE', ltp, priceAt: iso(at), receivedAt: iso(at), ageSeconds: (NOW_MS / 1000) - sec(at) }] }));

// `readFirst: false`: the ticks arrive before the history read lands (the stream opens at once, the read takes a while)
function replay(raw, timeframe, { readFirst = true } = {}) {
  const interval = liveIntervalSeconds(timeframe);
  let candle = null;
  for (const packet of TAPE) {
    const tick = tickFor(packet, 'NIFTY 50', 'NSE', 120, NOW_MS);
    if (tick) candle = nextLiveCandle(candle, tick, interval, readFirst ? raw : [], SESSION);
  }
  const { closed } = closedCandles(raw, timeframe, NOW_MS / 1000);
  return { candle, drawn: withLiveCandle(closed, liveBar(candle, raw)) };
}

describe('T-1452 the drawn last candle follows the recorded stream tape', () => {
  it.each([true, false])('5m: the forming 09:30 bar keeps its open / high / low from the read and closes on the last LTP (read first: %s)', readFirst => {
    const raw = history(300, '09:30:00');
    const { drawn } = replay(raw, '5minute', { readFirst });
    const last = drawn.at(-1);
    expect(last).toMatchObject({ time: sec('09:30:00'), open: raw.at(-1).open, high: 25131.9, low: 25084.05, close: 25122.75 });
    expect(drawn.at(-2).time).toBe(sec('09:25:00'));
  });

  it('1m: the stream builds the 09:31 candle (the 1m timeframe is `minute`)', () => {
    expect(liveIntervalSeconds('minute')).toBe(60);
    const raw = history(60, '09:31:00');
    const { drawn } = replay(raw, 'minute');
    expect(drawn.at(-1)).toMatchObject({ time: sec('09:31:00'), open: raw.at(-1).open, close: 25122.75 });
  });

  it('a history refresh of the bar under way widens high / low and never moves the close off the stream', () => {
    const ticks = { time: sec('09:30:00'), open: 25111, high: 25125, low: 25100, close: 25120 };
    const refreshed = [...history(300, '09:25:00'), { time: sec('09:30:00'), open: 25106, high: 25140, low: 25095, close: 25110, volume: 9 }];
    expect(liveBar(ticks, refreshed)).toEqual({ time: sec('09:30:00'), open: 25106, high: 25140, low: 25095, close: 25120, volume: 9 });
    expect(liveBar(ticks, history(300, '09:25:00'))).toBe(ticks);   // no read bar of that time: the ticks' bar as it is
  });
});
