'use client';
// T-395 Dashboard data hooks. Every poll pauses while the tab is hidden (zero requests) and refreshes once when it
// becomes visible again. A failed refresh keeps the last values with the reason. No chart endpoint is ever polled here:
// charts open on demand on the Live chart page.
import {useCallback, useEffect, useRef, useState} from 'react';
import {useQuery} from '@tanstack/react-query';
import {orchestratorBaseUrl} from '@/lib/backend-transport';
import {getJson} from '@/lib/get-json';
import {requestMonitor, useMonitorFeed} from '@/components/alerts-global/monitor-feed';
import {getJson as queryGetJson, POLL_DEFAULTS, pollState, QUERY_KEYS} from '@/hooks/query-core';

/** The custom-poll paths this page reads (tests assert none is a chart request). Monitor uses React Query below. */
export const POLL_PATHS = Object.freeze({
  riskBudget: '/api/orchestrator/risk-budget',
  riskDay: '/api/orchestrator/risk-day',
  premarketPlan: '/api/orchestrator/premarket-plan',
  indices: '/api/market/indices',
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
const stagedMs = attempt => STAGED_MS[Math.min(attempt || 0, STAGED_MS.length - 1)];

export function usePoll(load, ms, enabled = true) {
  // loading = no answer yet and no error: the page shows "loading…", never UNAVAILABLE, until the first answer settles
  const [state, setState] = useState({data: null, error: '', at: null});
  const busy = useRef(false);
  const hasData = useRef(false);
  const run = useCallback(async () => {
    if (busy.current) return;
    busy.current = true;
    try { const data = await fetchStaged(load, {hasData: hasData.current}); hasData.current = true; setState({data, error: '', at: Date.now()}); }
    catch (error) { setState(previous => ({...previous, error: error?.message || 'unavailable'})); }
    finally { busy.current = false; }
  }, [load]);
  useEffect(() => {
    if (!enabled) return undefined;
    run();
    const timer = setInterval(() => { if (!document.hidden) run(); }, ms);
    const onVisible = () => { if (!document.hidden) run(); };
    document.addEventListener('visibilitychange', onVisible);
    return () => { clearInterval(timer); document.removeEventListener('visibilitychange', onVisible); };
  }, [run, ms, enabled]);
  return {...state, loading: !state.data && !state.error, reload: run};
}

/** T-1269: the Dashboard keeps the full monitor payload on its own key; the shell reads only view=alerts. */
export const DASHBOARD_MONITOR_PATH = '/api/orchestrator/monitor?mode=live';
export function useMonitor() {
  const query = useQuery({queryKey: QUERY_KEYS.dashboardMonitor,
    queryFn: () => queryGetJson(`${orchestratorBaseUrl()}${DASHBOARD_MONITOR_PATH}`),
    // retry: false like the page's other polls: a failed read says UNAVAILABLE at once, not "loading" through hidden retries
    refetchInterval: 15_000, staleTime: 10_000, retry: false, ...POLL_DEFAULTS});
  return pollState(query, 'Monitor unavailable');
}

/** Acknowledgement state for the CRITICAL alerts (looked up by event id): the shell's poll looks these keys up with its own
 * (model.criticalAlertKeys) and publishes the answer with the payload. */
export function useAcks(keys) {
  const feed = useMonitorFeed();
  const wanted = Boolean((keys || []).length);
  return {data: wanted ? feed.acks : null, error: wanted ? feed.acksError : '', at: feed.at,
    loading: wanted && !feed.acks && !feed.acksError, reload: requestMonitor};
}

/** T-513 (D-02) / T-885: the open risk at the stops, the same GET /risk-day the desk and Personal trades read. */
export function useRiskDay() {
  const load = useCallback(attempt => getJson(`${orchestratorBaseUrl()}${POLL_PATHS.riskDay}`, stagedMs(attempt)), []);
  return usePoll(load, 60_000);
}

export function usePremarketPlan(enabled) {
  const load = useCallback(() => getJson(`${orchestratorBaseUrl()}${POLL_PATHS.premarketPlan}`, 12_000), []);
  return usePoll(load, 300_000, enabled);
}

