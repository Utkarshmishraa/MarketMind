// T-906 (SSOT-06): the span in which a user's fill can be valid, read from the session schedule
// (config/session_schedule.yaml, parsed by the server config loaders). It mirrors mia/market_schedule.py
// Schedule.trading_window, which the Trade Tracker uses to check the same fill: the earliest continuous open and the
// latest end of continuous trading or of a closing auction over all segments of the day's era (closing-auction era:
// F&O trades to its own close, after the cash close). No clock literal: a missing schedule or era gives null.
import {eraFor, hm, hmText, nearestSession, phaseAt} from '@/components/dashboard-v2/schedule';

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

// ── market session (owner 17 Oct: "STALE · fills synced 11:08" on a Saturday; T-913: the one client copy) ───────────
// Whether the exchange session is running, from the session schedule and the NSE holiday calendar the server already
// sends (personal-v2/server-config.js, GET /api/shell/context: config.schedule / config.calendar), by the Dashboard's
// phaseAt. The old checks were clock literals (Personal trades: >= '15:30:00'; the header: 09:15-15:30 weekdays;
// Portfolio: 9.25-15.5 h), so a holiday counted as "in session" and the close was named 15:30 although F&O trades to
// 15:40 and the cash closing auction runs to 15:35 since 3 Aug 2026 (era NSE-CAS-2026-08).
const IN_SESSION = new Set(['OPENING', 'SESSION', 'AUCTION', 'POSTAUCTION']);
const OUT_OF_SESSION = new Set(['EARLY', 'PREOPEN', 'CLOSED', 'WEEKEND', 'HOLIDAY']);
const sessionDay = iso => (/^\d{4}-\d{2}-\d{2}$/.test(String(iso || ''))
  ? new Date(`${iso}T12:00:00+05:30`).toLocaleDateString('en-IN', {weekday: 'short', day: 'numeric', month: 'short', timeZone: 'Asia/Kolkata'}) : null);
/**
 * {state: 'open' | 'closed' | 'unknown', closed, phase, title}. 'unknown' (schedule unreadable, day UNVERIFIED) never
 * claims "closed": callers then keep their STALE warning, the safe side.
 */
export function marketSession(config, now = Date.now()) {
  if (!config?.schedule) return {state: 'unknown', closed: false, phase: null, title: 'Market session unknown: session schedule unreadable.'};
  let phase = null;
  try { phase = phaseAt({schedule: config.schedule, calendar: config.calendar, rules: {}}, now); } catch { phase = null; }
  const id = phase?.id || null;
  if (IN_SESSION.has(id)) return {state: 'open', closed: false, phase: id, title: ''};
  if (!OUT_OF_SESSION.has(id)) return {state: 'unknown', closed: false, phase: id, title: `Market session unknown${phase?.reason ? `: ${phase.reason}` : ''}.`};
  const t = phase.times || {};
  const next = id === 'WEEKEND' || id === 'HOLIDAY' || id === 'CLOSED' ? sessionDay(phase.next || nearestSession(config.schedule, config.calendar, phase.date, 1)) : null;
  const why = id === 'WEEKEND' ? 'Weekend: no NSE session today'
    : id === 'HOLIDAY' ? 'NSE holiday: no session today'
      : id === 'CLOSED' ? `F&O closed at ${t.foCont ? hmText(t.foCont[1]) : 'the close (time UNAVAILABLE)'} today`
        : `Before the open${t.open != null ? ` at ${hmText(t.open)}` : ''}`;
  return {state: 'closed', closed: true, phase: id,
    title: `${why}${next ? `; next session ${next}` : ''}. Nothing trades, so fills and prices are as of the last read, not stale (config/session_schedule.yaml, market_calendar.json).`};
}

/** The header's short session word from the schedule (used only when the Orchestrator calendar is unreachable). */
export function sessionWord(market) {
  const phase = market?.phase;
  if (market?.state === 'open') return 'Session hours';
  if (phase === 'WEEKEND') return 'Weekend';
  if (phase === 'HOLIDAY') return 'Holiday';
  if (phase === 'EARLY' || phase === 'PREOPEN') return 'Pre-open';
  if (phase === 'CLOSED') return 'After close';
  return 'Session ?';
}
