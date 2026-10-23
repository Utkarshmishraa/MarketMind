'use client';
// T-1214: platform health from the Orchestrator's cached read model GET /api/system/status (docs/SYSTEM_STATUS.md).
// A body without schema mm.system_status.v1 is an error, so the page says "status unavailable", never green.
import {useQuery} from '@tanstack/react-query';
import {orchestratorBaseUrl} from '@/lib/backend-transport';
import {getJson} from '@/lib/get-json';
import {POLL_DEFAULTS, QUERY_KEYS} from './query-core';

export type SourceStatus = 'OK' | 'WARN' | 'FAULT' | 'UNAVAILABLE';

export interface SystemStatusSource {
  status: SourceStatus;
  observed_at: string | null;
  age_seconds: number | null;
  reason: string | null;
  alarms?: SystemAlarm[];
  [extra: string]: unknown;
}

export interface SystemAlarm {
  source: string;
  code: 'WORKER_NOT_READY' | 'SERVICE_DOWN' | 'KITE_EXPIRED' | 'INCIDENT_NEEDS_HUMAN' | 'WATCHDOG_STALE' | string;
  message: string;
}

export interface SystemStatus {
  schema: 'mm.system_status.v1';
  overall: 'OK' | 'DEGRADED' | 'FAULT';
  alarms: SystemAlarm[];
  unavailable_sources: string[];
  market_session: string | null;
  market_open: boolean | null;
  computed_at: string;
  served_at: string;
  cache_ttl_seconds: number;
  cache_age_seconds: number;
  refreshing: boolean;
  sources: Record<string, SystemStatusSource>;
  read_only: true;
}

export const SYSTEM_STATUS_SCHEMA = 'mm.system_status.v1';
export const SYSTEM_STATUS_POLL_MS = 15_000;

export async function fetchSystemStatus(): Promise<SystemStatus> {
  const body = await getJson<SystemStatus>(`${orchestratorBaseUrl()}/api/system/status`, {maxAgeMs: SYSTEM_STATUS_POLL_MS * 0.8});
  if (!body || body.schema !== SYSTEM_STATUS_SCHEMA) throw new Error('System status answered an unknown schema');
  return body;
}

export function systemStatusQuery<T = SystemStatus>(select?: (status: SystemStatus) => T) {
  return {
    queryKey: QUERY_KEYS.systemStatus,
    queryFn: fetchSystemStatus,
    refetchInterval: SYSTEM_STATUS_POLL_MS,
    staleTime: SYSTEM_STATUS_POLL_MS / 3,
    ...POLL_DEFAULTS,
    select,
  };
}

/** Pass a stable (module-level or useCallback) `select` for a slice, e.g. `s => s.sources.kite`. */
export function useSystemStatus<T = SystemStatus>(select?: (status: SystemStatus) => T) {
  return useQuery(systemStatusQuery(select));
}
