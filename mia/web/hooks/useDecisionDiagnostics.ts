'use client';
import {useQuery} from '@tanstack/react-query';
import {orchestratorBaseUrl} from '@/lib/backend-transport';
import {getJson} from './query-core';

const base = `${orchestratorBaseUrl()}/api/orchestrator`;
export const DIAGNOSTICS_KEYS = {
  engine: ['orchestrator', '/api/orchestrator/signal-engine'] as const,
  observed: ['orchestrator', '/api/orchestrator/observed-signals'] as const,
};

/** These keys match useSystem's signal-engine reader, so System and Session share the same response. */
export function useDecisionDiagnostics() {
  const engine = useQuery({queryKey: DIAGNOSTICS_KEYS.engine, queryFn: () => getJson(`${base}/signal-engine`),
    staleTime: 15_000, refetchInterval: 30_000, refetchIntervalInBackground: false, refetchOnWindowFocus: false});
  const observed = useQuery({queryKey: DIAGNOSTICS_KEYS.observed, queryFn: () => getJson(`${base}/observed-signals`),
    staleTime: 15_000, refetchInterval: 30_000, refetchIntervalInBackground: false, refetchOnWindowFocus: false});
  return {engine, observed};
}
