'use client';

import {useEffect, useMemo} from 'react';
import {useQuery, useQueryClient} from '@tanstack/react-query';
import {getLivePrices, subscribeLivePricesStream} from '@/lib/api-client';
import {POLL_DEFAULTS, QUERY_KEYS} from './query-core';

export function useHoldings(symbols: readonly string[], enabled = true, poll = true) {
  const client = useQueryClient();
  const normalized = useMemo(
    () => [...new Set(symbols.map((symbol) => symbol.trim().toUpperCase()).filter(Boolean))].sort(),
    [symbols],
  );
  const queryKey = useMemo(() => QUERY_KEYS.portfolioLivePrices(normalized), [normalized]);
  const query = useQuery({
    queryKey,
    queryFn: () => getLivePrices(normalized),
    enabled: enabled && normalized.length > 0,
    staleTime: 15_000,
    refetchInterval: poll ? 60_000 : false,
    ...POLL_DEFAULTS,
  });

  useEffect(() => {
    if (!enabled || !poll || normalized.length === 0) return undefined;
    let stream: {close: () => void} | null = null;
    const connect = () => {
      if (document.visibilityState !== 'visible') return;
      stream = subscribeLivePricesStream((payload) => client.setQueryData(queryKey, payload), normalized);
    };
    const onVisibilityChange = () => {
      stream?.close();
      stream = null;
      connect();
    };
    connect();
    document.addEventListener('visibilitychange', onVisibilityChange);
    return () => {
      document.removeEventListener('visibilitychange', onVisibilityChange);
      stream?.close();
    };
  }, [client, enabled, normalized, poll, queryKey]);

  return query;
}
