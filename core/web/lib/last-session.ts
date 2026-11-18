// T-1086 (live Sat 24 Oct: the Dashboard index cards and Options "At the money" said "Not available" while /charts showed
// Friday from cached candles): the market-data service answers off-market from the last completed session when no live
// Kite read is possible, labelled KITE_LAST_SESSION. The ONE label every page shows for such a figure.
import {istDateWeekday} from './ist-format';

export const LAST_SESSION_SOURCE = 'KITE_LAST_SESSION';

/** "last session · Fri 23 Oct" for a session day (YYYY-MM-DD, IST, or an ISO stamp); that session's figure, never live. */
export function lastSessionLabel(day: unknown): string {
  const key = day ? String(day).slice(0, 10) : '';
  const text = key ? istDateWeekday(`${key}T12:00:00+05:30`) : '';
  return `last session · ${text || key || 'day not given'}`;
}
