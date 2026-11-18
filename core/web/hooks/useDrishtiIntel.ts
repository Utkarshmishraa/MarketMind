'use client';
// T-4119: News › Drishti (GET /api/broker/news/drishti/intelligence, the broker relays ai's view). Read on open and when
// the tab gets focus again, never polled: the view changes when a Drishti read or a close lands, and each view costs
// market-data's recorded reads (0 credits, no Kite call).
import {useQuery} from '@tanstack/react-query';
import {getDrishtiIntelligence} from '@/lib/api-client';
import {QUERY_KEYS} from './query-core';

export const DRISHTI_WINDOWS = [7, 30, 90] as const;

export const drishtiQueryOptions = (days: number) => ({
  queryKey: QUERY_KEYS.drishtiIntel(days), queryFn: () => getDrishtiIntelligence(days),
  staleTime: 60_000, refetchInterval: false as const, refetchOnWindowFocus: true, retry: false,
});

export function useDrishtiIntel(days: number) {
  return useQuery(drishtiQueryOptions(days));
}
