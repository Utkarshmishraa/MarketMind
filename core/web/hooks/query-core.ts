// T-1214: shared plumbing for the domain hooks (hooks/use<Domain>.ts). React Query is the only fetch layer for pages:
// - one query key per endpoint (QUERY_KEYS), so every component reading an endpoint shares ONE request and cache entry;
// - polls use refetchInterval with refetchIntervalInBackground false, so React Query's focusManager pauses them while
//   the tab is hidden (document visibilitychange) and resumes them when it is visible again;
// - `select` hands a component only its slice, and it re-renders only when that slice changes;
// - reads go through lib/get-json.js (the one JSON read: the tab's data hub, one leader tab per browser, ETag 304s and
//   list deltas underneath, the request telemetry of lib/api-client backendFetch).
import {useContext, useEffect, useSyncExternalStore} from 'react';
import {QueryClientContext, useQuery, type QueryClient, type UseQueryResult} from '@tanstack/react-query';
import {orchestratorBaseUrl, serverBaseUrl, trackerBaseUrl} from '@/lib/backend-transport';
import {canonicalKey, getDataHub, pollPeriod, pushCovered, PUSH_SAFETY_MS} from '@/lib/data-hub';
import {marketPhase, rebuildRetry, sessionPeriod} from '@/lib/poll-cadence';
import {onShellSession} from '@/lib/shell-session';
import {getJson} from '@/lib/get-json';
import {CONFIG_CONTEXT_PATH} from '@/lib/config-context';
import {SHELL_HEALTH_PATH} from '@/lib/shell-health';
import {personalPollMs} from '@/lib/personal-poll';
import {LIVE_PRICES_MS} from '@/components/personal/live-prices';
import {claimDeskMonitor, monitorPath} from '@/components/alerts-global/monitor-paths';

export const SHELL_MACHINE_PATH = '/api/shell/machine';

