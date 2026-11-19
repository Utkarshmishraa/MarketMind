'use client';
// T-1227: every read of the Market insight page (components/market-insight), on React Query: one key per endpoint and
// parameter set (QUERY_KEYS.insight), so the screen, its drawers and its tabs share one request per endpoint. All Insight
// reads are GETs through this app's read-only relay (components/market-insight/lib/api.js -> app/api/market-insight);
// the browser never addresses :8004 or a broker (the page's config context is the Orchestrator's config/context read). Nothing here writes, sizes, approves or orders.
//
// Cadence: a poll skips while the tab is hidden; `intervalMs` 0 reads once; off-market every poll slows to the one slow
// cadence (lib/poll-cadence, the shell's session/mode answer; time-awareness G10 #10).
// A failed refresh keeps the last data with the reason (pollState). T-1139 no-flicker: an index price or a strike list
// that comes back empty keeps the last good value of the SAME key (structuralSharing gets only this key's previous data,
// so a value is never carried across symbols); T-1145: a symbol picked (again) starts empty (its own key, gcTime 0), never
// with another symbol's rows or its own old answer.
import {useEffect, useRef} from 'react';
import {useQueries, useQuery} from '@tanstack/react-query';
import {usePollAllowed} from '@/components/market-insight/lib/poll-gate';
import {liveQueryOptions, liveResult} from '@/lib/use-live-query';
import {insightApi as relayApi} from '@/components/market-insight/lib/api';
import {keepLastList} from '@/components/market-insight/model';
import {ideasBaseUrl} from '@/lib/backend-transport';
import {fetchConfigContext} from '@/lib/config-context';
import {QUERY_KEYS} from './query-core';
import {NOT_TRACKED, indexList} from '@/components/market-insight/lib/index-list';

type Params = Record<string, string | number | boolean | null>;
type Keep = (previous: unknown, next: unknown) => unknown;
// lib/api.js is untyped JS (its optional parameters infer as `null`); the relay functions take plain values.
const insightApi = relayApi as unknown as Record<keyof typeof relayApi, (...args: unknown[]) => Promise<unknown>>;

/** The read-only instrument catalogue (lot sizes) from the Orchestrator's contract facts. */
export async function loadInstrumentCatalogue(fetcher: typeof fetch = fetch) {
  const response = await fetcher(`${ideasBaseUrl()}/api/ideas/contract-facts`, {cache: 'no-store'});
  if (!response.ok) throw new Error(`Instrument catalogue HTTP ${response.status}`);
  return response.json();
}

/** The Market insight context of the Orchestrator's config/context answer; throws when that answer carries none. */
export async function insightContext() {
  const body = await fetchConfigContext();
  if (!body?.insight || typeof body.insight !== 'object') throw new Error('Insight context unreadable');
  return body.insight;
}

/** T-1402: the Options page's OI and ATM ±2 cadence; T-4000: every Insight read's default (was 5 s). */
export const OPTIONS_POLL_MS = 15_000;

/** One Insight read. No AbortSignal is passed: the relay reads are small and every key is shared. */
export function insightQuery(path: string, params: Params, load: () => Promise<unknown>, {intervalMs = OPTIONS_POLL_MS, enabled = true, keep}: {intervalMs?: number; enabled?: boolean; keep?: Keep} = {}) {
  const options = liveQueryOptions({
    key: QUERY_KEYS.insight(path, params), queryFn: load, intervalMs, enabled, market: true,   // time-awareness G10 #10
    staleTime: intervalMs > 0 ? 0 : 60_000,
    // T-1145: a key nobody reads is dropped at once, so going back to an index reads it afresh and the ladder says
    // "loading <index>…" over the last drawn rows, instead of showing that index's old answer as if it were current.
    gcTime: 0,
    ...(keep ? {structuralSharing: (previous: unknown, next: unknown) => keep(previous ?? null, next)} : {}),
  });
  // T-4000 (live 17 Nov 2026: NIFTY Next 50 and SENSEX 50 answered 404 "Not tracked for this index" on every poll): an
  // index market-data does not record is a fact, not a failed read; its key is read once and never polled again (a new
  // visit reads it afresh, gcTime 0)
  const period = options.refetchInterval;
  return {...options,
    refetchInterval: typeof period === 'function' ? (query?: {state?: {error?: unknown}}) => (notTracked(query?.state?.error) ? false : period()) : period,
    refetchOnWindowFocus: (query: {state?: {error?: unknown}}) => !notTracked(query?.state?.error)};
}
/** T-4000: an Insight read answered "Not tracked for this index" (market-data records no option data for it). */
export const notTracked = (error: unknown) => Boolean(error) && NOT_TRACKED.test(String((error as {message?: string})?.message || error));

