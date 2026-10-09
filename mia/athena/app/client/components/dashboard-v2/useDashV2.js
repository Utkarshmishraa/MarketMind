'use client';
// T-395 Dashboard v2 data hooks. Every poll pauses while the tab is hidden (zero requests) and refreshes once when it
// becomes visible again. A failed refresh keeps the last values with the reason. No chart endpoint is ever polled here:
// charts open on demand on the Live chart page.
import {useCallback, useEffect, useRef, useState} from 'react';
import {getSessionToday} from '@/lib/api-client';
import {orchestratorBaseUrl} from '@/lib/backend-transport';

/** The paths this page polls (tests assert none is a chart request). */
export const POLL_PATHS = Object.freeze({
  monitor: '/api/orchestrator/monitor',
  acks: '/api/orchestrator/alerts/acks',
  riskBudget: '/api/orchestrator/risk-budget',
  riskDay: '/api/orchestrator/risk-day',
  premarketPlan: '/api/orchestrator/premarket-plan',
  sessionToday: '/session/today (Athena)',
  indices: '/api/market/indices',
  companyQuotes: '/api/broker/kite/dashboard/quotes',
  members: '/api/broker/kite/dashboard/members',
  catalogue: '/api/broker/kite/dashboard/indices',
});

async function getJson(url, ms = 8000) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), ms);
  try {
    const response = await fetch(url, {cache: 'no-store', signal: controller.signal});
    const body = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(body?.detail ? String(body.detail) : `HTTP ${response.status}`);
    return body;
  } catch (error) {
    throw new Error(error?.name === 'AbortError' ? 'timed out' : error?.message || 'unreachable');
  } finally { clearTimeout(timer); }
}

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

export function useMonitor() {
  const load = useCallback(attempt => getJson(`${orchestratorBaseUrl()}${POLL_PATHS.monitor}`, stagedMs(attempt)), []);
  return usePoll(load, 60_000);
}

/** Acknowledgement state for the CRITICAL alerts only (looked up by event id). */
export function useAcks(keys) {
  const joined = (keys || []).join(',');
  const load = useCallback(attempt => getJson(`${orchestratorBaseUrl()}${POLL_PATHS.acks}?keys=${encodeURIComponent(joined)}`, stagedMs(attempt)), [joined]);
  return usePoll(load, 60_000, Boolean(joined));
}

export function useRiskBudget() {
  const load = useCallback(attempt => getJson(`${orchestratorBaseUrl()}${POLL_PATHS.riskBudget}`, stagedMs(attempt)), []);
  return usePoll(load, 60_000);
}

/** T-513 (D-02): the daily budget used, the same GET /risk-day the desk and Personal trades read. */
export function useRiskDay() {
  const load = useCallback(attempt => getJson(`${orchestratorBaseUrl()}${POLL_PATHS.riskDay}`, stagedMs(attempt)), []);
  return usePoll(load, 60_000);
}

export function usePremarketPlan(enabled) {
  const load = useCallback(() => getJson(`${orchestratorBaseUrl()}${POLL_PATHS.premarketPlan}`, 12_000), []);
  return usePoll(load, 300_000, enabled);
}

export function useSessionToday() {
  const load = useCallback(() => getSessionToday(), []);
  return usePoll(load, 300_000);
}
