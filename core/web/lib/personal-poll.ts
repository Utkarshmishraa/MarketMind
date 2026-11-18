// T-1655: the personal panels' poll periods, apart from lib/personal-trades.ts (formatters and Tracker calls) so the
// shell's data layer (hooks/query-core) does not ship that module with every page.
// Live 8 Oct 2026 ("UI shows my trades late"): the personal panels polled every 15-60 s on top of the Tracker's own
// Kite read. They re-read the Tracker every 15 s, in session too (lead decision 24 Oct 2026, T-1767 G10: the same load as
// before; open positions' prices still stream every 1 s), and every 5 s only while the phase is not known and a position
// is open (a local database read; the Tracker alone talks to Kite, through the server). Time-awareness G10 #1: the phase is the shell's session/mode answer (one
// source, lib/poll-cadence); off-market hooks/query-core slows every read to OFF_MARKET_POLL_MS; with the phase not
// known an open position still polls at 5 s. The readers (the Charts rail, the contract quick view: the positions
// dataset) pause while the tab is hidden. Owner 8 Nov 2026: Trades reads its own prepared view (hooks/useTradesView.ts).
import {marketPhase} from './poll-cadence';
import {shellSessionSnapshot, type ShellSession} from './shell-session';

export const PERSONAL_POLL_ACTIVE_MS = 5000;
export const PERSONAL_POLL_IDLE_MS = 15000;
type PollPosition = {status?: unknown; quantity?: unknown} | null | undefined;
export function personalPollMs(body: {items?: PollPosition[]} | null | undefined, session: ShellSession | null = shellSessionSnapshot()): number {
  const phase = marketPhase(session);
  if (phase !== 'unknown') return PERSONAL_POLL_IDLE_MS;   // in session 15 s; off-market query-core slows it further
  const open = (body?.items || []).some(p => p && String(p.status || 'OPEN').toUpperCase() === 'OPEN' && Number(p.quantity));
  return open ? PERSONAL_POLL_ACTIVE_MS : PERSONAL_POLL_IDLE_MS;
}
