// The forming candle of a chart from Kite stream ticks (main chart, paired panes, contract quick view).
// T-1452 root cause (owner 19 Oct: "chart ws not working not fetching correct value"): two faults made the drawn last
// candle disagree with the stream LTP.
// 1. The 1m timeframe is `minute` (lib/chart-history TIMEFRAMES, model.INTERVAL_SECONDS), but this file kept its own
//    interval table keyed `1minute`, so on 1m no tick ever reached the chart: the last candle stayed on the history read.
//    The interval now comes from the one table in model.js.
// 2. The paired panes and the quick view passed only the CLOSED candles (and a tick that came before the history read
//    found no bar either), so the first tick of a bar already under way started a new candle at the tick price and
//    dropped the real open / high / low of the forming bar. Every chart now draws liveBar(): the ticks' bar on the
//    read's bar of the same time, at draw time.
// T-3142 (Muhurat Sun 8 Nov 2026, continuous from 14:20 by NSE/FAOP/76940 and NSE/CMTR/76941): the bucket anchor was a 09:15
// literal, so the first 15-minute candle of a Muhurat session was stamped 14:15, before the market opened. The anchor is
// now that day's continuous open from the shell's session answer (GET /api/ideas/session/mode, schedule block: the session
// owner core/shared/session.py, the same CM_CAS open as its grid_open). No answer, an unverified day, a day without a
// session or an answer for another day: no bucket, so no forming candle (the closed candles stay drawn and the chart says
// so, liveCandleNote), never a guessed bucket.
import { istNow } from '@/lib/market-calendar.js';
import { sessionTimes } from '@/lib/session-phase.js';
import { shellSessionSnapshot } from '@/lib/shell-session';
import { INTERVAL_SECONDS } from './model';

export const liveIntervalSeconds = timeframe => INTERVAL_SECONDS[timeframe] || null;

/** Epoch seconds of the continuous open of the IST day holding `epochSeconds`, or null when the answer cannot say. */
export function sessionOpenEpoch(epochSeconds, session = shellSessionSnapshot()) {
  const schedule = session?.schedule;
  const at = Math.floor(epochSeconds);
  const clock = istNow(at * 1000);
  if (!schedule || schedule.state !== 'OPEN' || schedule.verified !== true || !clock || schedule.date !== clock.date) return null;
  const open = sessionTimes(schedule).open;
  return Number.isFinite(open) ? at - Math.round(clock.minutes * 60) + open * 60 : null;
}

/** Open of the `intervalSeconds` bucket holding the tick on that session's grid, or null (no session answer: no bucket). */
export function liveBucketTime(epochSeconds, intervalSeconds, session = shellSessionSnapshot()) {
  const anchor = sessionOpenEpoch(epochSeconds, session);
  return anchor === null ? null : anchor + Math.floor((epochSeconds - anchor) / intervalSeconds) * intervalSeconds;
}

/** The line a chart shows while ticks arrive but no forming candle can be placed; '' otherwise. */
export function liveCandleNote(tick, intervalSeconds, session = shellSessionSnapshot()) {
  if (!tick || !intervalSeconds || sessionOpenEpoch(Number(tick.at), session) !== null) return '';
  return 'No forming candle: today\'s session times could not be read, so the latest ticks are not drawn. Closed candles are unaffected.';
}

/**
 * The ticks' own bar for the tick's bucket (open = first tick seen). `history`: the candle history read; a tick older
 * than its last bar is ignored. What is DRAWN is liveBar(), which puts this on the read's forming bar.
 */
export function nextLiveCandle(previous, tick, intervalSeconds, history = [], session = shellSessionSnapshot()) {
  const price = Number(tick?.ltp);
  const at = Number(tick?.at);
  if (!Number.isFinite(price) || price <= 0 || !Number.isFinite(at) || !Number.isFinite(intervalSeconds) || intervalSeconds <= 0) return previous;
  const time = liveBucketTime(at, intervalSeconds, session);
  if (time === null) return null;   // T-3142: no session answer: no forming candle, never a guessed bucket
  const last = Array.isArray(history) ? history.at(-1) : null;
  if (last && Number(last.time) > time) return previous;
  if (previous && Number(previous.time) > time) return previous;
  if (previous?.time === time) return { ...previous, high: Math.max(previous.high, price), low: Math.min(previous.low, price), close: price };
  return { time, open: price, high: price, low: price, close: price };
}

/**
 * The forming candle to draw: the ticks' bar on the history read's bar of the same time (its open, the wider high /
 * low, its volume), closing on the last tick. Applied at draw time, so a read that lands after the first ticks (or a
 * refresh of the bar under way) still corrects the drawn bar. Pure.
 */
export function liveBar(live, history = []) {
  if (!live) return null;
  const read = Array.isArray(history) ? history.at(-1) : null;
  if (!read || Number(read.time) !== Number(live.time) || ![read.open, read.high, read.low].every(v => Number.isFinite(Number(v)))) return live;
  const volume = Number(read.volume);
  return { ...live, open: Number(read.open), high: Math.max(live.high, Number(read.high)), low: Math.min(live.low, Number(read.low)),
    ...(Number.isFinite(volume) ? { volume } : {}) };
}

/** The forming candle to draw after `closed`, or null: newer than the last closed candle, with all four prices. */
export function formingToDraw(closed, candle) {
  const last = Array.isArray(closed) ? closed.at(-1) : null;
  if (!candle || (last && candle.time <= last.time)) return null;
  return [candle.open, candle.high, candle.low, candle.close].every(v => Number.isFinite(Number(v)) && v !== null) ? candle : null;   // T-1124
}

/**
 * Owner 6 Nov ("zoom in and out"): every repaint set only the closed candles and added the forming one back afterwards, so
 * the time scale lost its last bar and regained it; a window panned back from the latest bar stayed one bar further left
 * each time. The repaint now carries the forming candle, so the bars never shrink and the library keeps the window.
 */
export function candlesToPaint(closed, candle) {
  const forming = formingToDraw(closed, candle);
  return forming ? [...closed, forming] : closed;
}

/** "time open high low close" of a drawn live candle, for the chart's data-live-ohlc attribute (tests, live checks). */
export const liveOhlcText = c => (c ? [c.time, c.open, c.high, c.low, c.close].join(' ') : undefined);
