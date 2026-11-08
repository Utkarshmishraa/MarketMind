'use client';
// T-796: Kite's own Positions view (read-only), as News reads it to find the news on what you hold. Moved out of the
// retired Trades hooks (owner 8 Nov 2026, Trades rebuild: the check against Kite is now the trades service's).
import {serverBaseUrl} from '@/lib/backend-transport';
import {getJson} from '@/lib/get-json';
import {sessionPeriod} from '@/lib/poll-cadence';
import {QUERY_KEYS} from './query-core';

const loadKitePositions = () => getJson(`${serverBaseUrl()}/kite/positions`, {maxAgeMs: 12_000});
export function kitePositionsQuery() {
  return {queryKey: QUERY_KEYS.kitePositions, queryFn: loadKitePositions, refetchIntervalInBackground: false,
    refetchOnWindowFocus: true, retry: false, staleTime: 0, refetchInterval: () => sessionPeriod(15_000)};
}
