// T-906 (SSOT-06): the span in which a user's fill can be valid, read from the session schedule
// (config/session_schedule.yaml, parsed by the server config loaders). It mirrors mia/market_schedule.py
// Schedule.trading_window, which the Trade Tracker uses to check the same fill: the earliest continuous open and the
// latest end of continuous trading or of a closing auction over all segments of the day's era (closing-auction era:
// F&O trades to its own close, after the cash close). No clock literal: a missing schedule or era gives null.
import {eraFor, hm, hmText} from '@/components/dashboard-v2/schedule';

/** {open, close} minutes after midnight IST plus 'HH:MM' texts, or null when the schedule cannot say. */
export function tradingWindow(schedule, isoDay) {
  if (!schedule || !isoDay) return null;
  const era = eraFor(schedule, isoDay);
  const segments = era?.segments && typeof era.segments === 'object' ? Object.values(era.segments) : [];
  const starts = [], ends = [];
  for (const seg of segments) {
    const cont = Array.isArray(seg?.continuous) ? seg.continuous.map(hm) : [];
    if (cont.length === 2 && cont.every(Number.isFinite)) { starts.push(cont[0]); ends.push(cont[1]); }
    const auction = Array.isArray(seg?.auction) ? hm(seg.auction[1]) : null;
    if (Number.isFinite(auction)) ends.push(auction);
  }
  if (!starts.length || !ends.length) return null;
  const open = Math.min(...starts), close = Math.max(...ends);
  return {open, close, openText: hmText(open), closeText: hmText(close)};
}

/** True when 'HH:MM' lies inside the window (both ends inclusive, as the Trade Tracker checks). */
export function inTradingWindow(hhmm, window) {
  const t = hm(hhmm);
  return Number.isFinite(t) && Boolean(window) && t >= window.open && t <= window.close;
}