export const QUERY_KEYS = {
  // T-1266: shell and page readers share the same endpoint cache; these tuples also match the System page keys.
  // T-1208: the Orchestrator's one config/context read (schedule, calendar, rules, stale limit, facts, Insight context)
  configContext: ['orchestrator', CONFIG_CONTEXT_PATH] as const,
  shellMachine: ['next', SHELL_MACHINE_PATH] as const,   // this web server's machine role and read-only flag
  settingsOverview: ['orchestrator', '/api/ideas/settings-overview'] as const,
  marketIndices: ['orchestrator', '/api/ideas/market/indices'] as const,
  dashboardMarket: (resource: string, params = '') => ['server', `/kite/dashboard/${resource}`, params] as const,
  opsBoard: ['ops-board'] as const,
  serviceRestart: ['orchestrator', '/api/ideas/system/restart'] as const,   // T-1519: System › Health Restart (hooks/useServiceRestart.ts)
  chromeDelivery: ['orchestrator', '/api/ideas/alerts/delivery'] as const,   // T-3102: System › Health's Chrome notifications
  paperLedger: (kind: 'LIVE' | 'REPLAY') => ['orchestrator', '/api/ideas/paper-ledger', kind] as const,
  paperToday: ['orchestrator', '/api/ideas/paper-today'] as const,   // T-3068: Backtest > Paper's live card
  aiModel: ['ai-model'] as const,   // T-1221: GET /ai/model on the server (hooks/useAiModel.ts)
  news: (params: Record<string, string | number | boolean>) => ['news', params] as const,
  // T-1227: Personal trades (hooks/usePersonalTrades.ts) and Market insight (hooks/useMarketInsight.ts); the positions and
  // prices are datasets (DATASET keys below)
  personalTrades: (range: {from?: string; to?: string}) => ['tracker-personal-trades', range] as const,
  personalTrade: (id: string, rev: string) => ['tracker-personal-trades', 'trade', id, rev] as const,   // T-2241: one closed trade's file
  personalAnalytics: (period: string) => ['tracker-personal-analytics', period] as const,
  kitePositions: ['broker-kite-positions'] as const,
  contractFacts: ['orchestrator-contract-facts'] as const,
  insight: (path: string, params: Record<string, string | number | boolean | null> = {}) => ['market-insight', path, params] as const,
  // T-1254: Portfolio (hooks/usePortfolio.ts, useHoldings.ts); its trades read reuses personalTrades (same endpoint, one key)
  portfolioKiteConnection: ['portfolio-kite-connection'] as const,
  portfolioKiteHoldings: ['portfolio-kite-holdings'] as const,
  portfolioAtOpen: ['portfolio-at-open'] as const,   // T-2959: the holdings at the GIFT NIFTY implied open (trades)
  portfolioLivePrices: (symbols: readonly string[]) => ['portfolio-live-prices', symbols] as const,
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

export const POLL_DEFAULTS = {
  refetchIntervalInBackground: false,
  refetchOnWindowFocus: false,
} as const;

// ── T-586 follow-up (owner 24 Oct): ONE shared hook per dataset, ONE poller per browser ────────────────────────────
// Every page, the shell and the Charts list read these datasets through useDataset(name) (canonical key DATASET_KEYS
// [name]; no page keeps a copy of its own). Each read goes through lib/get-json.js -> the tab's data hub: the leader tab
// of the browser fetches (ETag / delta) and broadcasts, so N tabs make one request per period; a broadcast answer lands
// in every tab's cache at once (useDataHubBridge). Push first: while the Orchestrator event stream is open, a dataset an
// event names (desk-poll.js CHANGE_PATHS) polls only at PUSH_SAFETY_MS and its change event re-reads it at once. Polls
// pause while the tab is hidden (React Query's focus manager); a change event still re-reads an active dataset.
type DatasetBase = 'orchestrator' | 'tracker' | 'server' | 'next';
export interface Dataset {
  base: DatasetBase;
  path: string;
  /** poll period in ms; a function of the last body for a cadence that follows the data (false = no poll) */
  intervalMs: number | ((data: unknown) => number | false);
  timeoutMs?: number;
  /** off-market floor of the period (lib/poll-cadence sessionPeriod; default OFF_MARKET_POLL_MS 15 min). The phase read
   * itself and the status lines keep a shorter one, so the open and a login are seen within a minute. */
  offMarketMs?: number;
  /** T-1715: a `rebuilding: true` answer is asked again once soon (lib/poll-cadence rebuildRetry) */
  rebuildRetry?: boolean;
}
export const DATASETS = {
  // T-2592 (target architecture view 03): the tab's ONE /monitor read, shared by the shell's alert rail, the Desk, the
  // Charts Desk list and the Dashboard (each takes its own view of the same answer). Its path is the tab's view now
  // (alerts-global/monitor-paths.js monitorPath: view=desk while the Desk or the Charts list is drawn, else view=alerts).
  monitor: {base: 'orchestrator', get path() { return monitorPath(); }, intervalMs: 15_000, offMarketMs: PUSH_SAFETY_MS},
  // T-1510: the Desk's ideas and decided-entries lists (the same URLs desk-v2.js polls). T-2877 (owner 5 Nov: every idea
  // is listed): every idea of the session, not only the notified ones (an idea kept silent is Being tested on paper)
  deskIdeas: {base: 'orchestrator', path: '/api/ideas/list?mode=live&limit=400&session=latest&carry=true', intervalMs: 60_000},
  deskInbox: {base: 'orchestrator', path: '/api/ideas/inbox?mode=live&limit=200&view=history', intervalMs: 60_000},
  // T-1919: Charts reuses the server's read-only ticker universe; no stock catalogue endpoint of its own. T-1941: the
  // server route is /tickers/universe (no /api prefix, like /session/today); /api/... 404s through /api/broker.
  tickerUniverse: {base: 'server', path: '/tickers/universe', intervalMs: 300_000},
  topIdeas: {base: 'orchestrator', path: '/api/ideas/list/top?n=10', intervalMs: 60_000},
  // T-2449: Market insight's "our past ideas" on a symbol: the newest notified ideas of every session (no events), filtered
  // on the page; the same ideas list the Desk reads, without its session filter
  ideasHistory: {base: 'orchestrator', path: '/api/ideas/list?mode=live&limit=300&notified_only=true&events=none', intervalMs: 300_000},
  // T-1399: the one /risk-day read (the shell's open-risk line, Trades, Dashboard, System)
  riskDay: {base: 'orchestrator', path: '/api/ideas/risk-day', intervalMs: 60_000},
  // the phase source of every cadence (lib/poll-cadence): off-market once a minute, so the 08:00 pre-open is seen at once
  sessionMode: {base: 'orchestrator', path: '/api/ideas/session/mode', intervalMs: 15_000, timeoutMs: 4_000, offMarketMs: 60_000},
  sessionToday: {base: 'server', path: '/session/today', intervalMs: 60_000, timeoutMs: 6_000},
  // the shell strip (lib/use-shell-status.js) and System: the server's Kite booleans, the WS line
  kiteStatus: {base: 'server', path: '/kite/status', intervalMs: 15_000, timeoutMs: 10_000, offMarketMs: 60_000},
  shellStream: {base: 'next', path: '/api/shell/stream', intervalMs: 15_000, timeoutMs: 4_000},
  // T-1697: the System pill's lean view of the operations board (app/api/shell/health; System and News read the full board)
  shellHealth: {base: 'next', path: SHELL_HEALTH_PATH, intervalMs: 15_000, timeoutMs: 8_000, offMarketMs: 60_000},
  premarketPlan: {base: 'orchestrator', path: '/api/ideas/premarket-plan', intervalMs: 300_000, timeoutMs: 12_000, rebuildRetry: true},
  // T-1227: positions every 5 s in session (or, phase unknown, while a position is open), else 15 s; prices every 1 s;
  // off-market both every 15 min (time-awareness G10 #1: was 5 s + 1 s all night with a carried position)
  personalPositions: {base: 'tracker', path: '/api/trades/personal/positions?status=all',
    intervalMs: (data: unknown) => personalPollMs(data as any)},
  personalPrices: {base: 'tracker', path: '/api/trades/personal/prices', intervalMs: LIVE_PRICES_MS},
} as const satisfies Record<string, Dataset>;
export type DatasetName = keyof typeof DATASETS;

const BASES: Record<DatasetBase, () => string> = {orchestrator: orchestratorBaseUrl, tracker: trackerBaseUrl, server: serverBaseUrl,
  next: () => ''};
export const datasetUrl = (name: DatasetName) => `${BASES[DATASETS[name].base]()}${DATASETS[name].path}`;
/** The canonical React Query key of a dataset: ['data', name]. */
export const datasetKey = (name: DatasetName) => ['data', name] as const;
/** A poll reuses an answer of any tab at most this share of its period old, so N tabs make one request per period. */
export const SHARE_OF_PERIOD = 0.8;

/** The period the dataset's reads are shared over (push first, never the off-market floor: a read after a return or
 * the open is fresh). */
function basePeriod(name: DatasetName, data: unknown): number | false {
  const def: Dataset = DATASETS[name];
  const ms = typeof def.intervalMs === 'function' ? def.intervalMs(data) : def.intervalMs;
  return ms ? pollPeriod(def.path, ms) : false;
}
/** The dataset's poll period now: its base period, slowed off-market (lib/poll-cadence, the one cadence rule). */
export function periodOf(name: DatasetName, data: unknown): number | false {
  const ms = basePeriod(name, data);
  return ms ? sessionPeriod(ms, undefined, (DATASETS[name] as Dataset).offMarketMs) : false;
}

/** Time-awareness G10 #3: the session schedule with the server reader's day answers (schedule.session_days) from the
 * shell's ONE config/context read (lib/use-shell-status; this hook never reads it a second time). null until it is read,
 * or outside the app's query provider. Pages take day facts (next / previous session, special sessions) from it with
 * lib/market-calendar.js, never from a weekday or holiday rule of their own. */
export function useServedSchedule(): any {
  const client = useContext(QueryClientContext);
  const get = () => (client?.getQueryData(QUERY_KEYS.configContext) as {schedule?: unknown} | undefined)?.schedule ?? null;
  const subscribe = (l: () => void) => (client ? client.getQueryCache().subscribe(l) : () => {});
  return useSyncExternalStore(subscribe, get, () => null);
}

/** Reads one dataset: an answer any tab of this browser fetched within SHARE_OF_PERIOD of its period is reused (pass
 * maxAgeMs 0 for a fresh read); timeoutMs defaults to the dataset's own limit. */
export function readDataset<T = unknown>(name: DatasetName, {maxAgeMs, timeoutMs}: {maxAgeMs?: number; timeoutMs?: number} = {}): Promise<T> {
  const age = maxAgeMs ?? Math.floor((Number(basePeriod(name, undefined)) || 0) * SHARE_OF_PERIOD);
  return getJson(datasetUrl(name), {maxAgeMs: age, timeoutMs: timeoutMs || (DATASETS[name] as Dataset).timeoutMs || 8_000}) as Promise<T>;
}

/** T-2592: the shell rail's read of the tab's one /monitor answer: the same URL and sharing window as the pages' polls
 *  (so one request serves both), the compact view while the tab is hidden. */
export function readMonitor<T = unknown>(hidden = false): Promise<T> {
  return getJson(`${orchestratorBaseUrl()}${monitorPath(hidden)}`,
    {maxAgeMs: Math.floor((Number(basePeriod('monitor', undefined)) || 0) * SHARE_OF_PERIOD), timeoutMs: 8_000}) as Promise<T>;
}

/** T-2592: the Desk view of the tab's one /monitor read, claimed while the caller is drawn (the Desk page, the Charts
 *  Desk list). A kept compact answer is marked stale, so the Desk's first read is its own view. Returns the release. */
export function claimDeskView(client: QueryClient | null | undefined): () => void {
  const release = claimDeskMonitor();
  const kept = client?.getQueryData(datasetKey('monitor')) as {view?: string} | undefined;
  if (client && (!kept || kept.view === 'alerts')) client.invalidateQueries({queryKey: datasetKey('monitor')});
  return release;
}
/** The hook form of claimDeskView (call it before the component's own useDataset('monitor')). */
export function useDeskView() {
  const client = useContext(QueryClientContext);
  useEffect(() => claimDeskView(client), [client]);
}

export interface DatasetOptions<T> {
  enabled?: boolean;
  select?: (data: any) => T;
  /** another loader of the same dataset (e.g. System's staged time limits); it must read through readDataset */
  load?: () => Promise<unknown>;
}
/** React Query options of a dataset (useDataset; also for useQueries / fetchQuery). */
const RETRIES = new Map<DatasetName, ReturnType<typeof rebuildRetry>>();
const retryOf = (name: DatasetName) => {
  if (!(DATASETS[name] as Dataset).rebuildRetry) return null;
  if (!RETRIES.has(name)) RETRIES.set(name, rebuildRetry());
  return RETRIES.get(name)!;
};
export function datasetQuery<T = unknown>(name: DatasetName, {enabled = true, select, load}: DatasetOptions<T> = {}) {
  const retry = retryOf(name);
  return {
    queryKey: datasetKey(name),
    queryFn: () => (load ? load() : readDataset(name, retry?.freshRead() ? {maxAgeMs: 0} : {})),
    meta: {hub: canonicalKey(datasetUrl(name))},
    enabled, select,
    refetchInterval: (query: {state: {data?: unknown}}) => {
      const ms = periodOf(name, query.state.data);
      return retry && ms ? retry.period(query.state.data, ms) : ms;
    },
    refetchIntervalInBackground: false, refetchOnWindowFocus: true, retry: false,
    staleTime: Math.min(Number(basePeriod(name, undefined)) || 15_000, 15_000),
  };
}
/** THE hook of a dataset. */
export function useDataset<T = unknown>(name: DatasetName, options: DatasetOptions<T> = {}) {
  return useQuery(datasetQuery<T>(name, options) as any) as UseQueryResult<T>;
}

/** QueryProvider: answers another tab fetched land in this tab's cache at once; a change event re-reads what it names;
 * a market phase change (in session <-> off-market, lib/poll-cadence) re-reads every active query at once, which also
 * re-arms each poll at its new period (a 15 min off-market timer never delays the first read after the open). */
export function useDataHubBridge(client: QueryClient) {
  useEffect(() => {
    const hub = getDataHub();
    if (!hub) return undefined;
    const ofKey = (key: string) => client.getQueryCache().findAll({predicate: q => (q.meta as {hub?: string} | undefined)?.hub === key});
    const offData = hub.onData((key: string, data: unknown, at: number) => {
      for (const q of ofKey(key)) {
        if (q.state.fetchStatus === 'fetching' || q.state.dataUpdatedAt >= at) continue;   // this tab's own read lands by itself
        // the hub's clock only moves forward (data-hub hubClock); React Query ages by Date.now(), so never date an answer
        // after it (a fixed or stepped-back wall clock would otherwise keep the answer "fresh" for ever)
        client.setQueryData(q.queryKey, data, {updatedAt: Math.min(at, Date.now())});
      }
    });
    const offEvents = hub.onEvent((type: string, ev: {stale?: string[]; open?: boolean}) => {
      if (type === 'resync') client.invalidateQueries({predicate: q => Boolean((q.meta as {hub?: string} | undefined)?.hub)});
      // T-586: while the stream is open an event-covered read polls only every PUSH_SAFETY_MS (its change event re-reads
      // it). When the stream drops, each such read is re-read at once, which re-arms its poll at its own period (the
      // armed safety timer would otherwise wait up to PUSH_SAFETY_MS before the first poll without push).
      else if (type === 'stream' && ev?.open === false) {
        client.invalidateQueries({predicate: q => pushCovered((q.meta as {hub?: string} | undefined)?.hub || '')});
      }
      else if (type === 'change' && ev.stale?.length) {
        const stale = new Set(ev.stale);
        client.invalidateQueries({predicate: q => stale.has((q.meta as {hub?: string} | undefined)?.hub || '')});
      }
    });
    return () => { offData(); offEvents(); };
  }, [client]);
  useEffect(() => {
    let phase = marketPhase();
    return onShellSession(() => {
      const next = marketPhase();
      // unknown -> known is the first answer (each poll re-arms at its next read); only a known change re-reads
      if (next !== phase && phase !== 'unknown' && next !== 'unknown') client.invalidateQueries();
      if (next !== 'unknown') phase = next;
    });
  }, [client]);
}
