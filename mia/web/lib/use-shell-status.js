'use client';
// T-394.2: ONE shared status hook for the App shell strip. It reads, every 15 s while the tab is
// visible (paused while hidden, re-read at once when the tab becomes visible again):
//   - the Orchestrator session mode (exchange calendar)        GET /api/orchestrator/session/mode
//   - the Kite connection (booleans only)                      GET /broker/kite/status (query cache entry shared with System)
//   - the market data source selection                         GET /api/data-sources
//   - the index prices for the Market panel, the ONE poll of the app GET /api/market/indices (Orchestrator relay)
//   - the mode (SHADOW, forwarding) every 4th poll             GET /api/orchestrator/settings-overview
//   - this server's read-only flag and mia/config              GET /api/shell/context (on start and on visibility)
// Read-only: every call is a GET. Nothing secret is kept: the Kite body is reduced to four booleans.
import {useCallback, useEffect, useRef, useState} from 'react';
import {backendFetch} from './api-client';
import {serverBaseUrl, orchestratorBaseUrl} from './backend-transport';
import {fetchDataSources} from './data-sources';
import {loadSettingsOverview} from './settings-overview';
import {useMiaRefresh} from './mia-refresh';
import {quoteStaleLimit} from './ui-core/age.js';
import {useQuery, useQueryClient} from '@tanstack/react-query';
import {kiteStatusQuery} from '@/hooks/useSystem';
import {QUERY_KEYS} from '@/hooks/query-core';
import {useMarketIndices} from '@/hooks/useMarketIndices';
import {useOpsBoard} from '@/hooks/useOpsBoard';
import {publishShellSession} from './shell-session';

export const SHELL_POLL_MS = 15000;
export const MODE_EVERY = 4;   // the mode is re-read every 4th poll (once a minute)
const routePath = (path = '') => String(path).split('?')[0];
export const needsSettingsOverview = (path = '') => {
  const route = routePath(path);
  return route === '/system' || route.startsWith('/system/') || route === '/settings' || route.startsWith('/settings/');
};
// T-1399 (T-1394 section 2.1): the shell owns the ONE /api/market/indices poll of the app (the Market & status panel
// reads it on every page; pages read the same cache entry): 15 s while the market is in its session or pre-open, 60 s
// outside (the cadence the Dashboard used). Unknown session (first load, server unreachable) polls at the fast rate.
export const INDICES_SESSION_MS = SHELL_POLL_MS;
export const INDICES_CLOSED_MS = 60_000;
const SESSION_PARTS = new Set(['PRE_MARKET', 'OPENING', 'ACTIVE', 'LATE_SESSION', 'CLOSING', 'CLOSING_AUCTION']);
export const shellIndicesPollMs = (session) => {
  if (!session || typeof session.mode !== 'string') return INDICES_SESSION_MS;
  if (session.trading_day === false || session.mode === 'HOLIDAY') return INDICES_CLOSED_MS;
  return SESSION_PARTS.has(String(session.session || '')) ? INDICES_SESSION_MS : INDICES_CLOSED_MS;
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

/**
 * T-1431: /api/shell/context carries the quote stale limit the Kite chip needs. It THROWS when it cannot be read (slow past
 * the timeout under load, a 5xx, a malformed body) instead of returning null: a null "success" replaced the last good
 * context, and nothing re-read it, so a single slow read on a heavy page (Options, Charts) left the chip on "limit
 * unavailable" -> "Kite STALE" for the whole visit. A throw keeps the last good context and lets the query retry.
 */
export async function fetchShellContext(fetcher) {
  const body = await getJson('/api/shell/context', 15000, fetcher);
  if (!body || typeof body !== 'object') throw new Error('shell context unreadable');
  return body;
}

/** Re-read the context every 10 s until it carries the limit, then stop (it only changes with a config deploy). */
export const shellContextRefetch = (query) => (quoteStaleLimit(query?.state?.data) === null ? 10_000 : false);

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
    staleTime: 15_000, refetchOnWindowFocus: false, retry: false, refetchInterval: shellContextRefetch});
  const overviewQuery = useQuery({queryKey: QUERY_KEYS.settingsOverview,
    queryFn: () => fetchers?.fetchOverview ? fetchers.fetchOverview() : fetchOverview(),
    enabled: includeOverview, staleTime: 15_000, refetchOnWindowFocus: false, retry: false});
  const operationsQuery = useOpsBoard();
  const [state, setState] = useState(EMPTY);
  const indicesQuery = useMarketIndices(shellIndicesPollMs(state.session), true, {poll: true});
  const [busy, setBusy] = useState(false);
  const count = useRef(0);
  // T-1561: the Kite read goes through the query cache entry System's cards read (hooks/useSystem kiteStatusQuery), so a
  // page that shows the Kite status shares this request instead of sending its own; the strip still keeps four booleans
  const client = useQueryClient();
  const fetchKiteShared = () => client.fetchQuery({...kiteStatusQuery, staleTime: SHELL_POLL_MS - 1000, retry: false}).then(kiteBooleans, () => null);
  const f = {fetchStream, fetchToday, ...(fetchers || {fetchSessionMode, fetchKite: fetchKiteShared, fetchSelection})};

  const load = useCallback(async (why = 'poll') => {
    const n = count.current++;
    const withMode = n % MODE_EVERY === 0 || why === 'refresh';
    if (why === 'visible') contextQuery.refetch();
    const [session, kite, selection, stream, today] = await Promise.all([
      f.fetchSessionMode(), f.fetchKite(), f.fetchSelection(), f.fetchStream(),
      withMode ? f.fetchToday() : Promise.resolve(undefined),   // readiness changes slowly: once a minute
    ]);
    const at = Date.now();
    publishShellSession(session);   // T-1510: the Charts Desk list uses this answer (no second session read)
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
    // the Refresh button re-reads the status and the index prices (the one indices poll is the shell's, T-1399)
    try { await Promise.all([load('refresh'), indicesQuery.refetch()]); } finally { setBusy(false); }
  });

  const indices = indicesQuery.data;
  const stamps = indices && indices.status !== 'UNAVAILABLE' && Array.isArray(indices.indices)
    ? indices.indices.map((row) => row?.timestamp).filter(Boolean) : null;
  return {...state, stamps, indices: indicesQuery.data ?? null, indicesAt: indicesQuery.dataUpdatedAt || null,
    indicesError: indicesQuery.error ? (indicesQuery.error.message || 'unreadable') : '', indicesErrorAt: indicesQuery.errorUpdatedAt || null,
    context: contextQuery.data, overview: overviewQuery.data,
    operations: operationsQuery.data, operationsPending: operationsQuery.isPending, operationsError: operationsQuery.isError,
    overviewNotRequested: !includeOverview, busy, reload: () => load('refresh')};
}
