'use client';
import {useQuery, replaceEqualDeep} from '@tanstack/react-query';
import {getJson} from './get-json';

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
 */

/** One cache entry per read. Fake-clock tests exercise the real query scheduler.
 * @param {LiveQueryOptions} options
 */
export function liveQueryOptions({key, url = undefined, queryFn = undefined, intervalMs = 0, enabled = true, select = undefined,
  structuralSharing = true, gcTime = undefined, staleTime = intervalMs || 60_000}) {
  return {
    queryKey: key, queryFn: queryFn || (() => getJson(url)), enabled, select,
    refetchInterval: intervalMs > 0 ? intervalMs : false,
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

/** @param {LiveQueryOptions} options */
export function useLiveQuery(options) {
  const query = useQuery(liveQueryOptions(options));
  return {data: query.data ?? null, error: query.error?.message || '', updatedAt: query.dataUpdatedAt || null,
    isFetching: query.isFetching, refetch: query.refetch};
}
