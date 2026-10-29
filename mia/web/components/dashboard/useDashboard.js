'use client';
// T-395 Dashboard data hooks. Every poll pauses while the tab is hidden (zero requests) and refreshes once when it
// becomes visible again. A failed refresh keeps the last values with the reason. No chart endpoint is ever polled here:
// charts open on demand on the Live chart page.
import {liveResult} from '@/lib/use-live-query';
import {useDataset} from '@/hooks/query-core';

/** The custom-poll paths this page reads (tests assert none is a chart request). The monitor and the premarket plan are
 * query-core datasets (monitorDashboard, premarketPlan: one read per browser). T-1402: the
 * index answer is the shell's one read (hooks/useMarketIndices), open risk lives in the Market panel, CRITICAL alerts in the
 * Alert box: the page reads none of them itself. */
export const POLL_PATHS = Object.freeze({
  companyQuotes: '/api/broker/kite/dashboard/quotes',
  members: '/api/broker/kite/dashboard/members',
  catalogue: '/api/broker/kite/dashboard/indices',
});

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

/** T-2128: the Dashboard reads view=dashboard (the monitorDashboard dataset: only the fields it shows); the shell reads view=alerts. */
export function useMonitor() {
  const query = liveResult(useDataset('monitorDashboard'));
  return {...query, at: query.updatedAt, loading: !query.data && !query.error, reload: query.refetch};
}

export function usePremarketPlan(enabled) {
  const read = liveResult(useDataset('premarketPlan', {enabled}));
  return {...read, at: read.updatedAt, loading: !read.data && !read.error, reload: read.refetch};
}

