// @ts-nocheck T-4123: JSDoc backlog of tsconfig.checkjs.json; delete this line once the file checks clean
'use client';
import {useQuery, replaceEqualDeep} from '@tanstack/react-query';
import {getJson} from './get-json';
import {canonicalKey, pollPeriod} from './data-hub';
import {sessionPeriod} from './poll-cadence';
import {useOwnerReadOpen} from '@/hooks/query-core';

/**
 * @typedef {Object} LiveQueryOptions
 * @property {readonly unknown[]} key
 * @property {string} [url]
 * @property {(context: any) => Promise<any>} [queryFn]
 * @property {number} [intervalMs]
 * @property {boolean} [enabled]
 * @property {(data: any) => any} [select]
 * @property {boolean | ((previous: any, next: any) => any)} [structuralSharing]
 * @property {number} [gcTime]
 * @property {number} [staleTime]
 * @property {boolean} [market] a market read: off-market it polls at the one slow cadence (lib/poll-cadence)
 */

/** One cache entry per read. Fake-clock tests exercise the real query scheduler. A `url` read is shared by every tab of
 * the browser (lib/get-json: an answer within 80 % of the period is reused; one leader tab fetches) and its change events
 * re-read it (meta.hub, hooks/query-core useDataHubBridge).
 * @param {LiveQueryOptions} options
 */
export function liveQueryOptions({key, url = undefined, queryFn = undefined, intervalMs = 0, enabled = true, select = undefined,
  structuralSharing = true, gcTime = undefined, staleTime = intervalMs || 60_000, market = false}) {
  const period = () => { const ms = url ? pollPeriod(url, intervalMs) : intervalMs; return market ? sessionPeriod(ms) : ms; };
  return {
    queryKey: key, queryFn: queryFn || (() => getJson(url, {maxAgeMs: Math.floor(intervalMs * 0.8)})), enabled, select,
    ...(url && !queryFn ? {meta: {hub: canonicalKey(url)}} : {}),
    // push first: an event-covered url polls at the safety interval while the stream is open; a market read slows off-market
    refetchInterval: intervalMs > 0 ? period : false,
    refetchIntervalInBackground: false, refetchOnWindowFocus: true,
    retry: false, staleTime,
    // Custom retention (e.g. Insight's empty strike list) still shares unchanged JSON recursively.
    structuralSharing: typeof structuralSharing === 'function'
      ? (previous, next) => replaceEqualDeep(previous, structuralSharing(previous, next)) : structuralSharing,
    // Keep active reads only. An evicted gcTime:0 query must not be resurrected when returning to its symbol
    // after a different symbol failed: QueryObserver still remembers its last successful query in that case.
    placeholderData: (previous, query) => query?.isActive() && JSON.stringify(query.queryKey) === JSON.stringify(key) ? previous : undefined,
    ...(gcTime === undefined ? {} : {gcTime}),
  };
}

/** The read shape pages take from one query: last good data (null before), the failure in words, its time, a reload. */
export function liveResult(query) {
  return {data: query.data ?? null, error: query.error?.message || '', updatedAt: query.dataUpdatedAt || null,
    isFetching: query.isFetching, refetch: query.refetch};
}

/** @param {LiveQueryOptions} options */
export function useLiveQuery(options) {
  // T-3383: a private url (a trade idea, AI note, sizing, the owner's trades) is asked only on the owner's or a tester's screen
  const open = useOwnerReadOpen(options.url);
  return liveResult(useQuery(liveQueryOptions({...options, enabled: (options.enabled ?? true) && open})));
}
