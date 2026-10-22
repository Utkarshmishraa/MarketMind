'use client';
import {useQuery, replaceEqualDeep} from '@tanstack/react-query';
import {getJson} from './get-json';

/** One cache entry per read. Exported options let fake-clock tests exercise the real query scheduler. */
export function liveQueryOptions({key, url, queryFn, intervalMs = 0, enabled = true, select,
  structuralSharing = true, gcTime, staleTime = intervalMs || 60_000}) {
  return {
    queryKey: key, queryFn: queryFn || (() => getJson(url)), enabled, select,
    refetchInterval: intervalMs > 0 ? intervalMs : false,
    refetchIntervalInBackground: false, refetchOnWindowFocus: true,
    retry: false, staleTime,
    // Custom retention (e.g. Insight's empty strike list) still shares unchanged JSON recursively.
    structuralSharing: typeof structuralSharing === 'function'
      ? (previous, next) => replaceEqualDeep(previous, structuralSharing(previous, next)) : structuralSharing,
    // Retain only the SAME key: switching a symbol must never show another symbol's data.
    placeholderData: (previous, query) => JSON.stringify(query?.queryKey) === JSON.stringify(key) ? previous : undefined,
    ...(gcTime === undefined ? {} : {gcTime}),
  };
}

export function useLiveQuery(options) {
  const query = useQuery(liveQueryOptions(options));
  return {data: query.data ?? null, error: query.error?.message || '', updatedAt: query.dataUpdatedAt || null,
    isFetching: query.isFetching, refetch: query.refetch};
}
