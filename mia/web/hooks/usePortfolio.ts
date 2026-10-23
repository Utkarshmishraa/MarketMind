'use client';

import {useMutation, useQuery, useQueryClient} from '@tanstack/react-query';
import {backendFetch, getKiteConnection, getKiteHoldingsResult, getPortfolioInsights, getManualHoldings, replaceManualHoldings} from '@/lib/api-client';
import {fetchShellContext} from '@/lib/use-shell-status';
import {POLL_DEFAULTS, QUERY_KEYS} from './query-core';

const IDLE_POLL_MS = 60_000;

export function usePortfolio() {
  const client = useQueryClient();
  const holdings = useQuery({
    queryKey: QUERY_KEYS.portfolioHoldings,
    queryFn: getManualHoldings,
    staleTime: 15_000,
    ...POLL_DEFAULTS,
  });
  const saveHoldings = useMutation({
    mutationFn: replaceManualHoldings,
    onSuccess: (saved) => client.setQueryData(QUERY_KEYS.portfolioHoldings, saved),
  });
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
    queryKey: QUERY_KEYS.shellContext,   // Shell and alerts share this page-level read.
    queryFn: fetchShellContext,
    staleTime: 5 * IDLE_POLL_MS,
    ...POLL_DEFAULTS,
  });
  const insights = useMutation({mutationFn: getPortfolioInsights});

  return {holdings, saveHoldings: saveHoldings.mutateAsync, kiteConnection, kiteHoldings, session, insights};
}
