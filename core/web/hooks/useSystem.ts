'use client';
// The reads the System tabs keep outside their prepared view (hooks/useSystemView.ts): the Kite status of the login card
// (the shell's shared dataset), the broker accounts (the account forms write to them), the settings list of the
// Development board and the service health of the Research scans drawer. One key per endpoint; read-only.
import {useQuery} from '@tanstack/react-query';
import {getBrokerAccounts} from '@/lib/api-client';
import {orchestratorBaseUrl} from '@/lib/backend-transport';
import {getJson} from '@/lib/get-json';
import {loadSettingsOverview} from '@/lib/settings-overview';
import {datasetQuery, QUERY_KEYS} from './query-core';

type Json = any;

export const SYSTEM_KEYS = {
  serviceHealth: ['orchestrator', '/health'],
  settingsOverview: QUERY_KEYS.settingsOverview,
  brokerAccounts: ['next', '/api/broker/accounts'],
} as const;

const ONCE = {retry: false, refetchOnWindowFocus: false, staleTime: 15_000} as const;
const POLL = (ms: number) => ({retry: false, refetchOnWindowFocus: false, refetchInterval: ms, refetchIntervalInBackground: false, staleTime: Math.min(ms, 15_000)});

type ReadOptions = {enabled?: boolean; pollMs?: number};
const opts = ({enabled = true, pollMs}: ReadOptions = {}) => ({...(pollMs ? POLL(pollMs) : ONCE), enabled});

/** Aggregate service states and the per-service reasons from GET /health. */
export function useOrchestratorHealth(o: ReadOptions = {pollMs: 60_000}) {
  const query = useQuery<Json>({queryKey: SYSTEM_KEYS.serviceHealth, queryFn: () => getJson(`${orchestratorBaseUrl()}/health`, 8000), ...opts(o)});
  return {data: query.data ?? null, error: query.error ? (query.error as Error)?.message || 'Health read failed' : '',
    at: query.dataUpdatedAt || null, reload: query.refetch};
}
/** Every setting with its meaning and effective value (read-only; secrets arrive as set / not set). */
export const useSettingsOverview = (o?: ReadOptions) => useQuery<Json>({queryKey: SYSTEM_KEYS.settingsOverview, queryFn: () => loadSettingsOverview(), ...opts(o)});

/** Kite session status from the MarketMind server (the shell's kiteStatus dataset). Never read on the dev PC (enabled: false there). */
export const useKiteStatus = (o: ReadOptions = {}) => useQuery<Json>({...datasetQuery('kiteStatus', {enabled: o.enabled ?? true}), retryOnMount: false} as any);
export const useBrokerAccounts = (o?: ReadOptions) => useQuery<Json>({queryKey: SYSTEM_KEYS.brokerAccounts, queryFn: getBrokerAccounts, ...opts(o)});
