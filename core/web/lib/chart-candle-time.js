// T-4281 (live review 20 Nov 2026: 'last closed 15:45' on an option chart, 'last closed 16:15' on an hourly index chart): when an
// intraday candle ends and which candles trade at all; the close is the served schedule's (sessionTimes), nothing is coded. Pure.
import {istDateKey} from './ist-format';
import {LAYOUT} from './ui-layout.js';
import {eraFor, hm} from './market-calendar.js';
import {sessionTimes} from './session-phase';

export const INTERVAL_SECONDS = { minute: 60, '5minute': 300, '15minute': 900, '60minute': 3600 };
export const isIntraday = tf => tf in INTERVAL_SECONDS;
const dayOf = sec => (Number.isFinite(Number(sec)) ? istDateKey(new Date(Number(sec) * 1000)) : null);

/** The end of an IST day's last trading minute for a series: freezeKind 'index' | 'cas' = the cash close (CM_NONCAS), else the F&O continuous end. */
export function sessionEndSec(schedule, iso, kind = null) {
  if (!schedule || !iso) return null;
  const era = eraFor(schedule, iso), t = sessionTimes(era), cash = hm(era?.segments?.CM_NONCAS?.continuous?.[1]);
  const end = kind === 'index' || kind === 'cas' ? (Number.isFinite(cash) ? cash : t.cmClose) : t.foCont?.[1];
  return typeof end === 'number' && Number.isFinite(end) ? Math.floor(Date.parse(`${iso}T00:00:00+05:30`) / 1000) + end * 60 : null;
}

/** When the candle starting at `time` ends: its interval, never after that day's close (an hourly candle from 15:15 ends 15:30). */
export function candleEnd(time, timeframe, schedule = null, kind = null) {
  const end = time + INTERVAL_SECONDS[timeframe], close = isIntraday(timeframe) ? sessionEndSec(schedule, dayOf(time), kind) : null;
  return close !== null && time < close && end > close ? close : end;
}

/** The intraday candles that start inside their day's session (all of them when the schedule is unread). */
export function inSessionCandles(candles, timeframe, schedule = null, kind = null) {
  if (!schedule || !isIntraday(timeframe) || !Array.isArray(candles)) return candles;
  const ends = new Map();
  return candles.filter(c => {
    const day = dayOf(c?.time);
    if (!ends.has(day)) ends.set(day, sessionEndSec(schedule, day, kind));
    return ends.get(day) === null || c.time < ends.get(day);
  });
}

/** Epoch seconds of an ISO time, null when unreadable. */
export const epochOf = iso => { const t = Date.parse(iso || ''); return Number.isFinite(t) ? Math.floor(t / 1000) : null; };

/** Why a signal candle cannot be marked in these candles, in words ('' when it can: `index` >= 0). */
function missingWhy(candles, signalAt) {
  if (!candles.length) return 'no candles were read';
  if (signalAt === null) return 'the signal time was not stored';
  if (signalAt < candles[0].time) return 'the signal is before the candles read (an earlier session)';
  if (signalAt >= candles.at(-1).time + 1) return 'the signal is after the newest candle read';
  return 'this series has no candle at the signal time';
}

/**
 * The candles to draw and the signal candle among them. `candles`: the series read (ascending); `trigger`: the served block;
 * `seconds`: the candle length of the series. The window is the last `snippet.candles`, widened back to `snippet.lead`
 * candles before the signal when the signal is older (when that would be more than `snippet.maxCandles` the last ones stay). The signal candle is the one
 * that CLOSED at the signal time (its open is the close minus the candle length). Returns {candles, signalTime, nowTime,
 * state: 'ok' | 'no-candles' | 'no-signal', why}: 'no-signal' still draws the candles, without the mark, and says why.
 */
export function snippetWindow(candles, trigger, seconds = INTERVAL_SECONDS['5minute']) {
  const list = Array.isArray(candles) ? candles.filter(c => Number.isFinite(c?.time)) : [];
  if (!list.length) return {candles: [], signalTime: null, nowTime: null, state: 'no-candles', why: 'no candles were read'};
  const closeAt = epochOf(trigger?.signal?.at);
  const opened = closeAt === null ? null : closeAt - seconds;
  const index = opened === null ? -1 : list.findIndex(c => c.time <= opened && opened < c.time + seconds);
  let start = Math.max(0, list.length - LAYOUT.snippet.candles);
  if (index >= 0 && index < start && list.length - Math.max(0, index - LAYOUT.snippet.lead) <= LAYOUT.snippet.maxCandles) start = Math.max(0, index - LAYOUT.snippet.lead);
  const shown = list.slice(start);
  const marked = index >= start;
  return {candles: shown, signalTime: marked ? list[index].time : null, nowTime: shown.at(-1).time,
    state: marked ? 'ok' : 'no-signal',
    why: marked ? '' : index >= 0 ? 'the signal is further back than the candles drawn' : missingWhy(list, opened)};
}
