'use client';

import {useQuery} from '@tanstack/react-query';
import {orchestratorBaseUrl} from '@/lib/backend-transport';
import {getJson, QUERY_KEYS} from './query-core';

/** One read model for every page that consumes the Orchestrator's Kite-derived index snapshot. */
export async function fetchMarketIndices() {
  const body = await getJson<any>(`${orchestratorBaseUrl()}/api/market/indices`);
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
    queryFn: fetchMarketIndices,
    enabled,
    retry: false,
    staleTime: poll ? Math.min(pollMs || 15_000, 15_000) : READER_STALE_MS,
    refetchInterval: poll && pollMs > 0 ? pollMs : false,
    refetchIntervalInBackground: false,
    refetchOnWindowFocus: false,
  });
}
