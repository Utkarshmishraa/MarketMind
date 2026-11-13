'use client';
// T-3273: the Backtest page's one prepared read per tab (GET /api/ideas/backtest/view/<tab>, core/ideas/backtest_view.py),
// one React Query key per tab. The server keeps every part in memory and rebuilds it when its data changes, so a read is
// fast; a part being rebuilt is answered from its last build and polled again shortly.
import {useQuery} from '@tanstack/react-query';
import {getBacktestView} from '@/lib/api-client';

export const VIEW_KEY = tab => ['orchestrator', 'backtest-view', tab];
const REBUILD_POLL_MS = 15_000;
const RETRY_POLL_MS = 60_000;   // T-3545: a part STALE or UNAVAILABLE is polled slowly until the server's retry recovers it

/** How soon to read the tab again: soon while a part is being built or tried again, slowly while a part is STALE or
 *  UNAVAILABLE (the server retries it on its own backoff), never while every part is current. */
export function pollMs(data) {
  const parts = Object.values(data?.parts || {});
  if ((data?.rebuilding || []).length || parts.some(p => p?.state === 'BUILDING' || p?.state === 'RETRYING')) return REBUILD_POLL_MS;
  return parts.some(p => p?.state === 'STALE' || p?.state === 'UNAVAILABLE') ? RETRY_POLL_MS : false;
}

export function useBacktestView(tab) {
  return useQuery({queryKey: VIEW_KEY(tab), queryFn: ({signal}) => getBacktestView(tab, {signal}), staleTime: 60_000,
    retry: false, refetchOnWindowFocus: false, refetchInterval: q => pollMs(q.state.data)});
}
