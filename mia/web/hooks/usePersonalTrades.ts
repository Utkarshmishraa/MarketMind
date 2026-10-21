'use client';
// T-1227: every read and write of the Personal trades page (components/personal), on React Query (one key per endpoint,
// QUERY_KEYS). The page container calls these hooks, maps the answers (components/personal/page-model.js) and renders
// the view; no component fetches or polls by itself. Read-only towards the broker: the browser only talks to MIA's
// Trade Tracker, Orchestrator and Server through this origin; nothing here places, modifies or cancels an order.
//
// Cadence (unchanged from the usePoll version, live 8 Oct 2026 "UI shows my trades late"):
// - positions every 5 s while the session or a position is open, else 15 s (personalPollMs);
// - live prices every 1 s while a position is open (LIVE_PRICES_MS);
// - Kite positions every 15 s, risk-day every 60 s;
// - closed trades every 30 s only while the exchange session is open (PERSONAL_TRADES_SESSION_POLL_MS);
// - analytics only on the Performance view.
// Every poll pauses while the tab is hidden and re-reads when it is visible again. A failed refresh keeps the last
// rows and reports the reason (pollState).
import {keepPreviousData, useMutation, useQuery, useQueryClient} from '@tanstack/react-query';
import {backendFetch} from '@/lib/api-client';
import {orchestratorBaseUrl, serverBaseUrl, trackerBaseUrl} from '@/lib/backend-transport';
import {getPersonalAnalytics, getPersonalTrades, importTradebook, PERSONAL_TRADES_SESSION_POLL_MS, personalPollMs, setPersonalStop, syncPersonal} from '@/lib/personal-trades';
import {hasOpenPosition, LIVE_PRICES_MS} from '@/components/personal/live-prices';
import {pollState, QUERY_KEYS} from './query-core';

type Body = Record<string, unknown> & {items?: unknown[]; sync?: {market?: string} | null};
type Range = {from?: string; to?: string};

// Personal reads report the Tracker's own words ("unreachable", its `detail`, or the HTTP status) on the page.
async function readJson(url: string, {bypassReadCache = false} = {}): Promise<Body> {
  const init: RequestInit = {cache: 'no-store'};
  // Position polling is faster than the shared transport's 15 s GET cache. A caller-owned signal opts this read out of
  // response sharing so every visible refresh reaches the Tracker for its current snapshot.
  if (bypassReadCache) init.signal = new AbortController().signal;
  let response: Response;
  try { response = await backendFetch(url, init); } catch { throw new Error('unreachable'); }
  const body = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(typeof body?.detail === 'string' ? body.detail : `HTTP ${response.status}`);
  return body || {};
}

export const loadPositionsAll = () => readJson(`${trackerBaseUrl()}/api/tracker/personal/positions?status=all`, {bypassReadCache: true});
export const loadRiskDay = () => readJson(`${orchestratorBaseUrl()}/api/orchestrator/risk-day`);
// T-796: Kite's own Positions view (read-only), to show its figures beside MIA's legs and reconcile the day total
export const loadKitePositions = () => readJson(`${serverBaseUrl()}/broker/kite/positions`);
// 8 Oct: each open position's price from the Kite stream tick (or the REST snapshot labelled delayed), with its age
export async function loadLivePrices() {
  const res = await backendFetch(`${trackerBaseUrl()}/api/tracker/personal/prices`, {headers: {Accept: 'application/json'}, cache: 'no-store'});
  if (!res.ok) throw new Error(`Trade Tracker prices HTTP ${res.status}`);
  const body = await res.json();
  return {...body, receivedAt: Date.now()};
}

const PERSONAL_POLL = {refetchIntervalInBackground: false, refetchOnWindowFocus: true, retry: false, staleTime: 0} as const;

