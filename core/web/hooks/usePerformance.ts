'use client';

import {useQuery} from '@tanstack/react-query';
import {fetchPerformance, fetchResearchSummary} from '@/components/paper-ledger/performance-model';
import {POLL_DEFAULTS} from '@/hooks/query-core';

// T-2642: the performance matrix and the research summary change once per night (the after-close job), so a slow poll
const SLOW = {staleTime: 60_000, refetchInterval: 300_000} as const;

export const usePerformance = () => useQuery({queryKey: ['orchestrator', '/api/ideas/performance'],
  queryFn: () => fetchPerformance(fetch), ...SLOW, ...POLL_DEFAULTS});

export const useResearchSummary = (kind: 'daily' | 'weekly') => useQuery({
  queryKey: ['orchestrator', '/api/ideas/performance/summary', kind],
  queryFn: () => fetchResearchSummary(fetch, kind), ...SLOW, ...POLL_DEFAULTS});
