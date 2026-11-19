// T-1214: shared plumbing for the domain hooks (hooks/use<Domain>.ts). React Query is the only fetch layer for pages:
// - one query key per endpoint (QUERY_KEYS), so every component reading an endpoint shares ONE request and cache entry;
// - polls use refetchInterval with refetchIntervalInBackground false, so React Query's focusManager pauses them while
//   the tab is hidden (document visibilitychange) and resumes them when it is visible again;
// - `select` hands a component only its slice, and it re-renders only when that slice changes;
// - reads go through lib/get-json.ts (the one JSON read: the tab's data hub, one leader tab per browser, ETag 304s and
//   list deltas underneath, the request telemetry of lib/api-client backendFetch).
import {useContext, useEffect, useSyncExternalStore} from 'react';
import {QueryClientContext, useQuery, type QueryClient, type UseQueryResult} from '@tanstack/react-query';
import {ideasBaseUrl, serverBaseUrl, trackerBaseUrl} from '@/lib/backend-transport';
import {canonicalKey, getDataHub, pollPeriod, pushCovered, PUSH_SAFETY_MS} from '@/lib/data-hub';
import {marketPhase, rebuildRetry, sessionPeriod} from '@/lib/poll-cadence';
import {onShellSession} from '@/lib/shell-session';
import {getJson} from '@/lib/get-json';
import {CONFIG_CONTEXT_PATH} from '@/lib/config-context';
import {SHELL_HEALTH_PATH} from '@/lib/shell-health';
import {personalPollMs} from '@/lib/personal-poll';
import {monitorPath} from '@/components/alerts-global/monitor-paths';
import {privateReadRefused, seesOwnerTrades} from '@/lib/owner-private.mjs';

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
  paperCapital: (capital: number) => ['orchestrator', '/api/ideas/paper-capital', capital] as const,   // owner 19 Nov 2026: the paper ledger replayed on 1-5 lakh
  paperScorecard: ['orchestrator', '/api/ideas/paper-scorecard'] as const,   // owner 12 Nov 2026: the lane's session scorecard
  aiModel: ['ai-model'] as const,   // T-1221: GET /ai/model on the server (hooks/useAiModel.ts)
  aiRounds: ['ai-model-rounds'] as const,   // T-3650: GET /ai/model/rounds on the server (hooks/useAiRounds.ts)
  news: (params: Record<string, string | number | boolean>) => ['news', params] as const,
  drishtiIntel: (days: number) => ['broker', '/api/broker/news/drishti/intelligence', days] as const,   // T-4119
  eventClasses: (days: number) => ['broker', '/api/broker/news/event-classes', days] as const,   // T-3749
  // Trades (owner 8 Nov 2026: its one view is hooks/useTradesView.ts) and Market insight (hooks/useMarketInsight.ts); the
  // positions are a dataset (DATASET keys below)
  personalTrade: (id: string, rev: string) => ['tracker-personal-trades', 'trade', id, rev] as const,   // T-2241: one closed trade's file
  kitePositions: ['broker-kite-positions'] as const,
  contractFacts: ['ideas-contract-facts'] as const,
  insight: (path: string, params: Record<string, string | number | boolean | null> = {}) => ['market-insight', path, params] as const,
  // T-1254: Portfolio (hooks/usePortfolio.ts, useHoldings.ts)
  portfolioKiteConnection: ['portfolio-kite-connection'] as const,
  portfolioKiteHoldings: ['portfolio-kite-holdings'] as const,
  portfolioAtOpen: ['portfolio-at-open'] as const,
  portfolioHoldingsReview: ['portfolio-holdings-review'] as const,   // T-3427: the after-close holding review (ideas)   // T-2959: the holdings at the GIFT NIFTY implied open (trades)
  portfolioMutualFunds: ['portfolio-mutual-funds'] as const,   // T-3584: Kite mutual funds and SIPs per account
  portfolioLivePrices: (symbols: readonly string[]) => ['portfolio-live-prices', symbols] as const,
  // T-3410: every registered Kite account's login (the header's one Kite chip; never a key or token)
  kiteAccounts: ['broker', '/api/broker/kite/accounts'] as const,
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
// [name]; no page keeps a copy of its own). Each read goes through lib/get-json.ts -> the tab's data hub: the leader tab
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
  // T-2592 (target architecture view 03): the tab's ONE /monitor read, shared by the shell's alert rail and the Dashboard
  // (alerts-global/monitor-paths.js monitorPath: the compact view=alerts).
  monitor: {base: 'orchestrator', get path() { return monitorPath(); }, intervalMs: 15_000, offMarketMs: PUSH_SAFETY_MS},
  // T-1510: the session's ideas list (News "mine" reads it; the start-up warm builds it). T-2877 (owner 5 Nov: every idea
  // is listed): every idea of the session, not only the notified ones (an idea kept silent is Being tested on paper)
  deskIdeas: {base: 'orchestrator', path: '/api/ideas/list?mode=live&limit=400&session=latest&carry=true', intervalMs: 60_000},
  // T-1919 / T-3610: the Charts and Market insight stock search: the NSE stocks of market-data's Kite instrument list
  // (GET /api/market/stocks through its allow-list relay; was the broker's ticker scanner universe). No quotes.
  stockList: {base: 'next', path: '/api/market-data/market/stocks', intervalMs: 300_000},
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
  // T-1227: positions every 5 s in session (or, phase unknown, while a position is open), else 15 s;
  // off-market every 15 min (time-awareness G10 #1: was 5 s + 1 s all night with a carried position)
  personalPositions: {base: 'tracker', path: '/api/trades/personal/positions?status=all',
    intervalMs: (data: unknown) => personalPollMs(data as any)},
} as const satisfies Record<string, Dataset>;
export type DatasetName = keyof typeof DATASETS;

