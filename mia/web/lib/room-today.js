// T-2507 (design 8.1 / 8.2 Desk, owner 31 Oct 2026): "Room today", the Desk's one advisory fact about today's losses:
// what you lost today, losing trades in a row, and the room left under your own daily-loss limit. Advisory only (D-006):
// it never blocks, sizes or approves anything.
// Read: GET /api/orchestrator/risk-day (realised_net = closed trades and partial exits after charges, today IST;
// pattern.facts.losses_in_a_row). No personal daily-loss limit exists yet (T-882 / T-887), so the limit is "not set" and
// nothing is "left". T-2509 adds the advisory limit on the server as `room_today` {limit, left}; this reader already takes
// it from there and from nowhere else (an older body's `daily_budget` is NOT a limit, T-887). Pure; words via
// lib/ui-core/money.js.
import {sentenceMoney} from './ui-core/money.js';

const num = v => (typeof v === 'number' && Number.isFinite(v) ? v : null);
const obj = v => (v && typeof v === 'object' && !Array.isArray(v) ? v : null);

/** Amber when the room left is at or under this share of the limit (only once a limit exists). */
export const ROOM_NEAR_SHARE = 0.25;

/**
 * -> {lost, streak, limit, left, value, change, state, reason}
 *   lost: rupees lost today on closed trades (0 on a winning day; null when unknown), streak: losing trades in a row,
 *   limit / left: the advisory daily-loss limit and what is left of it (null until T-2509 serves room_today),
 *   value / change: the KPI's value line and its second line, state: 'info' | 'act' | 'crit'.
 */
export function roomToday(riskDay) {
  const d = obj(riskDay);
  if (!d) return {lost: null, streak: null, limit: null, left: null, value: null, change: '', state: 'info', reason: 'risk-day not readable'};
  const realised = num(d.realised_net);
  const lost = realised === null ? null : Math.max(0, -realised);
  const facts = obj(obj(d.pattern)?.facts) || {};
  const streak = num(facts.losses_in_a_row);
  const served = obj(d.room_today);
  const limit = num(served?.limit), left = limit === null ? null : num(served?.left);
  const lostText = lost === null ? null : `${sentenceMoney(lost)} lost today`;
  const streakText = streak === null ? null : `${streak} loss${streak === 1 ? '' : 'es'} in a row`;
  const value = left !== null ? `${sentenceMoney(left)} left` : lostText;
  const change = [left !== null ? lostText : null, streakText, limit === null ? 'no limit set' : null].filter(Boolean).join(' · ');
  const state = left !== null && left <= 0 ? 'crit' : left !== null && left <= limit * ROOM_NEAR_SHARE ? 'act' : 'info';
  const reason = value === null ? (d.unavailable && obj(d.unavailable)?.used) || 'today\'s closed trades could not be read' : '';
  return {lost, streak, limit, left, value, change, state, reason};
}
