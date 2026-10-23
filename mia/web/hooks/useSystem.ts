'use client';
// T-1227 (owner 22 Oct: "reusable dumb components which get data and display"): every read of the System page (overview,
// Checks and notes, Kite rules and data, Accounts and imports, Job details) on React Query. One key per endpoint, so the
// overview, the Kite card, the checks and the settings tab share ONE request and cache entry per endpoint; the header
// refresh re-reads them through QueryProvider ('mia-refresh' invalidates every query). The fetchers stay in lib/ (their
// timeouts and error words are unchanged); the hooks only cache, share and poll them. Read-only: no hook here writes.
import {useQuery, useQueryClient} from '@tanstack/react-query';
import {
  getBatchHealth, getBatchOverview, getBrokerAccounts, getDailyDecisionReports, getSessionNotes, getSessionToday,
  getSettingsView,
} from '@/lib/api-client';
import {orchestratorBaseUrl, serverBaseUrl} from '@/lib/backend-transport';
import {fetchDataSources} from '@/lib/data-sources';
import {getJson} from '@/lib/get-json';
import {loadSettingsOverview} from '@/lib/settings-overview';
import {ALERT_CAP_PATH} from '@/lib/session-controls';
import {REGISTER_PATH} from '@/lib/strategy-register';
import {fetchStaged} from '@/components/dashboard/useDashboard';
import {QUERY_KEYS} from './query-core';
import {useMarketIndices} from './useMarketIndices';

type Json = any;   // the bodies are mapped by components/system/model.js and the settings/session models

/** One key per endpoint: the key is the endpoint path, so two pages reading it can never hold two copies. */
export const SYSTEM_KEYS = {
  serviceHealth: ['orchestrator', '/health'],
  batchHealth: ['orchestrator', '/api/orchestrator/batch-health'],
  batchOverview: ['ai', '/operations/batches'],
  dailyReports: ['orchestrator', '/api/orchestrator/batch/daily?limit=20'],
  settingsOverview: QUERY_KEYS.settingsOverview,
  operationsSummary: ['orchestrator', '/api/operations/summary'],
  kiteStatus: ['server', '/broker/kite/status'],
  riskBudget: ['orchestrator', '/api/orchestrator/risk-budget'],
  riskDay: ['orchestrator', '/api/orchestrator/risk-day'],
  strategyRegister: ['orchestrator', REGISTER_PATH],
  brokerAccounts: ['next', '/api/broker/accounts'],
  settingsView: ['next', '/api/settings'],
  dataSources: ['next', '/api/data-sources'],
  banList: ['orchestrator', '/api/orchestrator/ban-list'],
  banState: ['orchestrator', '/api/orchestrator/ban-list/state'],
  contractFacts: ['orchestrator', '/api/orchestrator/contract-facts'],
  premarketPlan: ['orchestrator', '/api/orchestrator/premarket-plan'],
  indices: QUERY_KEYS.marketIndices,
  chainSnapshots: (date: string) => ['next', '/api/market-insight/snapshots/status', date],
  sessionToday: ['server', '/session/today'],
  sessionNotes: ['server', '/session/notes'],
  testMode: ['orchestrator', '/api/orchestrator/test-mode'],
  signalEngine: ['orchestrator', '/api/orchestrator/signal-engine'],
  alertCap: ['orchestrator', ALERT_CAP_PATH],
  storage: ['orchestrator', '/api/operations/storage'],
} as const;

const orch = (path: string, timeoutMs = 8000) => getJson(`${orchestratorBaseUrl()}${path}`, timeoutMs);

// The overview read each endpoint once (no retry, no poll): a failed read says so at once instead of after a hidden retry.
const ONCE = {retry: false, refetchOnWindowFocus: false, staleTime: 15_000} as const;
const POLL = (ms: number) => ({retry: false, refetchOnWindowFocus: false, refetchInterval: ms, refetchIntervalInBackground: false, staleTime: Math.min(ms, 15_000)});

