'use client';
import {useQuery} from '@tanstack/react-query';
import {getDevelopmentBoard} from '@/lib/api-client';
import {POLL_DEFAULTS, QUERY_KEYS} from './query-core';

export const DEVELOPMENT_BOARD_POLL_MS = 30_000;

export function useDevelopmentBoard() {
  const query = useQuery({
    queryKey: QUERY_KEYS.developmentBoard,
    queryFn: getDevelopmentBoard,
    refetchInterval: DEVELOPMENT_BOARD_POLL_MS,
    staleTime: DEVELOPMENT_BOARD_POLL_MS / 3,
    ...POLL_DEFAULTS,
  });
  return {
    data: query.data ?? null,
    error: query.error ? (query.error as Error)?.message || 'Development board unavailable.' : '',
    loading: query.isLoading,
    refreshing: query.isFetching,
    at: query.dataUpdatedAt || null,
    reload: () => query.refetch(),
  };
}