const BASES: Record<DatasetBase, () => string> = {orchestrator: ideasBaseUrl, tracker: trackerBaseUrl, server: serverBaseUrl,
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
  return getJson(`${ideasBaseUrl()}${monitorPath(hidden)}`,
    {maxAgeMs: Math.floor((Number(basePeriod('monitor', undefined)) || 0) * SHARE_OF_PERIOD), timeoutMs: 8_000}) as Promise<T>;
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
/** T-3383 (compliance): who this screen is, from the shell's one machine read in the cache (lib/use-shell-status):
 *  'owner' (the owner or, owner 16 Nov 2026, a tester: lib/owner-private.mjs seesOwnerTrades), 'other' (a viewer),
 *  'pending' (asked, not answered yet) or 'none' (no shell asked: a page alone, as in a component test). An unreadable
 *  answer counts as the owner, as useOwnerTradesAccess: the front door still refuses every private read
 *  (middleware.js), so this only saves a viewer's screen the refused calls. */
export function useScreenAccess(): 'owner' | 'other' | 'pending' | 'none' {
  const client = useContext(QueryClientContext);
  const get = () => {
    const state = client?.getQueryState(QUERY_KEYS.shellMachine);
    if (!state) return 'none';
    if (state.status === 'error') return 'owner';
    if (state.data === undefined) return 'pending';
    return seesOwnerTrades((state.data as {access?: string} | null)?.access) ? 'owner' : 'other';
  };
  const subscribe = (l: () => void) => (client ? client.getQueryCache().subscribe(l) : () => {});
  return useSyncExternalStore(subscribe, get, get);
}
/** T-3383: may this screen ask `url`? A private read (a trade idea, AI trade note, sizing or the owner's trades:
 *  lib/owner-private.mjs privateReadRefused) only once the shell said the owner or a tester; every other read always. */
export function useOwnerReadOpen(url: string | undefined): boolean {
  const access = useScreenAccess();
  if (!url || !privateReadRefused(pathOfUrl(url))) return true;
  return access === 'owner' || access === 'none';
}
const pathOfUrl = (url: string) => { try { return new URL(url, 'http://x').pathname; } catch { return url; } };
/** THE hook of a dataset. */
export function useDataset<T = unknown>(name: DatasetName, options: DatasetOptions<T> = {}) {
  const open = useOwnerReadOpen(datasetUrl(name));
  return useQuery(datasetQuery<T>(name, {...options, enabled: (options.enabled ?? true) && open}) as any) as UseQueryResult<T>;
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
