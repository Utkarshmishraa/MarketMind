'use client';

import {useQuery} from '@tanstack/react-query';
import {getKiteConnection, getKiteHoldingsResult} from '@/lib/api-client';
import {fetchConfigContext} from '@/lib/config-context';
import {POLL_DEFAULTS, QUERY_KEYS} from './query-core';

const IDLE_POLL_MS = 60_000;

// Trades › Holdings reads: the Kite connection, the Kite holdings (read-only) and the session schedule. T-2590: the
// manual-holdings list and its insights are deleted.
export function usePortfolio() {
  const kiteConnection = useQuery({
    queryKey: QUERY_KEYS.portfolioKiteConnection,
    queryFn: getKiteConnection,
    staleTime: IDLE_POLL_MS,
    refetchInterval: IDLE_POLL_MS,
    ...POLL_DEFAULTS,
  });
  const kiteHoldings = useQuery({
    queryKey: QUERY_KEYS.portfolioKiteHoldings,
    queryFn: () => getKiteHoldingsResult(),
    staleTime: IDLE_POLL_MS,
    refetchInterval: IDLE_POLL_MS,
    ...POLL_DEFAULTS,
  });
  const session = useQuery({
    queryKey: QUERY_KEYS.configContext,   // the shell's config/context read: one request for both (T-1208)
    queryFn: () => fetchConfigContext(),
    staleTime: 5 * IDLE_POLL_MS,
    ...POLL_DEFAULTS,
  });

  return {kiteConnection, kiteHoldings, session};
}
