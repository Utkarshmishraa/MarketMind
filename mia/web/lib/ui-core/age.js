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

export function ageOf({asOf, now, staleAfterS, closed = false} = {}) {
  const at = toMs(asOf);
  const clock = toMs(now);
  if (!Number.isFinite(at) || !Number.isFinite(clock)) return {state: 'unavailable', seconds: null, text: 'Not available', tone: 'info'};
  const seconds = Math.max(0, Math.floor((clock - at) / 1000));
  if (closed) return {state: 'closed', seconds, text: 'close', tone: 'info'};
  const budget = Number.isFinite(staleAfterS) && staleAfterS > 0 ? staleAfterS : Infinity;
  if (seconds <= budget) return {state: 'fresh', seconds, text: durationText(seconds), tone: 'info'};
  return {state: 'stale', seconds, text: `STALE ${durationText(seconds)}`, tone: seconds > 3 * budget ? 'crit' : 'act'};
}
