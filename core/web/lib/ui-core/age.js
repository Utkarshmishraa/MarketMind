// @ts-nocheck T-4123: JSDoc backlog of tsconfig.checkjs.json; delete this line once the file checks clean
// T-1397 (T-1394 sections 2.1, 3.2 and 5): the ONE "how old is this number" rule for web and Desk. Pure ES module (no
// DOM, no fetch, no imports; the Desk loads it as /ui-core/age.js, wired in B3). Every live number has an age.
//
// ageOf({asOf, now, staleAfterS, closed}) -> {state, seconds, text, tone}
//   asOf: ISO string, epoch milliseconds or Date (when the value was true); now: the same kinds (the caller's clock, so
//   tests use a fixed clock); staleAfterS: the budget in seconds for this value.
//   state 'unavailable': no or unreadable asOf            -> text "Not available", tone 'info'
//   state 'closed':      market closed (closed: true)     -> text "close",         tone 'info' (last session's value)
//   state 'fresh':       age <= staleAfterS               -> text "7 s" / "3 min" / "2 h" / "3 d", tone 'info'
//   state 'stale':       age >  staleAfterS               -> text "STALE 3 min", tone 'act' (amber), 'crit' over 3x
// A small clock skew (asOf slightly in the future) reads as 0 s, never a negative age.

const toMs = v => (v instanceof Date ? v.getTime() : typeof v === 'number' ? v : typeof v === 'string' && v ? Date.parse(v) : NaN);

export function durationText(seconds) {
  const s = Math.max(0, Math.floor(seconds));
  if (s < 60) return `${s} s`;
  if (s < 3600) return `${Math.floor(s / 60)} min`;
  if (s < 86400) return `${Math.floor(s / 3600)} h`;
  return `${Math.floor(s / 86400)} d`;
}

/** durationText for a value that may be missing: null when `seconds` is not a number (T-2507: was ai/model.ts fmtAge). */
export function durationOrNull(seconds) {
  return typeof seconds === 'number' && Number.isFinite(seconds) ? durationText(seconds) : null;
}

// T-2113: `stale` = the source's own verdict (e.g. the Tracker day net: a price older than its quote age in the session);
// true marks the value STALE whatever its age here, so a page never calls a figure fresh that its source calls stale.
export function ageOf({asOf, now, staleAfterS, closed = false, stale = false} = {}) {
  const at = toMs(asOf);
  const clock = toMs(now);
  if (!Number.isFinite(at) || !Number.isFinite(clock)) return {state: 'unavailable', seconds: null, text: 'Not available', tone: 'info'};
  const seconds = Math.max(0, Math.floor((clock - at) / 1000));
  if (closed) return {state: 'closed', seconds, text: 'close', tone: 'info'};
  const budget = Number.isFinite(staleAfterS) && staleAfterS > 0 ? staleAfterS : Infinity;
  if (stale === true) return {state: 'stale', seconds, text: `STALE ${durationText(seconds)}`, tone: 'act'};
  if (seconds <= budget) return {state: 'fresh', seconds, text: durationText(seconds), tone: 'info'};
  return {state: 'stale', seconds, text: `STALE ${durationText(seconds)}`, tone: seconds > 3 * budget ? 'crit' : 'act'};
}

// T-1445 (owner 23 Oct evening: "each card is showing some timer, we don't want a timer running everywhere"): what an
// age SHOWS. A fresh value shows no chip at all (its exact time is the tooltip); only a value that is stale, closed or
// not available shows one, in coarse words with no seconds ("STALE 3 min", "Closed 15:30", "No data"). The shell re-reads
// the clock for these once a minute (AGE_TICK_MS), so nothing ticks. ONE place for web and Desk; card and KPI both call it.
export const AGE_TICK_MS = 60000;

/** HH:MM in IST (T-2114: also the folded lane's newest time, viewer-prefs.js foldSummary). */
export const ist = (ms, seconds) => new Intl.DateTimeFormat('en-GB', {timeZone: 'Asia/Kolkata', hour: '2-digit', minute: '2-digit', hourCycle: 'h23',
  ...(seconds ? {second: '2-digit'} : {})}).format(ms);

/** Whole minutes, never seconds: "1 min" for anything under two, "3 min", "2 h", "3 d". */
export function coarseDuration(seconds) {
  const s = Math.max(0, Math.floor(seconds));
  if (s < 3600) return `${Math.max(1, Math.floor(s / 60))} min`;
  return durationText(s);
}

/** {chip: text or '' (nothing to show), exact: "updated 19:42:10" or '', state, tone} for the same inputs as ageOf. */
export function ageChip(args = {}) {
  // the clock is read at the minute (AGE_TICK_MS): web and Desk show the same words whatever second they render in
  const clock = toMs(args.now);
  const a = ageOf({...args, now: Number.isFinite(clock) ? Math.floor(clock / AGE_TICK_MS) * AGE_TICK_MS : args.now});
  const at = toMs(args.asOf);
  const exact = Number.isFinite(at) ? `updated ${ist(at, true)}` : '';
  if (a.state === 'fresh') return {chip: '', exact, state: a.state, tone: a.tone, seconds: a.seconds};
  if (a.state === 'stale') return {chip: `STALE · ${coarseDuration(a.seconds)}`, exact, state: a.state, tone: a.tone, seconds: a.seconds};
  // owner 5 Nov 02:06 ("time is not required as it's already displayed on top"): the top bar's clock and status chips say
  // the time and that the market is closed, so a closed value shows NO chip (its exact time stays the tooltip)
  if (a.state === 'closed') return {chip: '', exact, state: a.state, tone: a.tone, seconds: a.seconds};
  return {chip: 'No data', exact, state: a.state, tone: a.tone, seconds: null};
}

/** T-1431: the quote stale limit in seconds from the config/context body (GET /api/ideas/config-context), or null
 *  when it is not known.
 *  The ONE reader: the Kite chip and the index ages both call it, so no page can see a different limit. */
export function quoteStaleLimit(context) {
  const n = Number(context?.staleSeconds);
  return Number.isFinite(n) && n > 0 ? n : null;
}
