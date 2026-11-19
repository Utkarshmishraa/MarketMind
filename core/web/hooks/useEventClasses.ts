'use client';
// T-3749: News › Insights, what each kind of official filing did to its company's price afterwards (GET
// /api/broker/news/event-classes, the broker relays ai's view). Read on open and when the tab gets focus again, never
// polled: it changes when a filing or a close lands, and each view costs market-data's recorded reads (0 credits, no Kite
// call).
import {useQuery} from '@tanstack/react-query';
import {getEventClasses} from '@/lib/api-client';
import {QUERY_KEYS} from './query-core';

export const EVENT_CLASS_DAYS = 90;

export const eventClassesQueryOptions = (days: number = EVENT_CLASS_DAYS) => ({
  queryKey: QUERY_KEYS.eventClasses(days), queryFn: () => getEventClasses(days),
  staleTime: 60_000, refetchInterval: false as const, refetchOnWindowFocus: true, retry: false,
});

export function useEventClasses(days: number = EVENT_CLASS_DAYS) {
  return useQuery(eventClassesQueryOptions(days));
}
