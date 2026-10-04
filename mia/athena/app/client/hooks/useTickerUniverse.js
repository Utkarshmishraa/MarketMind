'use client';

import { useCallback } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { getTickerUniverse } from '@/lib/api-client';

function normalizeParams(params = {}) {
  return {
    query: String(params.query || ''),
    signal: String(params.signal || ''),
    exchange: String(params.exchange || ''),
    relevantOnly: Boolean(params.relevantOnly),
    offset: Math.max(0, Number(params.offset) || 0),
    limit: Math.max(1, Number(params.limit) || 200),
    tradabilityClass: String(params.tradabilityClass || ''),
  };
}

export function tickerUniverseQueryKey(params = {}) {
  const p = normalizeParams(params);
  return ['tickerUniverse', p.query, p.signal, p.exchange, p.relevantOnly ? 1 : 0, p.offset, p.limit, p.tradabilityClass];
}

export function useTickerUniverse(params = {}, options = {}) {
  const p = normalizeParams(params);
  return useQuery({
    queryKey: tickerUniverseQueryKey(p),
    queryFn: () => getTickerUniverse(p),
    staleTime: options.staleTime ?? 8_000,
    refetchOnWindowFocus: options.refetchOnWindowFocus ?? false,
    enabled: options.enabled ?? true,
  });
}

export function useTickerUniverseClient() {
  const queryClient = useQueryClient();

  const fetchUniversePage = useCallback(async (params = {}, staleTime = 8_000) => {
    const p = normalizeParams(params);
    return queryClient.fetchQuery({
      queryKey: tickerUniverseQueryKey(p),
      queryFn: () => getTickerUniverse(p),
      staleTime,
    });
  }, [queryClient]);

  const patchUniverseRows = useCallback((patchBySymbol = {}) => {
    const entries = Object.entries(patchBySymbol || {});
    if (!entries.length) return;

    queryClient.setQueriesData({ queryKey: ['tickerUniverse'] }, (prev) => {
      const items = Array.isArray(prev?.items) ? prev.items : [];
      if (!items.length) return prev;

      let mutated = false;
      const nextItems = items.map((row) => {
        const key = String(row?.symbol || '').toUpperCase();
        const patch = patchBySymbol[key];
        if (!patch) return row;
        mutated = true;
        return { ...row, ...patch };
      });

      if (!mutated) return prev;
      return { ...prev, items: nextItems };
    });
  }, [queryClient]);

  return { fetchUniversePage, patchUniverseRows };
}
