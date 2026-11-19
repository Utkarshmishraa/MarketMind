'use client';
// T-3765: the opportunity board's one read (GET /api/ideas/opportunities), shared by the Ideas section and Home's line (one cache
// entry; the scanner changes once per 5-minute close, so a minute is the poll). Owner and tester screens only (front door).
import {useLiveQuery} from '@/lib/use-live-query';
import {ideasBaseUrl} from '@/lib/backend-transport';
import {OPPORTUNITIES_PATH} from './opportunities-model';

export function useOpportunities(on = true) {
  return useLiveQuery({key: ['ideas', OPPORTUNITIES_PATH], url: `${ideasBaseUrl()}${OPPORTUNITIES_PATH}`, intervalMs: 60_000, market: true, enabled: on});
}
