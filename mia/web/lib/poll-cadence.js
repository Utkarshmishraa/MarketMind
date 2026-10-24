// Time-awareness audit G10 (#1, #10; owner 24 Oct "every process is time-aware"): the ONE poll cadence of the web.
// The phase is the decisions service's answer (GET /api/orchestrator/session/mode, mia/orchestrator/session_mode.py over
// the exchange calendar), read by the shell (lib/use-shell-status.js) and published by lib/shell-session.js. The browser
// holds no clock, weekday or holiday rule here: it only reads that answer's `mode`.
//   in session (PRE_OPEN, LIVE, CLOSING)  -> the poll's own period
//   off-market (CLOSED, HOLIDAY)          -> at least OFF_MARKET_POLL_MS (nothing the poll reads can change)
//   unknown (not read yet, unreadable, UNKNOWN calendar) -> the poll's own period (fresh, never a guessed "closed")
// A phase change re-reads every active query at once (hooks/query-core useDataHubBridge) and a tab that comes back
// re-reads off-market (refetchOnReturn), so the slow cadence never shows a stale answer after the open or a return.
import {shellSessionSnapshot} from './shell-session';

export const OFF_MARKET_POLL_MS = 15 * 60_000;
const IN_SESSION = new Set(['PRE_OPEN', 'LIVE', 'CLOSING']);
const OFF_MARKET = new Set(['CLOSED', 'HOLIDAY']);

/** 'session' | 'off' | 'unknown' from the session/mode answer (default: the shell's last published answer). */
export function marketPhase(session = shellSessionSnapshot()) {
  const mode = session && typeof session === 'object' ? String(session.mode || '') : '';
  return IN_SESSION.has(mode) ? 'session' : OFF_MARKET.has(mode) ? 'off' : 'unknown';
}

/** The effective period of a poll of `ms` now: its own in session or unknown, at least `offMs` off-market. A switched-off
 *  poll (0 / false) stays off. */
export function sessionPeriod(ms, session = shellSessionSnapshot(), offMs = OFF_MARKET_POLL_MS) {
  if (!ms) return ms;
  return marketPhase(session) === 'off' ? Math.max(ms, offMs) : ms;
}

/** refetchOnWindowFocus for a market poll: off-market a tab that comes back re-reads at once (its next slow poll may be
 *  minutes away); in session the next poll is near, as before. */
export const refetchOnReturn = () => marketPhase() === 'off';
