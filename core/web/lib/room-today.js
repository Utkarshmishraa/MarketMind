// T-2507 / T-2509 W (design 8.1 / 8.2 Desk, owner 31 Oct 2026): "Room today", the Desk's one advisory fact about today's
// losses against YOUR OWN daily-loss limit. The server computes it once (core/ideas/room_today.py room, served on
// GET /api/orchestrator/risk-day as `room_today`: {limit, used, left, losses_in_a_row, warn_at, state OK|NEAR|OVER|
// NO_LIMIT|UNKNOWN, source, set_at, enforcement ADVISORY, blocking false, reason}); this file only words it. Advisory
// only (D-006): it never blocks, gates, sizes or approves anything, and it changes only the KPI's colour (amber near the
// limit, red past it). UNKNOWN is never shown as room left. A risk-day body without `room_today` (an older decisions
// service during a deploy) is "Not known" with that reason, never a figure of our own. Pure; words via lib/ui-core/money.js.
import {sentenceMoney} from './ui-core/money.js';

const num = v => (typeof v === 'number' && Number.isFinite(v) ? v : null);
const obj = v => (v && typeof v === 'object' && !Array.isArray(v) ? v : null);
/** The served state -> the KPI tone (advisory colours only). */
const TONE = Object.freeze({OK: 'ok', NEAR: 'act', OVER: 'crit', NO_LIMIT: 'info', UNKNOWN: 'act'});

/**
 * -> {state, limit, used, left, streak, value, change, tone, reason}
 *   state: the served state ('NOT_SERVED' when the body has none), value / change: the KPI's value line and its second
 *   line, tone: 'ok' | 'act' | 'crit' | 'info', reason: why there is no value (UNKNOWN, unreadable, not served).
 */
export function roomToday(riskDay) {
  const d = obj(riskDay);
  if (!d) return {state: 'UNKNOWN', limit: null, used: null, left: null, streak: null, value: null, change: '', tone: 'info', reason: 'risk-day not readable'};
  const r = obj(d.room_today);
  if (!r || !Object.hasOwn(TONE, r.state)) {
    return {state: 'NOT_SERVED', limit: null, used: null, left: null, streak: null, value: null, change: '', tone: 'info',
      reason: 'the decisions service did not send Room today (an older version may be answering during a deploy)'};
  }
  const limit = num(r.limit), used = num(r.used), left = num(r.left), streak = num(r.losses_in_a_row);
  const streakText = streak === null ? null : `${streak} loss${streak === 1 ? '' : 'es'} in a row`;
  const usedText = used === null ? null : `${sentenceMoney(Math.max(0, used))} lost today`;
  let value = null, change = '', reason = '';
  if (r.state === 'NO_LIMIT') { value = 'No limit set'; change = [usedText, streakText].filter(Boolean).join(' · '); }
  else if (r.state === 'UNKNOWN') { reason = `Not known: ${r.reason || "today's loss could not be read"}`; change = [limit !== null ? `limit ${sentenceMoney(limit)}` : null, streakText].filter(Boolean).join(' · '); }
  else {
    value = r.state === 'OVER' ? `Over by ${sentenceMoney(Math.abs(left ?? 0))}` : `${sentenceMoney(left)} left`;
    change = [limit !== null ? `of ${sentenceMoney(limit)}` : null, streakText].filter(Boolean).join(' · ');
  }
  return {state: r.state, limit, used, left: r.state === 'UNKNOWN' ? null : left, streak, value, change, tone: TONE[r.state], reason};
}
