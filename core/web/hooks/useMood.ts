'use client';
// T-3747: the market mood reads (GET /api/ideas/mood*, ideas service, owner only). Information only: a page shows it as
// a labelled read with its parts and record; nothing on the page acts on it. One batched read per page (review 17 Nov:
// one request per row or card filled the browser's connection pool): every index from /mood/indices, every stock of a
// page from one /mood/stocks read; a short timeout so a slow mood never holds a socket the page's own polls need.
import {useQuery} from '@tanstack/react-query';
import {ideasBaseUrl} from '@/lib/backend-transport';
import {getJson} from '@/lib/get-json';
import {isIndex} from '@/lib/indices.js';
import {sessionPeriod} from '@/lib/poll-cadence';

const POLL_MS = 60_000;     // the server keeps one read per underlying per minute in session (config/mood.yaml serve)
const TIMEOUT_MS = 6_000;   // the server answers within its upstream deadlines; past this the chip says not available

// T-4004 (live 17 Nov, first open of Charts: 'Market mood: not available' beside the Option chain's 'Strongly bullish', fine a
// minute later): the first read of a cold mood can run past TIMEOUT_MS; one quick second read before the card says it could not be read
export const MOOD_READ_RETRIES = 1;
// T-4147 (19 Nov triage: the mood polled every 60 s off-market, nothing it reads can change): the one session-aware period
// (lib/poll-cadence sessionPeriod: the poll's own in session or unknown, the slow off-market cadence otherwise)
export const moodPollMs = (): number => sessionPeriod(POLL_MS) as number;
export const MOOD_OPTIONS = {retry: MOOD_READ_RETRIES, retryDelay: 1_500, staleTime: 50_000, refetchInterval: moodPollMs, refetchIntervalInBackground: false} as const;
const read = (path: string) => getJson<any>(`${ideasBaseUrl()}${path}`, {maxAgeMs: 50_000, timeoutMs: TIMEOUT_MS});
const clean = (symbols: readonly string[]) =>
  [...new Set(symbols.map(s => String(s || '').trim().toUpperCase()).filter(Boolean))].sort();

export const MOOD_INDICES_KEY = ['orchestrator', '/api/ideas/mood/indices'] as const;
export const moodStocksKey = (list: readonly string[]) => ['orchestrator', '/api/ideas/mood/stocks', list.join(',')] as const;

/** Every index's mood in one read (Home's index cards, the Option chain header, index rows). */
export function useMoodIndices(enabled = true) {
  return useQuery({queryKey: MOOD_INDICES_KEY, enabled, ...MOOD_OPTIONS, queryFn: () => read('/api/ideas/mood/indices')});
}

/** The moods of a page's stocks in one read (F&O stocks only; the server drops any other name). */
export function useMoodStocks(symbols: readonly string[]) {
  const list = clean(symbols);
  return useQuery({queryKey: moodStocksKey(list), enabled: list.length > 0, ...MOOD_OPTIONS,
    queryFn: () => read(`/api/ideas/mood/stocks?symbols=${encodeURIComponent(list.join(','))}`)});
}

/** {symbol: mood} of a page's underlyings, from at most two batched reads; `failed` when a needed read failed. */
export function useMoodMap(symbols: readonly string[]) {
  const list = clean(symbols);
  const stocks = list.filter(s => !isIndex(s));
  const idx = useMoodIndices(list.some(s => isIndex(s)));
  const st = useMoodStocks(stocks);
  const map: Record<string, any> = {};
  for (const m of [...(idx.data?.items || []), ...(st.data?.items || [])]) if (m?.symbol) map[m.symbol] = m;
  return {map, failed: Boolean(idx.error || st.error), loading: Boolean(idx.isLoading || st.isLoading)};
}

/** The News › Insights model; the owner's watch and position names are read on the server, never sent from here. */
export function useMoodInsights() {
  return useQuery({queryKey: ['orchestrator', '/api/ideas/mood/insights'], ...MOOD_OPTIONS,
    queryFn: () => getJson<any>(`${ideasBaseUrl()}/api/ideas/mood/insights`, {maxAgeMs: 50_000, timeoutMs: 20_000})});
}
