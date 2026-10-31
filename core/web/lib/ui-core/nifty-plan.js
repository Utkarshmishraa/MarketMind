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

/** T-2522 (live 31 Oct: the Dashboard's "Market trend" showed the raw code "RANGE"): the regime owner's trend codes
 *  (core/ideas/regime_vocab.py CANONICAL_TRENDS; its UNAVAILABLE is "no reading", never a trend) in plain words. ONE map
 *  for the Dashboard KPI and the Backtest regime rows. */
export const TREND_WORDS = Object.freeze({TREND_UP: 'Trend up', TREND_DOWN: 'Trend down', RANGE: 'Sideways'});

/** A trend code in words: {text, known}. A code with no word reads "Not known" (the caller keeps the code for its
 *  drawer), never the raw code. */
export function trendWord(code) {
  const text = TREND_WORDS[String(code ?? '')];
  return text ? {text, known: true} : {text: 'Not known', known: false};
}

/** "STALE · 3 min" (whole minutes, T-1445) only when the service marks the bias stale; '' otherwise. */
export function biasStale(bias, now) {
  if (!bias || !bias.stale) return '';
  const age = bias.as_of ? ageOf({asOf: bias.as_of, now, staleAfterS: 1}) : null;
  return age && age.state === 'stale' ? `STALE · ${coarseDuration(age.seconds)}` : 'STALE';
}

/** T-2507 (design 8.1/8.2): the plan's two NIFTY levels as numbers, from GET /premarket-plan `session_plan.today`
 *  ({bullish_above, bearish_below}); null when the plan has none. One reader for the Dashboard card and the Desk's
 *  "Against the plan" line (lib/desk-logic/against-plan.js). */
export function planLevels(today) {
  const lv = today?.levels || {};
  const above = num(lv.bullish_above), below = num(lv.bearish_below);
  return above === null && below === null ? null : {above, below};
}

/** Where a NIFTY price sits against the plan's levels: 'above' the bullish level, 'below' the bearish one, or
 *  'between'; null when the price or both levels are unknown. Words only: never a signal. */
export function planSide(levels, price) {
  const p = num(price);
  if (!levels || p === null) return null;
  if (levels.above !== null && p > levels.above) return 'above';
  if (levels.below !== null && p < levels.below) return 'below';
  return 'between';
}

/** The plain line for planSide: "NIFTY is above the bullish level" etc. */
export const PLAN_SIDE_WORDS = Object.freeze({
  above: 'NIFTY is above the bullish level',
  below: 'NIFTY is below the bearish level',
  between: 'NIFTY is between the two levels',
});
