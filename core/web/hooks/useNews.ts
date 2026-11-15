'use client';
// T-1214: market news (GET /api/news via lib/api-client getMarketNews). One key per endpoint + parameter set, so the
// News page and any News card under AI share one request. A forced refresh is an action (refetch on the page), not a
// key, so it never forks the cache. T-1223: the News page under AI (components/ai/news/NewsBoard) reads through it.
import {useQuery} from '@tanstack/react-query';
import {getMarketNews} from '@/lib/api-client';
import {POLL_DEFAULTS, QUERY_KEYS} from './query-core';

export interface NewsStory {
  id?: string;
  title?: string;
  url?: string;
  source?: string;
  published_at?: string;
  [field: string]: unknown;
}

export interface NewsPageBody {
  items: NewsStory[];
  total?: number;
  page?: {nextOffset?: number; hasMore?: boolean};
  [field: string]: unknown;
}

export interface NewsParams {
  windowHours?: number;
  offset?: number;
  limit?: number;
  /** T-3099: filtered by the server before it cuts the page */
  region?: 'ALL' | 'IN' | 'WORLD';
  linkedOnly?: boolean;
  about?: string;
  /** T-3611 step 8: the AI news store's marks, filtered by the server before it cuts the page */
  category?: string;
  severity?: string;
  officialOnly?: boolean;
  source?: string;
  sector?: string;
}

export const NEWS_POLL_MS = 60_000;

export function newsQuery<T = NewsPageBody>({windowHours = 72, offset = 0, limit = 60, region = 'ALL', linkedOnly = false, about = '',
  category = '', severity = '', officialOnly = false, source = '', sector = ''}: NewsParams = {}, select?: (body: NewsPageBody) => T) {
  const marks = {...(category ? {category} : {}), ...(severity ? {severity} : {}), ...(officialOnly ? {officialOnly} : {}),
    ...(source ? {source} : {}), ...(sector ? {sector} : {})};
  return {
    queryKey: QUERY_KEYS.news({windowHours, offset, limit, ...(region === 'ALL' ? {} : {region}), ...(linkedOnly ? {linkedOnly} : {}), ...(about ? {about} : {}), ...marks}),
    // No signal: an AbortSignal would bypass createReadTransport's dedupe.
    queryFn: () => getMarketNews({windowHours, offset, limit, region, linkedOnly, about, ...marks}) as Promise<NewsPageBody>,
    refetchInterval: NEWS_POLL_MS,
    staleTime: 15_000,
    // like the Dashboard's other reads: a failed read says so at once (the next poll retries), no hidden retry that leaves
    // the KPI and the card "loading" (t1405 found it pending under a paused clock)
    retry: false,
    ...POLL_DEFAULTS,
    select,
  };
}

export function useNews<T = NewsPageBody>(params?: NewsParams, select?: (body: NewsPageBody) => T) {
  return useQuery(newsQuery(params, select));
}
