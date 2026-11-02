'use client';

import {useQuery} from '@tanstack/react-query';
import {orchestratorBaseUrl} from '@/lib/backend-transport';
import {getJson} from '@/lib/get-json';
import {QUERY_KEYS} from './query-core';
import {refetchOnReturn} from '@/lib/poll-cadence';

/** One read model for every page that consumes the Orchestrator's Kite-derived index snapshot. A poll reuses an answer
 * any tab of this browser fetched within 80 % of its period (one request per period for the browser). */
export async function fetchMarketIndices(pollMs = 0) {
  const body = await getJson<any>(`${orchestratorBaseUrl()}/api/ideas/market/indices`, {maxAgeMs: Math.floor(pollMs * 0.8)});
  if (body?.status === 'UNAVAILABLE') throw new Error(body.detail || 'Index feed unavailable');
  return body;
}

// T-1399 (T-1394 section 2.1, perf budget app.indicesRequestsPerPoll = 1): ONE poll of /api/market/indices for the
// whole app. Only the shell's Market & status panel owns the interval (`poll: true`, 15 s in session, 60 s outside,
// lib/use-shell-status.js); every page reader shares that cache entry and never schedules a timer of its own (two
// observers with offset timers would each fetch). A reader's staleTime is a poll and a half of the slow cadence, so
// opening a page reads the shell's copy instead of a second request; the first mount of the app still fetches once.
export const READER_STALE_MS = 90_000;

export function useMarketIndices(pollMs = 60_000, enabled = true, {poll = false}: {poll?: boolean} = {}) {
  return useQuery({
    queryKey: QUERY_KEYS.marketIndices,
    queryFn: () => fetchMarketIndices(poll ? pollMs : 0),
    enabled,
    retry: false,
    staleTime: poll ? Math.min(pollMs || 15_000, 15_000) : READER_STALE_MS,
    refetchInterval: poll && pollMs > 0 ? pollMs : false,
    refetchIntervalInBackground: false,
    // the poll owner re-reads at once when its tab comes back off-market (its slow poll may be minutes away)
    refetchOnWindowFocus: poll ? refetchOnReturn : false,
  });
}
