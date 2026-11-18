// T-2507 / T-2509 W (design 8.1 / 8.2 Desk, owner 31 Oct 2026): "Room today", the Desk's one advisory fact about today's
// losses against YOUR OWN daily-loss limit. The server computes it once (core/ideas/room_today.py room, served on
// GET /api/ideas/risk-day as `room_today`: {limit, used, left, losses_in_a_row, warn_at, state OK|NEAR|OVER|
// NO_LIMIT|UNKNOWN, source, set_at, enforcement ADVISORY, blocking false, reason}); this file only words it. Advisory
// only (D-006): it never blocks, gates, sizes or approves anything, and it changes only the KPI's colour (amber near the
// limit, red past it). UNKNOWN is never shown as room left. A risk-day body without `room_today` (an older decisions
// service during a deploy) is "Not known" with that reason, never a figure of our own. Pure; words via lib/ui-core/money.js.
// T-2624 (live check Sun 1 Nov 2026: "Rs 21,503 lost today" on a Sunday): the served `used` is the WORST-CASE day loss
// (realised net + each open leg's loss at its stop), so it is never "lost today". The two facts are worded apart from
// the risk-day body's own day facts: a realised loss (`realised_net` < 0, today's closed trades) is "lost today" only on
// a session day, and the open legs' loss at their stops (`open_risk`) is "at risk if the stop is hit". Whether today is a
// session is the served calendar's answer (lib/market-calendar.js dayState on schedule.session_days), never a clock rule
// here; on a weekend or holiday the KPI says there is no session today and nothing is called today's loss.
import {sentenceMoney} from './ui-core/money.js';
import {dayState, istNow} from './market-calendar.js';

// A served JSON body: its fields are read as the server sends them.
// eslint-disable-next-line @typescript-eslint/no-explicit-any
type Served = Record<string, any>;
const num = (v: unknown): number | null => (typeof v === 'number' && Number.isFinite(v) ? v : null);
const obj = (v: unknown): Served | null => (v && typeof v === 'object' && !Array.isArray(v) ? (v as Served) : null);
/** The served state -> the KPI tone (advisory colours only). */
const TONE: Readonly<Record<string, string>> = Object.freeze({OK: 'ok', NEAR: 'act', OVER: 'crit', NO_LIMIT: 'info', UNKNOWN: 'act'});

/**
 * -> {state, limit, used, left, streak, value, change, tone, reason}
 *   state: the served state ('NOT_SERVED' when the body has none), value / change: the KPI's value line and its second
 *   line, tone: 'ok' | 'act' | 'crit' | 'info', reason: why there is no value (UNKNOWN, unreadable, not served).
 *   session = sessionToday(...) (null when not known: then nothing is called today's loss either).
 */
export type RoomToday = {state: string; limit: number | null; used: number | null; left: number | null; streak: number | null;
  value: string | null; change: string; tone: string; reason: string; account?: string | null};
export function roomToday(riskDay: unknown, {session = null}: {session?: string | null} = {}): RoomToday {
  const d = obj(riskDay);
  if (!d) return {state: 'UNKNOWN', limit: null, used: null, left: null, streak: null, value: null, change: '', tone: 'info', reason: 'the trades service did not answer with today’s loss'};
  const r = obj(d.room_today);
  if (!r || !Object.hasOwn(TONE, r.state)) {
    return {state: 'NOT_SERVED', limit: null, used: null, left: null, streak: null, value: null, change: '', tone: 'info',
      reason: 'the decisions service did not send Room today (an older version may be answering during a deploy)'};
  }
  const limit = num(r.limit), used = num(r.used), left = num(r.left), streak = num(r.losses_in_a_row);
  const streakText = streak === null ? null : `${streak} loss${streak === 1 ? '' : 'es'} in a row`;
  const realised = num(d.realised_net), atRisk = num(d.open_risk);
  const closedDay = session === 'WEEKEND' || session === 'HOLIDAY';
  const lostText = session === 'OPEN' && realised !== null && realised < 0 ? `${sentenceMoney(-realised)} lost today` : null;
  // committee review 13 Nov 2026 (action 2): an open risk the server could not total is "at least" its measured legs,
  // with the legs it could not measure named, never blank
  const floor = num(d.open_risk_at_least);
  const unknown = (Array.isArray(d.open_risk_unknown) ? d.open_risk_unknown : []).filter(Boolean);
  const riskText = atRisk !== null ? (atRisk > 0 ? `${sentenceMoney(atRisk)} at risk if the stop is hit` : null)
    : floor !== null ? `at least ${sentenceMoney(floor)} at risk if the stops are hit${unknown.length ? ` (not counted: ${unknown.join(', ')})` : ''}` : null;
  let value: string | null = null, change = '', reason = '', tone = TONE[r.state];
  if (closedDay) {
    value = session === 'HOLIDAY' ? 'No session today (holiday)' : 'No session today';
    change = [riskText, limit !== null ? `limit ${sentenceMoney(limit)}` : null].filter(Boolean).join(' · ');
    tone = 'info';
  } else if (r.state === 'NO_LIMIT') { value = 'No limit set'; change = [lostText, riskText, streakText].filter(Boolean).join(' · '); }
  // T-3357 (live 12-13 Nov: Room today read "Not known" with NIFTY / BANKNIFTY JAN FUT open and its 72k at the stops
  // nowhere): an unknown worst case hides only the worst case; the facts that ARE known (today's realised loss, the open
  // risk or its measured floor) stay on the second line beside the reason, never dropped and never shown as room left
  else if (r.state === 'UNKNOWN') { reason = `Not known: ${r.reason || "today's loss could not be read"}`; change = [limit !== null ? `limit ${sentenceMoney(limit)}` : null, lostText, riskText, streakText].filter(Boolean).join(' · '); }
  else {
    value = r.state === 'OVER' ? `Over by ${sentenceMoney(Math.abs(left ?? 0))}` : `${sentenceMoney(left)} left`;
    change = [limit !== null ? `of ${sentenceMoney(limit)}` : null, lostText, riskText, streakText].filter(Boolean).join(' · ');
  }
  // committee review 13 Nov 2026 (action 6): with two Kite accounts Room today is the main book's (served `scope`);
  // the second line names it first, so it is never read as both accounts together
  const account = typeof d.scope?.label === 'string' && d.scope.label.trim() ? d.scope.label.trim() : null;
  if (account) change = [account, change].filter(Boolean).join(' · ');
  return {state: r.state, limit, used, left: r.state === 'UNKNOWN' ? null : left, streak, value, change, tone, reason, account};
}

/** The served calendar's answer for the IST day of `now` (OPEN | WEEKEND | HOLIDAY | SPECIAL_PENDING), or null. */
export function sessionToday(sessionDays: unknown, now?: unknown): string | null {
  const ist = istNow(now);
  return ist ? dayState(sessionDays, ist.date) : null;
}
