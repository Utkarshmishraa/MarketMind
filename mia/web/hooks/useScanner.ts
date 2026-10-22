'use client';
import {useQuery} from '@tanstack/react-query';
import {orchestratorBaseUrl} from '@/lib/backend-transport';
import {getJson} from './query-core';

const base = `${orchestratorBaseUrl()}/api/orchestrator`;
export const SCANNER_KEYS = {
  scan: ['orchestrator', '/api/orchestrator/scanner'] as const,
  indicators: (symbol: string) => ['orchestrator', `/api/orchestrator/indicators/${symbol}`] as const,
};

/** Existing scanner read, shared by every Insight consumer through one React Query key. */
export function useScanner() {
  return useQuery({
    queryKey: SCANNER_KEYS.scan,
    queryFn: () => getJson(`${base}/scanner`),
    staleTime: 10_000,
    refetchInterval: 15_000,
    refetchIntervalInBackground: false,
    refetchOnWindowFocus: false,
  });
}

/** Per-symbol indicator detail is read only after the user selects a scanner row. */
export function useScannerIndicators(symbol: string | null) {
  const encoded = encodeURIComponent(symbol || '');
  return useQuery({
    queryKey: SCANNER_KEYS.indicators(symbol || ''),
    queryFn: () => getJson(`${base}/indicators/${encoded}`),
    enabled: Boolean(symbol),
    staleTime: 10_000,
    refetchInterval: 15_000,
    refetchIntervalInBackground: false,
    refetchOnWindowFocus: false,
  });
}
