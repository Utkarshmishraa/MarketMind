'use client';
// T-3747: the market mood reads (GET /api/ideas/mood*, ideas service). Information only: a page shows it as a labelled
// read with its parts and record, and nothing on the page acts on it (never a gate, a size or a hidden idea).
import {useQuery} from '@tanstack/react-query';
import {ideasBaseUrl} from '@/lib/backend-transport';
import {getJson} from '@/lib/get-json';

const POLL_MS = 60_000;   // the server keeps one read per underlying per minute in session (config/mood.yaml serve)

const opts = {retry: false, staleTime: 50_000, refetchInterval: POLL_MS, refetchIntervalInBackground: false} as const;

export function useMood(symbol: string | null | undefined) {
  const sym = String(symbol || '').trim().toUpperCase();
  return useQuery({queryKey: ['orchestrator', '/api/ideas/mood', sym], enabled: Boolean(sym), ...opts,
    queryFn: () => getJson<any>(`${ideasBaseUrl()}/api/ideas/mood?symbol=${encodeURIComponent(sym)}`, {maxAgeMs: 50_000})});
}

export function useMoodStocks(symbols: readonly string[]) {
  const list = [...new Set(symbols.map(s => String(s || '').trim().toUpperCase()).filter(Boolean))].sort();
  return useQuery({queryKey: ['orchestrator', '/api/ideas/mood/stocks', list.join(',')], enabled: list.length > 0, ...opts,
    queryFn: () => getJson<any>(`${ideasBaseUrl()}/api/ideas/mood/stocks?symbols=${encodeURIComponent(list.join(','))}`, {maxAgeMs: 50_000})});
}

export function useMoodInsights(symbols: readonly string[]) {
  const list = [...new Set(symbols.map(s => String(s || '').trim().toUpperCase()).filter(Boolean))].sort();
  return useQuery({queryKey: ['orchestrator', '/api/ideas/mood/insights', list.join(',')], ...opts,
    queryFn: () => getJson<any>(`${ideasBaseUrl()}/api/ideas/mood/insights?symbols=${encodeURIComponent(list.join(','))}`, {maxAgeMs: 50_000})});
}
