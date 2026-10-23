'use client';
// T-395 Dashboard data hooks. Every poll pauses while the tab is hidden (zero requests) and refreshes once when it
// becomes visible again. A failed refresh keeps the last values with the reason. No chart endpoint is ever polled here:
// charts open on demand on the Live chart page.
import {useEffect, useState} from 'react';
import {useLiveQuery} from '@/lib/use-live-query';
import {orchestratorBaseUrl} from '@/lib/backend-transport';
import {getJson} from '@/lib/get-json';
import {DASHBOARD_MONITOR_PATH} from '@/components/alerts-global/model';
import {getJson as queryGetJson} from '@/hooks/query-core';

/** The custom-poll paths this page reads (tests assert none is a chart request). Monitor uses React Query below. T-1402: the
 * index answer is the shell's one read (hooks/useMarketIndices), open risk lives in the Market panel, CRITICAL alerts in the
 * Alert box: the page reads none of them itself. */
export const POLL_PATHS = Object.freeze({
  premarketPlan: '/api/orchestrator/premarket-plan',
  companyQuotes: '/api/broker/kite/dashboard/quotes',
  members: '/api/broker/kite/dashboard/members',
  catalogue: '/api/broker/kite/dashboard/indices',
});

/** A 1 s clock for counting data ages up between polls; it stops while the tab is hidden. */
export function useNow(ms = 1000) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const tick = () => { if (!document.hidden) setNow(Date.now()); };
    const timer = setInterval(tick, ms);
    document.addEventListener('visibilitychange', tick);
    return () => { clearInterval(timer); document.removeEventListener('visibilitychange', tick); };
  }, [ms]);
  return now;
}

/**
 * T-547: the timeout is staged. `load(attempt)` gets the attempt number so a caller can give each try a longer timeout
 * (STAGED_MS). A timeout before the first answer is a slow call, not a failure: it is retried and the page keeps
 * showing "loading…". Any other error (HTTP status, unreachable), or a timeout on the last stage, is returned at once.
 * Once data has arrived, a timeout is reported like any error (the last values stay, with the reason).
 */
export const STAGED_MS = Object.freeze([8_000, 20_000, 40_000]);
export async function fetchStaged(load, {hasData = false, stages = STAGED_MS.length} = {}) {
  for (let attempt = 0; ; attempt += 1) {
    try { return await load(attempt); }
    catch (error) {
      const message = error?.message || 'unavailable';
      if (message === 'timed out' && !hasData && attempt < stages - 1) continue;
      throw new Error(message);
    }
  }
}

/** T-1269: the Dashboard keeps the full monitor payload on its own key; the shell reads only view=alerts. */
export function useMonitor() {
  const query = useLiveQuery({key: ['orchestrator', DASHBOARD_MONITOR_PATH],
    queryFn: () => queryGetJson(`${orchestratorBaseUrl()}${DASHBOARD_MONITOR_PATH}`),
    // retry: false like the page's other polls: a failed read says UNAVAILABLE at once, not "loading" through hidden retries
    intervalMs: 15_000, staleTime: 10_000});
  return {...query, at: query.updatedAt, loading: !query.data && !query.error, reload: query.refetch};
}

export function usePremarketPlan(enabled) {
  const read = useLiveQuery({key: ['orchestrator', POLL_PATHS.premarketPlan], intervalMs: 300_000, enabled,
    queryFn: () => getJson(`${orchestratorBaseUrl()}${POLL_PATHS.premarketPlan}`, 12_000)});
  return {...read, at: read.updatedAt, loading: !read.data && !read.error, reload: read.refetch};
}

