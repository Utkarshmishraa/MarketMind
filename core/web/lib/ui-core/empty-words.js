// T-1098 (owner 19 Oct: "empty and waiting states differ page to page"): the words of THE empty / waiting state
// (components/ui/EmptyState), in three plain states. Pure ES module (no DOM, no fetch; imports only ui-core):
//   waiting     - data is expected: what it waits for, since when, and off-market when it can arrive
//   none        - an honest empty: nothing happened (not zero, not an error); `today` adds where the session stands
//   unavailable - the data cannot be read: the plain reason
// The session words read the shell's one GET /api/ideas/session/mode answer (core/orchestrator/session_mode.py over
// core/market_schedule.py; the web publishes it through lib/shell-session): no clock, weekday or holiday rule here, and the
// open time is the answer's own (pre-open countdown, or the schedule block it carries). In session, UNKNOWN or not read
// yet adds no session words (never a guessed "closed").
import {ist} from './age.js';

const HM = /^\d{2}:\d{2}$/;
const hmOf = ms => (Number.isFinite(ms) ? ist(ms) : '');

/** The day's first continuous open ('HH:MM') from the schedule block the session answer carries, or null. */
function scheduleOpen(session) {
  const segs = session?.schedule?.segments && typeof session.schedule.segments === 'object' ? Object.values(session.schedule.segments) : [];
  const opens = segs.map(s => (Array.isArray(s?.continuous) ? s.continuous[0] : null)).filter(t => HM.test(String(t || '')));
  return opens.length ? opens.sort()[0] : null;
}

/**
 * Where the session stands for an empty state: {phase, opensAt}.
 *   PRE_OPEN, or CLOSED on a trading day before the open -> 'before', opensAt 'HH:MM' from the answer
 *   HOLIDAY -> 'holiday'; CLOSED otherwise (after the close, weekend) -> 'closed'; anything else -> null
 * @param {any} session
 * @returns {{phase: 'before' | 'closed' | 'holiday' | null, opensAt: string | null}}
 */
export function sessionWords(session) {
  const mode = String(session?.mode || '');
  const asOf = session?.as_of ? Date.parse(session.as_of) : NaN;
  if (mode === 'PRE_OPEN') {
    const secs = session?.opens_in_seconds;
    // T-2855/T-2865: the countdown is whole seconds from a stamp with a fraction (09:03:20.693 + 699 s = 09:14:59.693), so
    // the open instant is rounded to its minute (09:15, the session owner's open), never cut down to 09:14
    const fromAnswer = typeof secs === 'number' && Number.isFinite(secs) && Number.isFinite(asOf)
      ? hmOf(Math.round((asOf + secs * 1000) / 60000) * 60000) : '';
    return {phase: 'before', opensAt: fromAnswer || scheduleOpen(session)};
  }
  if (mode === 'HOLIDAY') return {phase: 'holiday', opensAt: null};
  if (mode !== 'CLOSED') return {phase: null, opensAt: null};
  const open = scheduleOpen(session), now = hmOf(asOf);
  if (session?.trading_day && open && now && now < open) return {phase: 'before', opensAt: open};
  return {phase: 'closed', opensAt: null};
}

const WAIT_WHEN = {before: t => (t ? `Expected from ${t}` : 'Expected when the market opens'),
  holiday: () => 'Exchange holiday: expected at the next session', closed: () => 'Market closed: expected at the next session'};
const NONE_WHEN = {before: t => (t ? `Market opens at ${t}` : 'Market opens shortly'),
  holiday: () => 'Exchange holiday: no session today', closed: () => 'Market closed'};

/**
 * The words of an empty state: {title, reason, when}. `title` is null when the caller's `what` is not plain text (the
 * component then draws "Waiting for <what>" itself). `since`: an ISO stamp or epoch ms, shown as IST HH:MM.
 * @param {{state?: string, title?: any, what?: any, since?: string | number | null, reason?: any, session?: any, today?: boolean}} [o]
 * @returns {{title: any, reason: any, when: string}}
 */
export function emptyWords({state = 'none', title, what, since, reason, session, today = false} = {}) {
  const sw = sessionWords(session);
  if (state === 'waiting') {
    const sinceText = since ? hmOf(typeof since === 'number' ? since : Date.parse(since)) : '';
    return {title: title ?? (typeof what === 'string' ? `Waiting for ${what}` : what ? null : 'Waiting for data'), reason,
      when: [sinceText ? `since ${sinceText}` : '', sw.phase ? WAIT_WHEN[sw.phase](sw.opensAt) : ''].filter(Boolean).join(' · ')};
  }
  if (state === 'unavailable') return {title: title ?? 'Not available', reason: reason ?? 'the source did not answer', when: ''};
  return {title: title ?? 'Nothing today', reason, when: today && sw.phase ? NONE_WHEN[sw.phase](sw.opensAt) : ''};
}

/** The same words as one plain line ("Waiting for Kite fills · Expected from 09:15"), for a KPI reason or a title.
 * @param {{state?: string, title?: string, what?: string, since?: string | number | null, reason?: string, session?: any, today?: boolean}} [o] */
export function emptyLine(o = {}) {
  const w = emptyWords(o);
  return [w.title, typeof w.reason === 'string' ? w.reason : '', w.when].filter(Boolean).join(' · ');
}

/** T-2856 (live 5 Nov 09:04: Holdings 'Today ₹0 0.00%' before the open, Trades 'Market opens at 09:14'): the ONE
 *  before-the-open line of a figure about today (Trades and Holdings): "Waiting for <what> · Expected from 09:15", the
 *  open from the session answer. '' when the session is not before today's open (the figure is shown as it is).
 * @param {any} session
 * @param {string} what */
export function beforeOpenLine(session, what) {
  return sessionWords(session).phase === 'before' ? emptyLine({state: 'waiting', what, session}) : '';
}
