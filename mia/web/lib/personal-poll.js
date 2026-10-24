// T-1655: the personal panels' poll periods, apart from lib/personal-trades.js (formatters and Tracker calls) so the
// shell's data layer (hooks/query-core) does not ship that module with every page.
// Live 8 Oct 2026 ("UI shows my trades late"): the personal panels polled every 15-60 s on top of the Tracker's own
// Kite read. In session they re-read the Tracker every 5 s (a local database read; the Tracker alone talks to Kite,
// through the server); otherwise every 15 s. Time-awareness G10 #1: the phase is the shell's session/mode answer (one
// source, lib/poll-cadence); off-market hooks/query-core slows every read to OFF_MARKET_POLL_MS; with the phase not
// known an open position still polls at 5 s. The page's hooks (hooks/usePersonalTrades.ts) pause while the tab is
// hidden; closed trades re-read every 30 s only in session.
import {marketPhase} from './poll-cadence';
import {shellSessionSnapshot} from './shell-session';

export const PERSONAL_POLL_ACTIVE_MS = 5000;
export const PERSONAL_POLL_IDLE_MS = 15000;
export const PERSONAL_TRADES_SESSION_POLL_MS = 30_000;
export function personalPollMs(body, session = shellSessionSnapshot()) {
  const phase = marketPhase(session);
  if (phase !== 'unknown') return phase === 'session' ? PERSONAL_POLL_ACTIVE_MS : PERSONAL_POLL_IDLE_MS;
  const open = (body?.items || []).some(p => p && String(p.status || 'OPEN').toUpperCase() === 'OPEN' && Number(p.quantity));
  return open ? PERSONAL_POLL_ACTIVE_MS : PERSONAL_POLL_IDLE_MS;
}