const keepList = (listKey: string): Keep => (previous, next) => keepLastList(previous, next, listKey);
const sym = (s: string) => String(s || 'NIFTY').toUpperCase();

/** The query options per endpoint (the tests drive these through a QueryObserver). */
export const INSIGHT_QUERIES = {
  // T-1208: the Insight context is part of the Orchestrator's one config/context read (the shell's request is reused)
  config: () => ({...insightQuery('context', {}, insightContext, {intervalMs: 300_000})}),
  catalogue: () => ({...insightQuery('contract-facts', {}, () => loadInstrumentCatalogue(), {intervalMs: 300_000}), queryKey: QUERY_KEYS.contractFacts}),
  session: () => insightQuery('market/session', {}, () => insightApi.session(), {intervalMs: 15_000}),
  // T-1402 (T-1394 perf budget "each URL at most once in the first 10 s"; owner 22 Oct "remove repetitive display"): the
  // page no longer reads market/indices (index prices live in the Market panel; Index move reads the shell's one copy)
  // or fyers/status (shown nowhere since T-1141). The 135 KB OI read and the ATM ±2 read poll every 15 s, the same
  // cadence as the shell's index poll in session (was 5 s: three reads of each in the first 10 s, 692 KB measured 22 Oct).
  // T-2322: the Desk's option line and the Dashboard's all-indices card read the same key; a page may switch it off or poll
  // it slower (the Dashboard: once a minute for four indices)
  oi: (s: string, {enabled = true, intervalMs = OPTIONS_POLL_MS}: {enabled?: boolean; intervalMs?: number} = {}) =>
    insightQuery('oi/analytics', {symbol: sym(s)}, () => insightApi.oiAnalytics(s), {enabled, intervalMs, keep: keepList('strike_comparison')}),
  atm: () => insightQuery('signals/atm-signals', {}, () => insightApi.atmSignals(), {intervalMs: OPTIONS_POLL_MS, keep: keepList('data')}),
  // T-1283 (live 24 Oct: the 42 KB chain, smart money and the rule decision read twice in the first 10 s at the 5 s
  // default): the cards' reads follow the OI read's cadence, as T-1402 set it for OI and ATM ±2
  smartMoney: (s: string, enabled = true) => insightQuery('signals/smart-money', {symbol: sym(s)}, () => insightApi.smartMoney(s), {enabled, intervalMs: OPTIONS_POLL_MS}),
  // owner 16 Nov 2026: `expiry` (the big-tables section's picker) reads that expiry's chain; none = the nearest
  chain: (s: string, enabled: boolean, expiry: string | null = null) => insightQuery('market/option-chain', expiry ? {symbol: sym(s), expiry} : {symbol: sym(s)}, () => insightApi.optionChain(s, expiry), {enabled, intervalMs: OPTIONS_POLL_MS, keep: keepList('strikes')}),
  decision: (s: string, enabled: boolean) => insightQuery('signals/decision', {symbol: sym(s)}, () => insightApi.decision(s), {enabled, intervalMs: OPTIONS_POLL_MS}),
  smartOiTrend: (s: string, interval: number, date: string | null, range: string, intervalMs: number) =>
    insightQuery('smart-oi/trend', {symbol: sym(s), interval, date, range}, () => insightApi.smartOiTrend(s, interval, date, range), {intervalMs}),
  smartOiDates: (s: string) => insightQuery('smart-oi/dates', {symbol: sym(s)}, () => insightApi.smartOiDates(s), {intervalMs: 0}),
  priceVsOi: (s: string, strike: number | null, date: string | null, interval: number, intervalMs: number) =>
    insightQuery('price-vs-oi/data', {symbol: sym(s), strike, date, interval}, () => insightApi.priceVsOi(s, strike, date, interval), {intervalMs}),
  priceVsOiDates: (s: string) => insightQuery('price-vs-oi/dates', {symbol: sym(s)}, () => insightApi.priceVsOiDates(s), {intervalMs: 0}),
  buildupDates: (s: string) => insightQuery('buildup-lab/dates', {symbol: sym(s)}, () => insightApi.buildupDates(s), {intervalMs: 0}),
  buildupStrikes: (s: string, range: number, enabled: boolean) =>
    insightQuery('buildup-lab/strikes', {symbol: sym(s), range}, () => insightApi.buildupStrikes(s, range), {intervalMs: 10_000, enabled}),
  buildupTimeline: (s: string, range: number, date: string | null, intervalMs: number, enabled = true) =>
    insightQuery('buildup-lab/timeline', {symbol: sym(s), range, date}, () => insightApi.buildupTimeline(s, range, date), {intervalMs, enabled}),
  activeStrikes: (s: string) => insightQuery('option-chart/active-strikes', {symbol: sym(s)}, () => insightApi.activeStrikes(s)),
  optionCandles: (s: string, strike: number | null, optionType: string) =>
    insightQuery('option-chart/candles', {symbol: sym(s), strike, optionType}, () => insightApi.optionCandles(s, strike, optionType), {enabled: strike != null}),
  confluence: (s: string, range: number) => insightQuery('confluence', {symbol: sym(s), range}, () => insightApi.confluence(s, range)),
};

