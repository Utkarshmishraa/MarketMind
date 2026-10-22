'use client';
// T-394.2: ONE shared status hook for the App shell strip. It reads, every 15 s while the tab is
// visible (paused while hidden, re-read at once when the tab becomes visible again):
//   - the Orchestrator session mode (exchange calendar)        GET /api/orchestrator/session/mode
//   - the Kite connection (booleans only)                      GET /api/broker/kite/status
//   - the market data source selection                         GET /api/data-sources
//   - the index quote timestamps (for the quote age)           GET /api/market/indices (Orchestrator relay)
//   - the mode (SHADOW, forwarding) every 4th poll             GET /api/orchestrator/settings-overview
//   - this server's read-only flag and mia/config              GET /api/shell/context (on start and on visibility)
// Read-only: every call is a GET. Nothing secret is kept: the Kite body is reduced to four booleans.
import {useCallback, useEffect, useRef, useState} from 'react';
import {backendFetch} from './api-client';
import {serverBaseUrl, orchestratorBaseUrl} from './backend-transport';
import {fetchDataSources} from './data-sources';
import {loadSettingsOverview} from './settings-overview';
import {useMiaRefresh} from './mia-refresh';
import {useQuery} from '@tanstack/react-query';
import {QUERY_KEYS} from '@/hooks/query-core';
import {useMarketIndices} from '@/hooks/useMarketIndices';
import {useOpsBoard} from '@/hooks/useOpsBoard';

export const SHELL_POLL_MS = 15000;
export const MODE_EVERY = 4;   // the mode is re-read every 4th poll (once a minute)
const routePath = (path = '') => String(path).split('?')[0];
export const needsSettingsOverview = (path = '') => {
  const route = routePath(path);
  return route === '/system' || route.startsWith('/system/') || route === '/settings' || route.startsWith('/settings/');
};
export const shellIndicesPollMs = (path = '') => {
  const route = routePath(path);
  return route === '/dashboard' || needsSettingsOverview(route) ? 0 : SHELL_POLL_MS;
};

async function getJson(url, ms = 6000, fetcher = backendFetch) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), ms);
  try {
    const response = await fetcher(url, {cache: 'no-store', signal: controller.signal});
    if (!response.ok) return null;
    return await response.json().catch(() => null);
  } catch { return null; } finally { clearTimeout(timer); }
}

/** The session-mode body, or null (unreachable / malformed: the strip then reads UNVERIFIED). */
export async function fetchSessionMode(fetcher) {
  const body = await getJson(`${orchestratorBaseUrl()}/api/orchestrator/session/mode`, 4000, fetcher);
  return body && typeof body.mode === 'string' ? body : null;
}

/** Only the four booleans the strip needs; the rest of the body (key hint etc.) is dropped. null when unreadable. */
export function kiteBooleans(body) {
  if (!body || typeof body.connected !== 'boolean') return null;
  return {connected: body.connected, hasCredentials: Boolean(body.hasCredentials), tokenExpired: Boolean(body.tokenExpired),
    tokenUnverified: Boolean(body.tokenUnverified),
    // T-839: when the Kite login was saved (a time, never a credential)
    connectedSince: typeof body.connectedSince === 'string' && Number.isFinite(Date.parse(body.connectedSince)) ? body.connectedSince : null};
}

export async function fetchKite(fetcher) {
  return kiteBooleans(await getJson('/api/broker/kite/status', 6000, fetcher));
}

export async function fetchSelection() {
  try { const body = await fetchDataSources(); return body && typeof body === 'object' ? body.selection || null : null; }
  catch { return null; }
}

export async function fetchOverview() {
  try { return await loadSettingsOverview(); } catch { return null; }
}

/** T-1141: the Kite stream (WS) as the signal engine reports it, via this server's /api/shell/stream. */
export async function fetchStream(fetcher) {
  return getJson('/api/shell/stream', 4000, fetcher);
}

/** T-1141: today's readiness checks (one 'System n/m' line in the footer; the Dashboard no longer repeats it). */
export async function fetchToday(fetcher) {
  return getJson(`${serverBaseUrl()}/session/today`, 6000, fetcher);
}

export async function fetchShellContext(fetcher) {
  return getJson('/api/shell/context', 6000, fetcher);
}

/**
 * The polling rule, without React (unit-tested): load once on start; then every `intervalMs` but only while
 * `doc.hidden` is false; and once at once when the tab becomes visible again. stop() removes everything.
 */