export function personalPositionsQuery() {
  return {queryKey: QUERY_KEYS.personalPositions, queryFn: loadPositionsAll, ...PERSONAL_POLL,
    refetchInterval: (query: {state: {data?: Body}}) => personalPollMs(query.state.data)};
}
export function personalPricesQuery(enabled: boolean) {
  return {queryKey: QUERY_KEYS.personalPrices, queryFn: loadLivePrices, ...PERSONAL_POLL, enabled, refetchInterval: LIVE_PRICES_MS};
}
export function riskDayQuery(enabled = true) {
  return {queryKey: QUERY_KEYS.riskDay, queryFn: loadRiskDay, ...PERSONAL_POLL, enabled, refetchInterval: 60_000};
}
export function kitePositionsQuery() {
  return {queryKey: QUERY_KEYS.kitePositions, queryFn: loadKitePositions, ...PERSONAL_POLL, refetchInterval: 15_000};
}
/** "From" after "To" reads nothing: the page says why and keeps the last rows (placeholderData). */
export function rangeProblem(range: Range | null | undefined) {
  return range?.from && range?.to && range.from > range.to ? '"From" must be on or before "To".' : '';
}
export function personalTradesQuery(range: Range, sessionOpen: boolean) {
  return {queryKey: QUERY_KEYS.personalTrades({from: range?.from, to: range?.to}), queryFn: () => getPersonalTrades(range, backendFetch),
    ...PERSONAL_POLL, enabled: !rangeProblem(range), placeholderData: keepPreviousData, refetchOnWindowFocus: sessionOpen,
    refetchInterval: sessionOpen ? PERSONAL_TRADES_SESSION_POLL_MS : (false as const)};
}
export function personalAnalyticsQuery(period: string, enabled: boolean) {
  return {queryKey: QUERY_KEYS.personalAnalytics(period), queryFn: () => getPersonalAnalytics(period, backendFetch),
    ...PERSONAL_POLL, refetchOnWindowFocus: false, enabled, placeholderData: keepPreviousData};
}

/** All reads of the page. `plan` is model.readPlan({view}); `range` the Earlier lane's dates; `period` Performance's. */
export function usePersonalTrades({plan, range, period}: {plan: {analytics: boolean; riskDay: boolean}; range: Range; period: string}) {
  const positionsQ = useQuery(personalPositionsQuery());
  const positions = pollState<Body>(positionsQ);
  const live = pollState<Body>(useQuery(personalPricesQuery(hasOpenPosition(positions.data))));
  const riskDay = pollState<Body>(useQuery(riskDayQuery(plan.riskDay)));
  const kitePositions = pollState<Body>(useQuery(kitePositionsQuery()));
  const sessionOpen = positions.data?.sync?.market === 'OPEN';
  const tradesQ = useQuery(personalTradesQuery(range, sessionOpen));
  const problem = rangeProblem(range);
  const trades = {...pollState(tradesQ), error: problem || (tradesQ.error ? (tradesQ.error as Error).message || 'unavailable' : '')};
  const analytics = pollState(useQuery(personalAnalyticsQuery(period, plan.analytics)));
  return {positions, live, riskDay, kitePositions, trades, analytics};
}

/** Writes: Sync now, my stop, the Console tradebook import. Each re-reads what it changed. */
export function usePersonalActions() {
  const client = useQueryClient();
  const refreshRows = () => Promise.all([
    client.invalidateQueries({queryKey: QUERY_KEYS.personalPositions}),
    client.invalidateQueries({queryKey: ['tracker-personal-trades']}),
  ]);
  const sync = useMutation({mutationFn: () => syncPersonal(backendFetch), onSuccess: refreshRows});
  const stop = useMutation({mutationFn: ({id, value}: {id: string; value: string}) => setPersonalStop(id, value, backendFetch),
    onSuccess: () => client.invalidateQueries({queryKey: QUERY_KEYS.personalPositions})});
  const tradebook = useMutation({mutationFn: (file: File) => importTradebook(file, backendFetch),
    onSuccess: () => client.invalidateQueries({queryKey: ['tracker-personal-trades']})});
  return {
    sync: () => sync.mutateAsync(),
    syncing: sync.isPending,
    setStop: (id: string, value: string) => stop.mutateAsync({id, value}),
    importTradebook: (file: File) => tradebook.mutateAsync(file),
    refreshRows,
  };
}
