'use client';
// T-1245 (owner 22 Oct: "user can also play along with their own strategies"): the user's own strategies on the
// Backtest page. RESEARCH / USER only: the decisions service validates every field against its catalogue, stores each
// save as a new version and computes every number of a night run; the page only shows what it is given.
import {useMutation, useQuery, useQueryClient} from '@tanstack/react-query';
import {backendFetch} from '@/lib/api-client';
import {orchestratorBaseUrl} from '@/lib/backend-transport';
import {getJson} from '@/lib/get-json';
import {POLL_DEFAULTS} from './query-core';

export const USER_STRATEGIES_PATH = '/api/orchestrator/strategy-lab/user-strategies';
export const USER_STRATEGY_KEYS = {
  list: ['user-strategies'] as const,
  catalogue: ['user-strategies', 'catalogue'] as const,
  results: ['user-strategies', 'results'] as const,
};

export interface Operand { indicator: string; length?: number; period?: number; multiplier?: number }
export interface StrategyCondition {
  kind: 'compare_value' | 'compare_indicator';
  left: Operand; op: string; value?: number; right?: Operand;
}
export interface UserStrategySpec {
  name: string; instrument: string; direction: 'CE' | 'PE'; timeframe: string;
  entry_from: string; entry_until: string; exit_by: string;
  conditions: StrategyCondition[]; stop_atr: number; target_r: number;
}
export interface StrategyVersion { version: number; name: string; spec: UserStrategySpec; fingerprint: string; created_at: string }
export interface UserStrategy { strategy_id: string; active: boolean; updated_at: string; latest: StrategyVersion; versions: StrategyVersion[]; label: string }
export interface StrategyList { label: string; strategies: UserStrategy[]; active: number; max_active: number }
export interface CatalogueIndicator { id: string; label: string; scale: 'price' | 'oscillator' | 'points'; params: Record<string, number[]>; value_range?: [number, number]; unavailable?: string }
export interface Catalogue {
  label: string; indicators: CatalogueIndicator[]; comparators: string[]; condition_kinds: string[];
  instruments: string[]; directions: string[]; timeframes: string[];
  session: {earliest_entry: string; latest_entry: string; latest_exit: string};
  stop_atr: [number, number]; target_r: [number, number]; max_active: number; max_conditions: number;
}
export interface RunResult {
  trades?: number; sessions?: number; target_rate?: number | null; mean_r?: number | null;
  mean_r_ci95?: [number | null, number | null]; outcomes?: Record<string, number>; reason?: string; basis?: string;
  split?: {development?: [string, string] | null; development_sessions?: number; holdout_sessions_excluded?: number} | null;
}
export interface StrategyRun { run_id: string; strategy_id: string; version: number; night: string; status: string; split: string; finished_at: string; result: RunResult; label: string }
export interface RunList { label: string; runs: StrategyRun[]; note: string }

const base = () => `${orchestratorBaseUrl()}${USER_STRATEGIES_PATH}`;

/** A refused write carries every problem in plain words (422) or one reason (404 / 409). */
export class StrategyRefused extends Error {
  problems: string[];
  constructor(problems: string[]) { super(problems.join('; ')); this.problems = problems; }
}

export async function postUserStrategy<T>(url: string, body?: unknown): Promise<T> {
  const response = await backendFetch(url, {method: 'POST', headers: {'Content-Type': 'application/json'},
    body: body === undefined ? undefined : JSON.stringify(body), cache: 'no-store'});
  let data: any = null;
  try { data = await response.json(); } catch { data = null; }
  if (!response.ok) {
    const detail = data?.detail;
    if (detail && Array.isArray(detail.problems)) throw new StrategyRefused(detail.problems);
    throw new StrategyRefused([typeof detail === 'string' ? detail : `Refused (HTTP ${response.status})`]);
  }
  return data as T;
}

export function useStrategyCatalogue() {
  return useQuery({queryKey: USER_STRATEGY_KEYS.catalogue, queryFn: () => getJson<Catalogue>(`${base()}/catalogue`),
    staleTime: 10 * 60_000, ...POLL_DEFAULTS});
}

export function useUserStrategies() {
  return useQuery({queryKey: USER_STRATEGY_KEYS.list, queryFn: () => getJson<StrategyList>(base()),
    staleTime: 30_000, ...POLL_DEFAULTS});
}

export function useUserStrategyResults() {
  return useQuery({queryKey: USER_STRATEGY_KEYS.results, queryFn: () => getJson<RunList>(`${base()}/results`),
    staleTime: 5 * 60_000, ...POLL_DEFAULTS});
}

export function useSaveStrategy() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({spec, strategyId}: {spec: UserStrategySpec; strategyId?: string}) =>
      postUserStrategy<UserStrategy>(base(), {spec, strategy_id: strategyId ?? null}),
    onSuccess: () => client.invalidateQueries({queryKey: USER_STRATEGY_KEYS.list}),
  });
}

export function useSetStrategyActive() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({strategyId, active}: {strategyId: string; active: boolean}) =>
      postUserStrategy<UserStrategy>(`${base()}/${encodeURIComponent(strategyId)}/${active ? 'activate' : 'deactivate'}`),
    onSuccess: () => client.invalidateQueries({queryKey: USER_STRATEGY_KEYS.list}),
  });
}