export function createStatusPoller({load, intervalMs = SHELL_POLL_MS, doc, timers = globalThis}) {
  let timer = null;
  const tick = () => { if (!doc?.hidden) load('poll'); };
  const onVisibility = () => { if (!doc?.hidden) load('visible'); };
  return {
    start() {
      load('start');
      timer = timers.setInterval(tick, intervalMs);
      doc?.addEventListener?.('visibilitychange', onVisibility);
    },
    stop() {
      if (timer !== null) timers.clearInterval(timer);
      timer = null;
      doc?.removeEventListener?.('visibilitychange', onVisibility);
    },
  };
}

const EMPTY = {session: undefined, sessionAt: null, kite: undefined, selection: null, stamps: null, overview: undefined,
  context: undefined, stream: undefined, today: undefined, at: null};

/** The strip's one status source. `fetchers` is for tests. */
export function useShellStatus(fetchers = null, path = '') {
  const includeOverview = needsSettingsOverview(path);
  const contextQuery = useQuery({queryKey: QUERY_KEYS.shellContext,
    queryFn: () => fetchers?.fetchShellContext ? fetchers.fetchShellContext() : fetchShellContext(),
    staleTime: 15_000, refetchOnWindowFocus: false, retry: false});
  const overviewQuery = useQuery({queryKey: QUERY_KEYS.settingsOverview,
    queryFn: () => fetchers?.fetchOverview ? fetchers.fetchOverview() : fetchOverview(),
    enabled: includeOverview, staleTime: 15_000, refetchOnWindowFocus: false, retry: false});
  const indicesQuery = useMarketIndices(shellIndicesPollMs(path));
  const operationsQuery = useOpsBoard();
  const [state, setState] = useState(EMPTY);
  const [busy, setBusy] = useState(false);
  const count = useRef(0);
  const f = {fetchStream, fetchToday, ...(fetchers || {fetchSessionMode, fetchKite, fetchSelection})};

  const load = useCallback(async (why = 'poll') => {
    const n = count.current++;
    const withMode = n % MODE_EVERY === 0 || why === 'refresh';
    if (why === 'visible') contextQuery.refetch();
    const [session, kite, selection, stream, today] = await Promise.all([
      f.fetchSessionMode(), f.fetchKite(), f.fetchSelection(), f.fetchStream(),
      withMode ? f.fetchToday() : Promise.resolve(undefined),   // readiness changes slowly: once a minute
    ]);
    const at = Date.now();
    setState((prev) => ({
      session, sessionAt: at, kite, selection,
      stream: stream ?? prev.stream ?? null,
      today: today === undefined ? prev.today : today,
      at,
    }));
  }, []);

  useEffect(() => {
    const poller = createStatusPoller({load, doc: document, timers: window});
    poller.start();
    return () => poller.stop();
  }, [load]);

  // Re-read right after the server's next boundary (opens_in / closes_in), so the phase does not lag a poll.
  useEffect(() => {
    const s = state.session;
    const secs = [s?.opens_in_seconds, s?.closes_in_seconds].filter((v) => Number.isFinite(v) && v >= 0);
    if (!secs.length) return undefined;
    const ms = (Math.min(...secs) + 1) * 1000;
    if (ms > SHELL_POLL_MS) return undefined;   // the regular poll arrives first
    const timer = setTimeout(() => { if (!document.hidden) load('boundary'); }, ms);
    return () => clearTimeout(timer);
  }, [state.session, load]);

  useMiaRefresh(async () => {
    setBusy(true);
    try { await load('refresh'); } finally { setBusy(false); }
  });

  const indices = indicesQuery.data;
  const stamps = indices && indices.status !== 'UNAVAILABLE' && Array.isArray(indices.indices)
    ? indices.indices.map((row) => row?.timestamp).filter(Boolean) : null;
  return {...state, stamps, context: contextQuery.data, overview: overviewQuery.data,
    // A failed board read says so at once, also while React Query waits to retry it (the footer never sits on "System …"
    // through the retry delay, and a frozen test clock cannot keep it there).
    operations: operationsQuery.data, operationsPending: operationsQuery.isPending && !operationsQuery.failureCount,
    operationsError: operationsQuery.isError || operationsQuery.failureCount > 0,
    overviewNotRequested: !includeOverview, busy, reload: () => load('refresh')};
}
