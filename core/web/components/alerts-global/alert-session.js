// Owner reports 19 Nov 2026 (19:08 and 19:31 IST, market closed since 15:30): "plan exit alert is ringing even now", and a Critical
// line "BAJAJFINSV DEC 1880 CE · Still holding after your plan ended ... 3 h 20 min" still on screen. The ONE place that says what the
// market is doing for the alert surfaces, from the state the shell serves (GET /api/ideas/session/mode, from core/shared/session.py,
// published by lib/use-shell-status.js through lib/shell-session.ts): its phase `mode` and today's trading window (`schedule.segments`).
// No time of day is written here. Pure; decision support only: nothing here acknowledges, hides or orders anything.
import {effectContractName} from './surfaces';

const OPEN_MODES = Object.freeze(['LIVE', 'CLOSING']);
const IST_OFFSET = '+05:30';
const istDay = (ms) => new Date(ms + 330 * 60_000).toISOString().slice(0, 10);   // IST has no daylight saving: a fixed 5 h 30 min

/** {date, open, close} (ms) of the served day's trading window (the earliest open and the latest close of its segments), or null
 *  when the day is not verified and open, or the shell served no schedule. */
export function sessionWindow(session) {
  const sch = session && typeof session === 'object' ? session.schedule : null;
  if (!sch || sch.state !== 'OPEN' || sch.verified !== true || typeof sch.date !== 'string') return null;
  const spans = Object.values(sch.segments && typeof sch.segments === 'object' ? sch.segments : {})
    .map((seg) => (seg && Array.isArray(seg.continuous) ? seg.continuous : null)).filter((c) => c && c.length === 2)
    .map(([from, to]) => [Date.parse(`${sch.date}T${from}:00${IST_OFFSET}`), Date.parse(`${sch.date}T${to}:00${IST_OFFSET}`)])
    .filter(([from, to]) => Number.isFinite(from) && Number.isFinite(to) && to > from);
  return spans.length ? {date: sch.date, open: Math.min(...spans.map((s) => s[0])), close: Math.max(...spans.map((s) => s[1]))} : null;
}
/** Is the market open at `now`? The served phase is live or closing AND `now` lies inside today's served window (a tab whose
 *  status read is paused keeps the last phase: it must not keep ringing past the close). Anything unknown is closed. */
export function sessionOpenNow(session, now) {
  const w = sessionWindow(session);
  return Boolean(w) && OPEN_MODES.includes(session.mode) && istDay(now) === w.date && now >= w.open && now < w.close;
}
/** Does the shell KNOW the market is closed at `now` (closed, pre-open, a holiday, a weekend, or a stale live phase past the
 *  served close)? An unread or unknown state is not "closed": nothing is calmed on a guess. */
export function marketClosedNow(session, now) {
  if (!session || typeof session !== 'object' || typeof session.mode !== 'string' || session.mode === 'UNKNOWN') return false;
  if (!OPEN_MODES.includes(session.mode)) return true;
  const w = sessionWindow(session);
  return Boolean(w) && !sessionOpenNow(session, now);   // live with no served window: not known closed
}

const SYSTEM_EVENTS = new Set(['SERVICE_DOWN', 'CAPTURE_LOSS', 'KITE_LOGIN', 'BACKUP_DRIVE_MISSING', 'NEWS_SOURCE_SILENT']);
const EXIT_EVENTS = new Set(['PLAN_EXIT_REACHED', 'PLAN_EXIT_NEAR', 'PLAN_EXIT_OVERDUE', 'TIME_EXIT', 'EXPIRY_EXIT']);
/** A critical alert on your trade (not system health, not an idea): the kind that rings and flashes while the market is open. */
const isTradeCritical = (e) => Boolean(e) && e.severity === 'critical' && !SYSTEM_EVENTS.has(e.event) && !e.service && !e.capture
  && !e.drive && !e.feed && !e.everyEvent && e.flow !== 'group' && e.flow !== 'summary';

/** The calm sentence for a trade alert still open after the close. */
export function afterCloseText(e) {
  const name = effectContractName(e) || String(e?.symbol || '').trim() || 'Your position';
  const what = EXIT_EVENTS.has(e?.event) ? 'was held past its plan exit' : e?.event === 'STOP_HIT' ? 'reached your stop' : 'still needs your decision';
  return `Open after the close: ${name} ${what} (for your next session).`;
}

/** Owner 19 Nov 2026 (the Critical line with "3 h 20 min" counting on past the close): once the shell says the market is closed, a
 *  critical alert on your trade stays listed, calm: warn tier, no flash, no sound, its own sentence and no counter ({afterClose}).
 *  Critical styling, the flash and the sound stay for the open market and for system health alerts. A closed-market answer from
 *  the shell is the one source; an unread state changes nothing. Pure on its input. */
export function calmAfterClose(effects, session, now) {
  if (!marketClosedNow(session, now)) return effects;
  return (effects || []).map((e) => {
    if (!isTradeCritical(e)) return e;
    const text = afterCloseText(e);
    return {...e, severity: 'warn', afterClose: true, sound: null, banner: false, visual: e.visual === 'none' ? 'none' : 'static', label: text, detail: text, text,
      parts: {subject: '', message: text, late: ''}, lateText: '', late: false};
  });
}
