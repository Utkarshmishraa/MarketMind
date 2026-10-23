// T-1214: shared plumbing for the domain hooks (hooks/use<Domain>.ts). React Query is the only fetch layer for pages:
// - one query key per endpoint (QUERY_KEYS), so every component reading an endpoint shares ONE request and cache entry;
// - polls use refetchInterval with refetchIntervalInBackground false, so React Query's focusManager pauses them while
//   the tab is hidden (document visibilitychange) and resumes them when it is visible again;
// - `select` hands a component only its slice, and it re-renders only when that slice changes;
// - reads go through lib/api-client backendFetch, so createReadTransport's dedupe and the request telemetry stay
//   underneath. No AbortSignal is passed down: a signal would bypass that dedupe.
import {backendFetch} from '@/lib/api-client';

export const QUERY_KEYS = {
  // T-1266: shell and page readers share the same endpoint cache; these tuples also match the System page keys.
  shellContext: ['next', '/api/shell/context'] as const,
  settingsOverview: ['orchestrator', '/api/orchestrator/settings-overview'] as const,
  marketIndices: ['orchestrator', '/api/market/indices'] as const,
  dashboardMarket: (resource: string, params = '') => ['server', `/broker/kite/dashboard/${resource}`, params] as const,
  systemStatus: ['system-status'] as const,
  opsBoard: ['ops-board'] as const,
  serviceRestart: ['orchestrator', '/api/system/restart'] as const,   // T-1519: System › Health Restart (hooks/useServiceRestart.ts)
  paperLedger: (kind: 'LIVE' | 'REPLAY') => ['orchestrator', '/api/orchestrator/paper-ledger', kind] as const,
  aiModel: ['ai-model'] as const,   // T-1221: GET /ai/model on the server (hooks/useAiModel.ts)
  news: (params: Record<string, string | number | boolean>) => ['news', params] as const,
  // T-1227: Personal trades (hooks/usePersonalTrades.ts) and Market insight (hooks/useMarketInsight.ts)
  personalPositions: ['tracker-personal-positions'] as const,
  personalPrices: ['tracker-personal-prices'] as const,
  personalTrades: (range: {from?: string; to?: string}) => ['tracker-personal-trades', range] as const,
  personalAnalytics: (period: string) => ['tracker-personal-analytics', period] as const,
  // T-1399: one key for every reader of /risk-day (the shell's open-risk line, Trades, Dashboard, System) = one read per poll
  riskDay: ['orchestrator', '/api/orchestrator/risk-day'] as const,
  kitePositions: ['broker-kite-positions'] as const,
  contractFacts: ['orchestrator-contract-facts'] as const,
  insight: (path: string, params: Record<string, string | number | boolean | null> = {}) => ['market-insight', path, params] as const,
  // T-1254: Portfolio (hooks/usePortfolio.ts, useHoldings.ts); its trades read reuses personalTrades (same endpoint, one key)
  portfolioHoldings: ['portfolio-holdings'] as const,
  portfolioKiteConnection: ['portfolio-kite-connection'] as const,
  portfolioKiteHoldings: ['portfolio-kite-holdings'] as const,
  portfolioLivePrices: (symbols: readonly string[]) => ['portfolio-live-prices', symbols] as const,
  portfolioInsights: (holdings: readonly unknown[]) => ['portfolio-insights', holdings] as const,
} as const;

/** What a page's view reads from one query: the last good data (kept through a failed refresh), the failure in words,
 * loading only until the first answer, the time of the last good answer, and a reload action. */
export interface PollState<T> {
  data: T | null;
  error: string;
  loading: boolean;
  at: number | null;
  reload: () => Promise<unknown>;
}

export function pollState<T>(query: {data?: T; error: unknown; isLoading: boolean; dataUpdatedAt: number; refetch: () => Promise<unknown>},
  fallback = 'unavailable'): PollState<T> {
  const error = query.error ? (query.error as Error)?.message || fallback : '';
  return {data: query.data ?? null, error, loading: query.isLoading, at: query.dataUpdatedAt || null, reload: () => query.refetch()};
}

// T-1564: the last ETag and body per URL (memory only, this tab), sent back as If-None-Match; a 304 returns that same
// body, so React Query keeps the data (structural sharing: no re-render) and every age on screen is still computed from
// the body's own timestamps. 'no-store' stays: the validator is ours, the browser cache is not used.
const validators = new Map<string, {etag: string; body: unknown}>();
const MAX_VALIDATORS = 100;

/** GET a JSON body; a non-2xx answer or a non-JSON body is an error (a page shows ErrorState, never a green panel).
 * A 304 to the If-None-Match this sends is the last body again (T-1564). */
export async function getJson<T>(url: string): Promise<T> {
  const memo = validators.get(url);
  const response = await backendFetch(url, memo ? {cache: 'no-store', headers: {'If-None-Match': memo.etag}} : {cache: 'no-store'});
  if (response.status === 304 && memo) return memo.body as T;
  let body: unknown = null;
  try { body = await response.json(); } catch { body = null; }
  if (!response.ok) {
    const detail = body && typeof body === 'object' ? (body as {detail?: string; message?: string}).detail || (body as {message?: string}).message : null;
    throw new Error(detail || `${url} answered HTTP ${response.status}`);
  }
  if (body === null) throw new Error(`${url} returned no JSON body`);
  const etag = response.headers?.get?.('ETag') || null;
  validators.delete(url);
  if (etag) {
    validators.set(url, {etag, body});
    if (validators.size > MAX_VALIDATORS) validators.delete(validators.keys().next().value as string);
  }
  return body as T;
}

export const POLL_DEFAULTS = {
  refetchIntervalInBackground: false,
  refetchOnWindowFocus: false,
} as const;