type ReadOptions = {enabled?: boolean; pollMs?: number};
const opts = ({enabled = true, pollMs}: ReadOptions = {}) => ({...(pollMs ? POLL(pollMs) : ONCE), enabled});

/** Aggregate service states and the existing per-service reasons from GET /health. */
export function useOrchestratorHealth(o: ReadOptions = {pollMs: 60_000}) {
  const query = useQuery<Json>({queryKey: SYSTEM_KEYS.serviceHealth, queryFn: () => orch('/health'), ...opts(o)});
  return {data: query.data ?? null, error: query.error ? (query.error as Error)?.message || 'Health read failed' : '',
    at: query.dataUpdatedAt || null, reload: query.refetch};
}
/** Nightly jobs and their alerts (GET /api/orchestrator/batch-health; 20 s bound for a cold candle-archive scan). */
export const useBatchHealth = (o?: ReadOptions) => useQuery<Json>({queryKey: SYSTEM_KEYS.batchHealth, queryFn: getBatchHealth, ...opts(o)});
export const useBatchOverview = (o?: ReadOptions) => useQuery<Json>({queryKey: SYSTEM_KEYS.batchOverview, queryFn: getBatchOverview, ...opts(o)});
export const useDailyDecisionReports = (o?: ReadOptions) => useQuery<Json>({queryKey: SYSTEM_KEYS.dailyReports, queryFn: getDailyDecisionReports, ...opts(o)});
/** Every setting with its meaning and effective value (read-only; secrets arrive as set / not set). */
export const useSettingsOverview = (o?: ReadOptions) => useQuery<Json>({queryKey: SYSTEM_KEYS.settingsOverview, queryFn: () => loadSettingsOverview(), ...opts(o)});

const kiteUsageOf = (summary: Json) => summary?.market_data_requests || null;
/** T-1143: Kite REST use per family, the market_data_requests slice of GET /api/operations/summary. */
export const useKiteUsage = (o?: ReadOptions) => useQuery<Json>({
  queryKey: SYSTEM_KEYS.operationsSummary, queryFn: () => orch('/api/operations/summary'), select: kiteUsageOf, ...opts(o),
});

/** The one Kite status read (T-1561): the shell's 15 s status poll (lib/use-shell-status) fetches this same cache entry,
 *  so System reads GET /broker/kite/status once on load instead of once for the shell and once (or twice) for the page. */
export const kiteStatusQuery = {queryKey: SYSTEM_KEYS.kiteStatus, queryFn: () => getJson(`${serverBaseUrl()}/broker/kite/status`, 10_000)};
/** Kite session status from the MarketMind server. Never read on the dev PC (enabled: false there). A failed read is not
 *  re-read by each card that mounts after it (retryOnMount: false); the shell's poll reads it again every 15 s. */
export const useKiteStatus = (o?: ReadOptions) => useQuery<Json>({...kiteStatusQuery, ...opts(o), retryOnMount: false});
export const useRiskBudget = (o?: ReadOptions) => useQuery<Json>({queryKey: SYSTEM_KEYS.riskBudget, queryFn: () => orch('/api/orchestrator/risk-budget', 10_000), ...opts(o)});
/** Owner 22 Oct: every rule and strategy with its results (GET /api/orchestrator/strategy-register). */
export const useStrategyRegister = (o?: ReadOptions) => useQuery<Json>({queryKey: SYSTEM_KEYS.strategyRegister, queryFn: () => orch(REGISTER_PATH, 15_000), ...opts(o)});
export const useBrokerAccounts = (o?: ReadOptions) => useQuery<Json>({queryKey: SYSTEM_KEYS.brokerAccounts, queryFn: getBrokerAccounts, ...opts(o)});
export const useSettingsView = (o?: ReadOptions) => useQuery<Json>({queryKey: SYSTEM_KEYS.settingsView, queryFn: getSettingsView, ...opts(o)});
/** T-1516 System › Storage: every data store's size, days held, growth, retention, the copies and disk headroom
 *  (GET /api/operations/storage; the service caches it for 60 s, the sizes are measured by the host every 6 h). */
