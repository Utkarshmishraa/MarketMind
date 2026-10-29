'use client';
// T-394.2: ONE shared status hook for the App shell strip. Its reads are the query-core datasets (one leader tab per
// browser reads each and every tab shares the answer; paused while the tab is hidden, re-read when it comes back):
//   - the Orchestrator session mode (exchange calendar)        dataset sessionMode  GET /api/orchestrator/session/mode
//   - the Kite connection (booleans only)                      dataset kiteStatus   GET /broker/kite/status (server)
//   - the Kite stream (WS) as the signal engine reports it     dataset shellStream  GET /api/shell/stream
//   - today's readiness checks, once a minute                  dataset sessionToday GET /session/today (server)
//   - the index prices for the Market panel, the ONE poll of the app GET /api/market/indices (Orchestrator relay)
//   - MIA's config (schedule, calendar, rules, stale limit)     GET /api/orchestrator/config-context (T-1208; on start and on visibility)
//   - this web server's machine role and read-only flag        GET /api/shell/machine (on start and on visibility)
//   - the System pill: the operations board's lean view        dataset shellHealth  GET /api/shell/health (T-1697)
// Read-only: every call is a GET. Nothing secret is kept: the Kite body is reduced to four booleans.
import {useEffect, useState} from 'react';
import {getJson} from './get-json';
import {useMiaRefresh} from './mia-refresh';
import {quoteStaleLimit} from './ui-core/age.js';
import {useQuery} from '@tanstack/react-query';
import {QUERY_KEYS, SHELL_MACHINE_PATH, periodOf, useDataset} from '@/hooks/query-core';
import {sessionPeriod} from './poll-cadence';
import {fetchConfigContext} from './config-context';
import {useMarketIndices} from '@/hooks/useMarketIndices';
import {shellHealthOf} from './shell-health';
import {publishShellSession} from './shell-session';

export const SHELL_POLL_MS = 15000;
// T-1399 (T-1394 section 2.1): the shell owns the ONE /api/market/indices poll of the app (the Market & status panel
// reads it on every page; pages read the same cache entry): 15 s in session or pre-open, off-market the one cadence
// rule's slow period (lib/poll-cadence; was its own session list and 60 s). Unknown session polls at the fast rate.
export const INDICES_SESSION_MS = SHELL_POLL_MS;
export const shellIndicesPollMs = (session) => sessionPeriod(INDICES_SESSION_MS, session || null);

/** Only the four booleans the strip needs; the rest of the body (key hint etc.) is dropped. null when unreadable. */
export function kiteBooleans(body) {
  if (!body || typeof body.connected !== 'boolean') return null;
  return {connected: body.connected, hasCredentials: Boolean(body.hasCredentials), tokenExpired: Boolean(body.tokenExpired),
    tokenUnverified: Boolean(body.tokenUnverified),
    // T-839: when the Kite login was saved (a time, never a credential)
    connectedSince: typeof body.connectedSince === 'string' && Number.isFinite(Date.parse(body.connectedSince)) ? body.connectedSince : null};
}

/** T-1208: this web server's own facts (machine role from its environment, read-only flag); THROWS when unreadable. */
export async function fetchShellMachine() {
  const body = await getJson(SHELL_MACHINE_PATH, {timeoutMs: 15000, maxAgeMs: 8_000});
  if (!body || typeof body !== 'object') throw new Error('machine role unreadable');
  return body;
}

/** T-1981: may this screen show the owner's trades? 'owner' | 'private' (the server said another role) | 'pending' (not
 *  answered yet). An unreadable answer shows the owner view: the front door still refuses or strips every personal read
 *  for anyone who is not the owner (middleware.js, lib/owner-private.mjs), so nothing private can leak from here. */
export function useOwnerTradesAccess() {
  const q = useQuery({queryKey: QUERY_KEYS.shellMachine, queryFn: fetchShellMachine,
    staleTime: 15_000, refetchOnWindowFocus: false, retry: false});
  if (q.isError) return 'owner';
  if (q.data === undefined) return 'pending';
  return q.data?.access === 'owner' ? 'owner' : 'private';
}

/** Re-read the context every 10 s until it carries the limit, then stop (it only changes with a config deploy). */
export const shellContextRefetch = (query) => (quoteStaleLimit(query?.state?.data) === null ? 10_000 : false);

// The strip's selections of its datasets (stable functions: React Query runs each once per new body)
const sessionOf = (body) => (body && typeof body.mode === 'string' ? body : null);
// a failed read is "not known" at once (the strip says UNVERIFIED), never the last good answer
const known = (q, select) => (q.isError ? null : q.data === undefined ? undefined : select(q.data));

