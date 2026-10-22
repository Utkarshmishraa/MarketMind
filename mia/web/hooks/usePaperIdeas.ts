'use client';
import {useQuery} from '@tanstack/react-query';
import {orchestratorBaseUrl} from '@/lib/backend-transport';
import {getJson, POLL_DEFAULTS} from './query-core';

const IDEAS_PATH = '/api/orchestrator/ideas?mode=live&limit=400&notified_only=';
const TOP_PATH = '/api/orchestrator/ideas/top?n=10';
const profilesPath = (symbols: string) => `/api/orchestrator/ideas/stock-profiles?symbols=${encodeURIComponent(symbols)}`;

/** Recorded rule ideas shown on Paper Ledger; the Desk Review uses this same read endpoint. */
export function usePaperIdeas({untracked = false} = {}) {
  const path = `${IDEAS_PATH}${!untracked}`;
  return useQuery({
    queryKey: ['orchestrator', path],
    queryFn: () => getJson(`${orchestratorBaseUrl()}${path}`),
    staleTime: 15_000,
    refetchInterval: 60_000,
    ...POLL_DEFAULTS,
  });
}

export function usePaperIdeaTop() {
  return useQuery({queryKey: ['orchestrator', TOP_PATH], queryFn: () => getJson(`${orchestratorBaseUrl()}${TOP_PATH}`),
    staleTime: 15_000, refetchInterval: 60_000, ...POLL_DEFAULTS});
}

export function usePaperStockProfiles(symbols: string[]) {
  const list = [...new Set((symbols || []).map(symbol => String(symbol || '').toUpperCase()).filter(Boolean))].sort();
  const path = profilesPath(list.join(','));
  return useQuery({queryKey: ['orchestrator', path], queryFn: () => getJson(`${orchestratorBaseUrl()}${path}`),
    enabled: list.length > 0, staleTime: 60_000, refetchInterval: 120_000, ...POLL_DEFAULTS});
}
