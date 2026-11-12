// T-3414 (owner 12 Nov 2026): the Logs page's one read, GET /api/ideas/operations/logs (core/ideas/operations_logs.py:
// every service's warnings, errors and named events from the one observability store, the watchdog's incidents, deploys
// and restarts). Owner only at the front door. Polled every 15 s while the tab is visible.
import {useQuery} from '@tanstack/react-query';
import {orchestratorBaseUrl} from '@/lib/backend-transport';
import {getJson} from '@/lib/get-json';
import {POLL_DEFAULTS} from './query-core';
export interface LogFilters { service?: string; level?: string; since?: string; until?: string; q?: string; limit?: number }

/** The read's query string: only the filters that are set (custom window: since + until, IST times). */
export function logsQueryString(f: LogFilters): string {
  const params = new URLSearchParams();
  for (const key of ['service', 'level', 'since', 'until', 'q'] as const) {
    const value = String(f[key] ?? '').trim();
    if (value) params.set(key, value);
  }
  params.set('limit', String(f.limit ?? 200));
  return params.toString();
}

export const LOGS_PATH = '/api/ideas/operations/logs';
export const LOGS_POLL_MS = 15_000;

export function useLogs(filters: LogFilters) {
  const query = logsQueryString(filters);
  return useQuery({
    queryKey: ['orchestrator', LOGS_PATH, query],
    queryFn: () => getJson<any>(`${orchestratorBaseUrl()}${LOGS_PATH}?${query}`, {maxAgeMs: LOGS_POLL_MS * 0.8}),
    refetchInterval: LOGS_POLL_MS,
    staleTime: 10_000,
    placeholderData: (previous: any) => previous,   // the old rows stay while a new filter loads
    retry: false,
    ...POLL_DEFAULTS,
  });
}
