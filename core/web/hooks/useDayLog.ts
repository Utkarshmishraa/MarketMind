// T-3477 (owner 13 Nov 2026: "i want entire day log to stay so i can check them as and when i am free"): System › Logs ›
// Whole day, GET /api/ideas/operations/logs/day (core/ideas/operations_logs.py day_read over the host watchdog's copy of
// every container's docker log). Owner only at the front door. The newest page refreshes every 30 s while the tab is
// visible; an older page (`before`) does not change, so it is not polled.
import {useQuery} from '@tanstack/react-query';
import {orchestratorBaseUrl} from '@/lib/backend-transport';
import {getJson} from '@/lib/get-json';
import {dayLogQueryString} from '@/components/logs/logs-model.js';
import {POLL_DEFAULTS} from './query-core';
export interface DayLogFilters { day?: string; service?: string; hour?: string; before?: number | null; q?: string; limit?: number }

export const DAY_LOG_PATH = '/api/ideas/operations/logs/day';
export const DAY_LOG_POLL_MS = 30_000;

export function useDayLog(filters: DayLogFilters) {
  const query = dayLogQueryString(filters);
  const newest = filters.before == null;
  return useQuery({
    queryKey: ['orchestrator', DAY_LOG_PATH, query],
    queryFn: () => getJson<any>(`${orchestratorBaseUrl()}${DAY_LOG_PATH}?${query}`, {maxAgeMs: DAY_LOG_POLL_MS * 0.8}),
    refetchInterval: newest ? DAY_LOG_POLL_MS : false,
    staleTime: 20_000,
    placeholderData: (previous: any) => previous,   // the old lines stay while another hour loads
    retry: false,
    ...POLL_DEFAULTS,
  });
}