/** The strip's one status source (System and Settings read the 370 KB settings overview only for their own settings
 * drawer). T-2122: the mode chip is a fixed "No orders" fact, read from nothing. */
export function useShellStatus() {
  // T-1431: the config/context read THROWS when it fails, so the last good answer is kept and re-read every 10 s
  const contextQuery = useQuery({queryKey: QUERY_KEYS.configContext, queryFn: () => fetchConfigContext(),
    staleTime: 15_000, refetchOnWindowFocus: false, retry: false, refetchInterval: shellContextRefetch});
  const machineQuery = useQuery({queryKey: QUERY_KEYS.shellMachine, queryFn: fetchShellMachine,
    staleTime: 15_000, refetchOnWindowFocus: false, retry: false});
  const operationsQuery = useDataset('shellHealth', {select: shellHealthOf});   // T-1697: the pill's lean board view
  const sessionQ = useDataset('sessionMode');
  const kiteQ = useDataset('kiteStatus');
  const streamQ = useDataset('shellStream');
  const todayQ = useDataset('sessionToday');
  const session = known(sessionQ, sessionOf);
  const indicesQuery = useMarketIndices(shellIndicesPollMs(session), true, {poll: true});
  const [busy, setBusy] = useState(false);

  useEffect(() => { if (session !== undefined) publishShellSession(session); }, [session]);   // T-1510: the Charts Desk list
  // the context is re-read when the tab comes back (it may have missed a deploy)
  useEffect(() => {
    const onVisible = () => { if (!document.hidden) { contextQuery.refetch(); machineQuery.refetch(); } };
    document.addEventListener('visibilitychange', onVisible);
    return () => document.removeEventListener('visibilitychange', onVisible);
  }, [contextQuery.refetch, machineQuery.refetch]);
  // Re-read right after the server's next boundary (opens_in / closes_in), so the phase does not lag a poll.
  useEffect(() => {
    const secs = [session?.opens_in_seconds, session?.closes_in_seconds].filter((v) => Number.isFinite(v) && v >= 0);
    if (!secs.length) return undefined;
    const ms = (Math.min(...secs) + 1) * 1000;
    if (ms > SHELL_POLL_MS) return undefined;   // the regular poll arrives first
    const timer = setTimeout(() => { if (!document.hidden) sessionQ.refetch(); }, ms);
    return () => clearTimeout(timer);
  }, [session, sessionQ.refetch]);

  const reload = () => Promise.all([sessionQ.refetch(), kiteQ.refetch(), streamQ.refetch(), todayQ.refetch()]);
  useMiaRefresh(async () => {
    setBusy(true);
    // the Refresh button re-reads the status and the index prices (the one indices poll is the shell's, T-1399)
    try { await Promise.all([reload(), indicesQuery.refetch()]); } finally { setBusy(false); }
  });

  const indices = indicesQuery.data;
  const stamps = indices && indices.status !== 'UNAVAILABLE' && Array.isArray(indices.indices)
    ? indices.indices.map((row) => row?.timestamp).filter(Boolean) : null;
  // when the strip last heard from the server (an answer or a failure): the clock turns amber when polls stop
  const sessionAt = Math.max(sessionQ.dataUpdatedAt || 0, sessionQ.errorUpdatedAt || 0);
  // the status read's period now (the header clock turns amber after 3 missed polls: off-market they are a minute apart)
  const pollMs = Number(periodOf('sessionMode', undefined)) || SHELL_POLL_MS;
  return {session, sessionAt: sessionAt || null, pollMs, kite: known(kiteQ, kiteBooleans),
    // the WS line keeps its last answer through a failed read; the readiness checks too (they change slowly)
    stream: streamQ.data ?? (streamQ.isError ? null : undefined), today: todayQ.isError ? null : todayQ.data,
    at: sessionAt || null, stamps, indices: indicesQuery.data ?? null, indicesAt: indicesQuery.dataUpdatedAt || null,
    indicesError: indicesQuery.error ? (indicesQuery.error.message || 'unreadable') : '', indicesErrorAt: indicesQuery.errorUpdatedAt || null,
    context: contextQuery.data, machine: machineQuery.data,
    operations: operationsQuery.data, operationsPending: operationsQuery.isPending, operationsError: operationsQuery.isError,
    // T-2132: what the failed health read answered (the front door's 503 names a service that is not answering)
    operationsErrorInfo: operationsQuery.isError && operationsQuery.error
      ? {status: operationsQuery.error.status ?? null, message: String(operationsQuery.error.message || '')} : null,
    busy, reload};
}
