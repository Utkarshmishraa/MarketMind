'use client';

import {useQuery} from '@tanstack/react-query';
import {getHoldingsAtOpen, getHoldingsReview, getKiteConnection, getKiteHoldingsResult, getMutualFunds} from '@/lib/api-client';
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
  // T-2959: the holdings at the GIFT NIFTY implied open (the estimate changes at most every 5 min, market-data's loop)
  const atOpen = useQuery({
    queryKey: QUERY_KEYS.portfolioAtOpen,
    queryFn: () => getHoldingsAtOpen(),
    staleTime: IDLE_POLL_MS,
    refetchInterval: 5 * IDLE_POLL_MS,
    ...POLL_DEFAULTS,
  });
  // T-3427: the holding review is computed once after the close: read, then every 10 minutes
  const review = useQuery({
    queryKey: QUERY_KEYS.portfolioHoldingsReview,
    queryFn: () => getHoldingsReview(),
    staleTime: 10 * IDLE_POLL_MS,
    refetchInterval: 10 * IDLE_POLL_MS,
    ...POLL_DEFAULTS,
  });
  // T-3584: Kite's mutual funds and SIPs per account (NAVs move once a day): read, then every 10 minutes
  const mutualFunds = useQuery({
    queryKey: QUERY_KEYS.portfolioMutualFunds,
    queryFn: () => getMutualFunds(),
    staleTime: 10 * IDLE_POLL_MS,
    refetchInterval: 10 * IDLE_POLL_MS,
    ...POLL_DEFAULTS,
  });
  const session = useQuery({
    queryKey: QUERY_KEYS.configContext,   // the shell's config/context read: one request for both (T-1208)
    queryFn: () => fetchConfigContext(),
    staleTime: 5 * IDLE_POLL_MS,
    ...POLL_DEFAULTS,
  });

  return {kiteConnection, kiteHoldings, atOpen, review, mutualFunds, session};
}