export const useStorage = (o: ReadOptions = {pollMs: 60_000}) => useQuery<Json>({queryKey: SYSTEM_KEYS.storage, queryFn: () => orch('/api/operations/storage', 10_000), ...opts(o)});
export const useDataSources = (o?: ReadOptions) => useQuery<Json>({queryKey: SYSTEM_KEYS.dataSources, queryFn: () => fetchDataSources(), ...opts(o)});

/** {data, error, at, loading, reload}: the read shape the session and settings models take (null data, '' error). */
export interface Read<T = Json> { data: T | null; error: string; at: number | null; loading: boolean; reload: () => Promise<unknown> }
export function asRead<T = Json>(q: {data?: T; error: unknown; dataUpdatedAt: number; refetch: () => Promise<unknown>}): Read<T> {
  const error = q.error ? ((q.error as Error)?.message || 'unavailable') : '';
  const data = q.data === undefined ? null : q.data;
  return {data, error, at: q.dataUpdatedAt || null, loading: data === null && !error, reload: q.refetch};
}

// Checks and notes: each read polls on its own schedule (paused while the tab is hidden); a timed-out first read is tried
// again with a longer bound (8 / 20 / 40 s, fetchStaged) until the endpoint has answered once, as before.
function useSessionRead(key: readonly unknown[], load: () => Promise<Json>, pollMs: number, enabled = true): Read {
  const client = useQueryClient();
  const queryFn = () => fetchStaged(load, {hasData: client.getQueryData(key) !== undefined});
  return asRead(useQuery<Json>({queryKey: key, queryFn, ...opts({pollMs, enabled})}));
}

export function useSessionReads({date, kite = true, full = true}: {date: string; kite?: boolean; full?: boolean}) {
  return {
    kite: useSessionRead(SYSTEM_KEYS.kiteStatus, () => getJson(`${serverBaseUrl()}/broker/kite/status`, 10_000), 60_000, kite),
    health: useSessionRead(SYSTEM_KEYS.batchHealth, getBatchHealth, 60_000, full),
    serviceHealth: useSessionRead(SYSTEM_KEYS.serviceHealth, () => orch('/health'), 60_000),
    banList: useSessionRead(SYSTEM_KEYS.banList, () => orch('/api/orchestrator/ban-list'), 60_000),
    banState: useSessionRead(SYSTEM_KEYS.banState, () => orch('/api/orchestrator/ban-list/state'), 60_000),
    facts: useSessionRead(SYSTEM_KEYS.contractFacts, () => orch('/api/orchestrator/contract-facts'), 300_000),
    plan: useSessionRead(SYSTEM_KEYS.premarketPlan, () => orch('/api/orchestrator/premarket-plan', 12_000), 300_000),
    indices: asRead(useMarketIndices(60_000)),
    chainSnapshots: useSessionRead(SYSTEM_KEYS.chainSnapshots(date), () => getJson(`/api/market-insight/snapshots/status?date=${date}`), 60_000),
    risk: useSessionRead(SYSTEM_KEYS.riskBudget, () => orch('/api/orchestrator/risk-budget', 10_000), 60_000),
    riskDay: useSessionRead(SYSTEM_KEYS.riskDay, () => orch('/api/orchestrator/risk-day'), 60_000),
    today: useSessionRead(SYSTEM_KEYS.sessionToday, getSessionToday, 60_000),
    notes: useSessionRead(SYSTEM_KEYS.sessionNotes, getSessionNotes, 60_000, full),
    settings: useSessionRead(SYSTEM_KEYS.settingsOverview, () => loadSettingsOverview(), 300_000, full),
    testMode: useSessionRead(SYSTEM_KEYS.testMode, () => orch('/api/orchestrator/test-mode'), 300_000, full),
    engine: useSessionRead(SYSTEM_KEYS.signalEngine, () => orch('/api/orchestrator/signal-engine'), 300_000, full),
    cap: useSessionRead(SYSTEM_KEYS.alertCap, () => orch(ALERT_CAP_PATH), 300_000, full),
  };
}
