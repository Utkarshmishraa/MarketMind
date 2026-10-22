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

export function useMarketIndices(pollMs = 60_000, enabled = true) {
  return useQuery({
    queryKey: QUERY_KEYS.marketIndices,
    queryFn: fetchMarketIndices,
    enabled,
    retry: false,
    staleTime: Math.min(pollMs || 15_000, 15_000),
    refetchInterval: pollMs > 0 ? pollMs : false,
    refetchIntervalInBackground: false,
    refetchOnWindowFocus: false,
  });
}
