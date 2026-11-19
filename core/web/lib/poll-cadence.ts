// Time-awareness audit G10 (#1, #10; owner 24 Oct "every process is time-aware"): the ONE poll cadence of the web.
// The phase is the decisions service's answer (GET /api/ideas/session/mode, core/orchestrator/session_mode.py over
// the exchange calendar), read by the shell (lib/use-shell-status.js) and published by lib/shell-session.ts. The browser
// holds no clock, weekday or holiday rule here: it only reads that answer's `mode`.
//   in session (PRE_OPEN, LIVE, CLOSING)  -> the poll's own period
//   off-market (CLOSED, HOLIDAY)          -> at least OFF_MARKET_POLL_MS (nothing the poll reads can change)
//   unknown (not read yet, unreadable, UNKNOWN calendar) -> the poll's own period (fresh, never a guessed "closed")
// A phase change re-reads every active query at once (hooks/query-core useDataHubBridge) and a tab that comes back
// re-reads off-market (refetchOnReturn), so the slow cadence never shows a stale answer after the open or a return.
import {shellSessionSnapshot, type ShellSession} from './shell-session';

type Session = ShellSession | null | undefined;

export const OFF_MARKET_POLL_MS = 15 * 60_000;
const IN_SESSION = new Set(['PRE_OPEN', 'LIVE', 'CLOSING']);
const OFF_MARKET = new Set(['CLOSED', 'HOLIDAY']);

/** 'session' | 'off' | 'unknown' from the session/mode answer (default: the shell's last published answer). */
export function marketPhase(session: Session = shellSessionSnapshot()): 'session' | 'off' | 'unknown' {
  const mode = session && typeof session === 'object' ? String(session.mode || '') : '';
  return IN_SESSION.has(mode) ? 'session' : OFF_MARKET.has(mode) ? 'off' : 'unknown';
}

/** T-1474: the phase a page orders its sections by (core/config/ui/order.json): 'preopen' | 'session' | 'closed' from the
 *  same answer; not read yet / unknown is 'session' (the in-session order, never a guessed closed market). */
export function layoutPhase(session: Session = shellSessionSnapshot()): 'preopen' | 'session' | 'closed' {
  const mode = session && typeof session === 'object' ? String(session.mode || '') : '';
  return mode === 'PRE_OPEN' ? 'preopen' : OFF_MARKET.has(mode) ? 'closed' : 'session';
}

/** The effective period of a poll of `ms` now: its own in session or unknown, at least `offMs` off-market. A switched-off
 *  poll (0 / false) stays off. */
export function sessionPeriod<M extends number | false | null | undefined>(ms: M, session: Session = shellSessionSnapshot(), offMs: number = OFF_MARKET_POLL_MS): M | number {
  if (!ms) return ms;
  return marketPhase(session) === 'off' ? Math.max(ms, offMs) : ms;
}

/** refetchOnWindowFocus for a market poll: off-market a tab that comes back re-reads at once (its next slow poll may be
 *  minutes away); in session the next poll is near, as before. */
export const refetchOnReturn = (): boolean => marketPhase() === 'off';

// T-1715: the premarket plan answers a plan up to 30 min old with `rebuilding: true` while one rebuild runs (T-1677). Its
// readers ask again ONCE this soon, with a fresh read, instead of showing the old plan until their next poll (Dashboard
// 5 min, Desk 1 min). A rebuilding answer for a plan already retried once (same as_of) waits for the normal period: no loop.
export const REBUILD_RETRY_MS = 5_000;

/** One retry tracker per reader: period(data, ms) is the next poll period (REBUILD_RETRY_MS once per stale plan), and
 *  freshRead() is true for the read that retry starts (its answer must not be another tab's shared copy). */
type RebuildBody = {rebuilding?: unknown; as_of?: unknown} | null | undefined;
export function rebuildRetry(retryMs: number = REBUILD_RETRY_MS) {
  let body: RebuildBody = null, asOf: string | undefined, due = false;
  return {
    period(input: unknown, ms: number): number {
      const data = input as RebuildBody;
      if (!data || data.rebuilding !== true) { body = null; asOf = undefined; due = false; return ms; }
      if (data === body) return due ? retryMs : ms;               // the same answer asked again
      if (body !== null && String(data.as_of) === asOf) return ms; // this stale plan was retried once already
      body = data; asOf = String(data.as_of); due = true;
      return retryMs;
    },
    freshRead(): boolean { const d = due; due = false; return d; },
  };
}
