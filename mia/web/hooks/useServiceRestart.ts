'use client';
// T-1519 (owner 23 Oct: "if any service is failing user should get details on how to restart it or just a button for
// it"): System › Health's Restart button. GET /api/system/restart on decisions = what the host watchdog allows (its
// restarts.json: each service's cost and exact command, the rules, the latest results) and the request still waiting.
// POST asks for ONE restart: the web write proxy (T-1190) adds the service token server-side; decisions validates and
// writes one request file; only the host watchdog runs `docker restart`. The browser never runs anything itself.
import {useMutation, useQuery, useQueryClient} from '@tanstack/react-query';
import {backendFetch} from '@/lib/api-client';
import {orchestratorBaseUrl} from '@/lib/backend-transport';
import {POLL_DEFAULTS, QUERY_KEYS} from './query-core';

export interface RestartService {
  name: string;
  capture: boolean;
  tier: number;
  cost: string;
  command: string;
  session_guarded: boolean;
  watchdog_saw: string;
}

export interface RestartResult {
  id: string;
  service: string;
  outcome: 'done' | 'refused' | 'failed';
  reason: string;
  reason_given?: string;
  requested_at?: string;
  decided_at?: string;
  confirm_in_session?: boolean;
}

export interface RestartState {
  schema: 'mm.owner_restarts.v1';
  available: boolean;
  unavailable_reason: string | null;
  checked_at: string | null;
  interval_seconds: number | null;
  services: RestartService[];
  rules: {budget_per_hour?: number; freeze_ist?: string; in_session_now?: boolean; trading_day?: boolean | null; request_max_age_seconds?: number};
  results: RestartResult[];
  pending: {id: string; service: string; requested_at: string; confirm_in_session: boolean} | null;
  observed_at: string;
}

export const RESTART_POLL_MS = 15_000;
export const RESTART_PENDING_POLL_MS = 5_000;   // while a request waits, re-read until the watchdog has decided it

const url = () => `${orchestratorBaseUrl()}/api/system/restart`;

async function readBody(response: Response): Promise<unknown> {
  try { return await response.json(); } catch { return null; }
}

/** A fresh read every time (a caller signal bypasses the shared 15 s read cache, as in useAiModel). */
export async function fetchRestartState(): Promise<RestartState> {
  const response = await backendFetch(url(), {cache: 'no-store', signal: new AbortController().signal});
  const body = await readBody(response);
  if (!response.ok || !body || typeof body !== 'object' || (body as RestartState).schema !== 'mm.owner_restarts.v1') {
    throw new Error(`restart status answered HTTP ${response.status}`);
  }
  return body as RestartState;
}

export async function requestRestart(input: {service: string; reason: string; confirm_in_session: boolean}) {
  const response = await backendFetch(url(), {method: 'POST', cache: 'no-store', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify(input)});
  const body = await readBody(response);
  if (!response.ok) {
    const detail = body && typeof body === 'object' ? (body as {detail?: unknown}).detail : null;
    throw new Error(typeof detail === 'string' ? detail : `the restart request answered HTTP ${response.status}`);
  }
  return body as {status: string; message: string; request: {id: string; service: string}};
}

export function useRestartState() {
  return useQuery({
    queryKey: QUERY_KEYS.serviceRestart,
    queryFn: fetchRestartState,
    staleTime: 5_000,
    ...POLL_DEFAULTS,
    retry: false,
    refetchInterval: (query) => (query.state.data?.pending ? RESTART_PENDING_POLL_MS : RESTART_POLL_MS),
  });
}

export function useRequestRestart() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: requestRestart,
    onSettled: () => client.invalidateQueries({queryKey: QUERY_KEYS.serviceRestart}),
  });
}
