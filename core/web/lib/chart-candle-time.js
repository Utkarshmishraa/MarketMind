// T-4281 (live review 20 Nov 2026: 'last closed 15:45' on an option chart, 'last closed 16:15' on an hourly index chart): when an
// intraday candle ends and which candles trade at all; the close is the served schedule's (sessionTimes), nothing is coded. Pure.
import {istDateKey} from './ist-format';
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
