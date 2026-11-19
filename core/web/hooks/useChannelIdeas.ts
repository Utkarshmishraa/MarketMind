'use client';
// T-4238: the owner-only channel ideas (GET /api/ideas/channel-ideas) and the day's report row (GET /api/ideas/channel-report). Polled
// gently (the store is local and small); a 403 means this viewer is not the owner: the card then draws nothing.
import {useQuery} from '@tanstack/react-query';
import {ideasBaseUrl} from '@/lib/backend-transport';
import {getJson} from '@/lib/get-json';

export const CHANNEL_IDEAS_KEY = ['orchestrator', '/api/ideas/channel-ideas'] as const;
export const CHANNEL_REPORT_KEY = ['orchestrator', '/api/ideas/channel-report'] as const;
const POLL_MS = 30_000;

export function useChannelIdeas() {
  return useQuery({queryKey: CHANNEL_IDEAS_KEY, retry: false, staleTime: 20_000, refetchInterval: POLL_MS, refetchIntervalInBackground: false,
    queryFn: () => getJson(`${ideasBaseUrl()}/api/ideas/channel-ideas`, {maxAgeMs: 20_000, timeoutMs: 15_000}) as Promise<Record<string, unknown>>});
}

export function useChannelReport(day?: string | null) {
  const query = day ? `?day=${encodeURIComponent(day)}` : '';
  return useQuery({queryKey: [...CHANNEL_REPORT_KEY, day || 'latest'], retry: false, staleTime: 300_000,
    queryFn: () => getJson(`${ideasBaseUrl()}/api/ideas/channel-report${query}`, {maxAgeMs: 300_000, timeoutMs: 15_000}) as Promise<{report?: Record<string, unknown> | null}>});
}
