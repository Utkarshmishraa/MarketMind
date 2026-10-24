// T-1528: the day's NIFTY plan (GET /premarket-plan `session_plan`) in words, ONE builder for the Dashboard card
// (components/dashboard/NiftyPlanCard.jsx) and the Desk's NIFTY drawer (lib/desk-logic/desk-watch.js sessionPlanView).
// The two had drifted (status casing, "45 s" on one and minutes on the other). Pure: no DOM, no fetch; the service decides
// the status and the close time. Display only: never a signal, an approval or an order.
import {ageOf, coarseDuration} from './age.js';

const num = v => (typeof v === 'number' && Number.isFinite(v) ? v : null);

/** "22,450.5" or null: a plan level in en-IN grouping. */
export const planLevel = v => (num(v) === null ? null : v.toLocaleString('en-IN', {maximumFractionDigits: 2}));

/** The plan row's status words: "window closed 10:15", "window open until 10:15", "approved". */
export function planStatus(t) {
  if (!t) return '';
  if (t.status === 'LAPSED') return `window closed ${t.window_closes_ist || t.lapsed_at_ist || 'Not available'}`;
  if (t.status === 'PENDING') return t.window_closes_ist ? `window open until ${t.window_closes_ist}` : 'window open';
  return String(t.status || '').toLowerCase().replace(/_/g, ' ');
}

/** A past session's status: "closed 10:15" or the status in words. */
export const historyStatus = h => (h.status === 'LAPSED' ? `closed ${h.window_closes_ist || h.lapsed_at_ist || ''}`.trim()
  : String(h.status || '').toLowerCase().replace(/_/g, ' '));

/** "STALE · 3 min" (whole minutes, T-1445) only when the service marks the bias stale; '' otherwise. */
export function biasStale(bias, now) {
  if (!bias || !bias.stale) return '';
  const age = bias.as_of ? ageOf({asOf: bias.as_of, now, staleAfterS: 1}) : null;
  return age && age.state === 'stale' ? `STALE · ${coarseDuration(age.seconds)}` : 'STALE';
}
