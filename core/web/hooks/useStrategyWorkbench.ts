'use client';
// T-3527 (owner 14 Nov 2026, multi-leg strategies Phase 2): the Trades > Strategies read and the owner's two grouping
// writes. Read: GET /api/trades/personal/strategy-workbench (owner-only at the front door), on React Query, re-read in
// session at the quiet Trades period and off-market at the slow period (lib/poll-cadence). Writes go through the web
// write proxy (middleware.js -> /api/service-write, service token server-side): confirm a grouping
// (POST /api/trades/personal/strategies) and dissolve one (POST .../strategies/{id}/dissolve). Neither reaches Kite.
import {useMutation, useQuery, useQueryClient} from '@tanstack/react-query';
import {backendFetch} from '@/lib/api-client';
import {trackerBaseUrl} from '@/lib/backend-transport';
import {getJson} from '@/lib/get-json';
import {sessionPeriod} from '@/lib/poll-cadence';
import {POLL_DEFAULTS} from './query-core';
import {QUIET_PERIOD_MS} from './useTradesView';
import {useAccountChoice, withAccount} from '@/lib/account-choice';

export const STRATEGY_WORKBENCH_PATH = '/api/trades/personal/strategy-workbench';
export const STRATEGIES_PATH = '/api/trades/personal/strategies';
export const STRATEGY_WORKBENCH_KEY = ['trades', STRATEGY_WORKBENCH_PATH] as const;

/** A refused write in plain words (the service's `detail`, else the HTTP status). */
export async function postStrategy(url: string, body: unknown): Promise<any> {
  const response = await backendFetch(url, {method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify(body ?? {}), cache: 'no-store'});
  let data: any = null;
  try { data = await response.json(); } catch { data = null; }
  if (!response.ok) throw new Error(typeof data?.detail === 'string' ? data.detail : `Refused (HTTP ${response.status})`);
  return data;
}

/** The body that confirms a suggested grouping: its personal legs with their suggested roles. */
export function confirmBody(suggestion: {leg_keys?: string[]; roles?: Record<string, string>; suggestion_id?: string; family?: string}) {
  const legs = (suggestion.leg_keys || []).filter(k => k.startsWith('PERSONAL_LEG:'))
    .map(k => ({position_id: k.slice('PERSONAL_LEG:'.length), ...(suggestion.roles?.[k] ? {role: suggestion.roles[k]} : {})}));
  return {legs, suggestion_id: suggestion.suggestion_id ?? null, ...(suggestion.family ? {family: suggestion.family} : {})};
}

/** T-3811 (live 17 Nov: Strategies listed 6 legs while Open of account B listed 2): the read follows the viewer's
 *  A / B / Both choice (?account=), the same as the Open list and Portfolio risk. */
export function useStrategyWorkbench(enabled = true) {
  const client = useQueryClient();
  const [account] = useAccountChoice();
  const query = useQuery({
    queryKey: [...STRATEGY_WORKBENCH_KEY, account], enabled,
    queryFn: () => getJson<any>(`${trackerBaseUrl()}${withAccount(STRATEGY_WORKBENCH_PATH, account)}`, {timeoutMs: 15_000}),
    refetchInterval: () => sessionPeriod(QUIET_PERIOD_MS), staleTime: 5_000, retry: false, ...POLL_DEFAULTS,
  });
  const done = () => client.invalidateQueries({queryKey: STRATEGY_WORKBENCH_KEY});
  const confirm = useMutation({mutationFn: (suggestion: any) => postStrategy(`${trackerBaseUrl()}${STRATEGIES_PATH}`,
    confirmBody(suggestion)), onSuccess: done});
  const dissolve = useMutation({mutationFn: (strategyId: string) => postStrategy(
    `${trackerBaseUrl()}${STRATEGIES_PATH}/${encodeURIComponent(strategyId)}/dissolve`, {}), onSuccess: done});
  return {
    data: query.data ?? null,
    loading: query.isLoading,
    error: query.error ? (query.error as Error).message || 'could not be read' : '',
    confirm: (suggestion: any) => confirm.mutateAsync(suggestion),
    dissolve: (strategyId: string) => dissolve.mutateAsync(strategyId),
  };
}