/** T-4193: the options of a read under a section that is off screen: it keeps its last answer and does not poll. */
export const gatePolling = <T extends object>(options: T, allowed: boolean): T => (allowed ? options
  : {...options, refetchInterval: false, refetchOnWindowFocus: false});

/** One endpoint as the view reads it: {data, error, loading, at, reload}. A switched-off read (drawer closed, no strike,
 * HISTORICAL mode) shows nothing, never a cached answer that is no longer refreshed. */
export function useInsight<T = unknown>(options: ReturnType<typeof insightQuery>) {
  // T-4193: a read under a section that is off screen (components/market-insight/lib/poll-gate) keeps its last answer and
  // does not poll; back in view it reads again at once when that answer is older than one period
  const allowed = usePollAllowed();
  const read = liveResult(useQuery(gatePolling(options, allowed) as any));
  const wasAllowed = useRef(allowed);
  useEffect(() => {
    const returned = allowed && !wasAllowed.current;
    wasAllowed.current = allowed;
    if (returned && options.enabled !== false && (!read.updatedAt || Date.now() - read.updatedAt >= OPTIONS_POLL_MS)) read.refetch();
  }, [allowed]);   // eslint-disable-line react-hooks/exhaustive-deps
  const state = {data: read.data as T | null, error: read.error, loading: !read.data && !read.error,
    at: read.updatedAt, reload: read.refetch};
  return options.enabled === false ? {...state, data: null, error: '', loading: false} : state;
}

/** The screen's own reads: KPIs, OI ladder, cards and the drawers that share them (one request per endpoint). */
export function useMarketInsight({symbol, chainOn, decisionOn, smartMoneyOn = true}: {symbol: string; chainOn: boolean; decisionOn: boolean; smartMoneyOn?: boolean}) {
  return {
    config: useInsight(INSIGHT_QUERIES.config()),
    catalogue: useInsight(INSIGHT_QUERIES.catalogue()),
    session: useInsight(INSIGHT_QUERIES.session()),
    oi: useInsight(INSIGHT_QUERIES.oi(symbol)),
    atm: useInsight(INSIGHT_QUERIES.atm()),
    smartMoney: useInsight(INSIGHT_QUERIES.smartMoney(symbol, smartMoneyOn)),
    chain: useInsight(INSIGHT_QUERIES.chain(symbol, chainOn)),
    decision: useInsight(INSIGHT_QUERIES.decision(symbol, decisionOn)),
  };
}

/** T-996: the Direction by index card's reads: the rule decision of each of the four indices, once a minute (the same
 * key as the page's own decision read, so the picked index is one request). */
export const DIRECTION_POLL_MS = 60_000;
export function useDirectionReads(symbols: readonly string[], enabled: boolean) {
  // owner 16 Nov 2026: the symbols come from the shared index list (its recorded indices), so their count can change
  // once the list is read: one useQueries call, never a hook per symbol
  const results = useQueries({queries: symbols.map(s => insightQuery('signals/decision', {symbol: sym(s)}, () => insightApi.decision(s), {enabled, intervalMs: DIRECTION_POLL_MS}) as any)});
  const reads: Record<string, ReturnType<typeof useInsight>> = {};
  symbols.forEach((s, i) => {
    const read = liveResult(results[i]);
    const state = {data: read.data, error: read.error, loading: !read.data && !read.error, at: read.updatedAt, reload: read.refetch};
    reads[s] = enabled ? state : {...state, data: null, error: '', loading: false};
  });
  return reads;
}

/** Owner 16 Nov 2026: the shared index list (every index the app follows, with its recorded state) from the shell's one
 *  config/context read (the same key, so no second request); null while it is unread. */
export function useIndexList() {
  const q = useQuery({queryKey: QUERY_KEYS.configContext, queryFn: () => fetchConfigContext(), staleTime: 15_000, refetchOnWindowFocus: false, retry: false});
  return indexList(q.data);
}
