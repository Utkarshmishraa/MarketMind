// @ts-nocheck T-4123: JSDoc backlog of tsconfig.checkjs.json; delete this line once the file checks clean
import { randomUUID } from 'node:crypto';
import { serviceTokenHeaders } from '@/lib/server/service-token.server.js';

// T-3416 (from T-3414): the web server's OWN errors (a page, layout, route handler or server action that throws on the
// Next.js server) reach the central log store, the Logs page, as service WEB_SERVER. Before only the browser's reports
// arrived; a server-side throw was a line in `docker logs web` alone. Next calls instrumentation.js onRequestError for
// each one; this posts ONE row to the ideas events intake (the same intake every service and the browser use), with the
// machine's service token (the server already holds it), best effort: bounded, never awaited by the request, never
// throws. Only the path (no query), method, route and the error's name, message and stack are sent; the intake redacts
// and caps them again (ideas.operations accept).
export const SERVICE = 'WEB_SERVER';
export const EVENT = 'application_log';
export const MAX_PER_MINUTE = 30;
const MESSAGE_MAX = 2000;
const STACK_MAX = 6000;
const QUERY = /\?.*$/;
const sent = { minute: 0, count: 0, dropped: 0 };

/** The row for one server error (pure): {event_id, timestamp, service, event, data}. */
export function errorRow(error, request = {}, context = {}, now = new Date(), id = randomUUID()) {
  const err = error instanceof Error ? error : new Error(String(error));
  const path = String(request?.path || '').replace(QUERY, '') || null;
  return {
    event_id: id, timestamp: now.toISOString(), service: SERVICE, event: EVENT,
    data: {
      level: 'ERROR', logger: 'next.server', error_type: err.name || 'Error',
      message: String(err.message || err.name || 'server error').slice(0, MESSAGE_MAX),
      ...(err.stack ? { traceback: String(err.stack).slice(0, STACK_MAX) } : {}),
      fields: {
        path, method: request?.method || null, route: context?.routePath || null,
        route_type: context?.routeType || null, router: context?.routerKind || null,
        ...(err.digest ? { digest: String(err.digest) } : {}),
      },
    },
  };
}

/** True while this minute's budget lasts (a storm of the same failure is not a storm of posts). */
export function withinBudget(now = Date.now()) {
  const minute = Math.floor(now / 60000);
  if (minute !== sent.minute) Object.assign(sent, { minute, count: 0 });
  if (sent.count >= MAX_PER_MINUTE) { sent.dropped += 1; return false; }
  sent.count += 1;
  return true;
}

/** Post one server error to the events intake; resolves to true when it was accepted, never rejects. */
export async function reportServerError(error, request, context, {
  env = process.env, fetchImpl = fetch, tokenHeaders = () => serviceTokenHeaders(env), now = new Date(),
} = {}) {
  try {
    const base = String(env.ORCHESTRATOR_INTERNAL_URL || '').replace(/\/+$/, '');
    if (!base || !withinBudget(now.getTime())) return false;
    const response = await fetchImpl(`${base}/api/ideas/operations/events`, {
      method: 'POST', headers: { 'Content-Type': 'application/json', ...tokenHeaders() },
      body: JSON.stringify(errorRow(error, request, context, now)), signal: AbortSignal.timeout(2000),
    });
    return Boolean(response?.ok);
  } catch {
    return false;   // the store is down or restarting: the error is still in docker logs web (Next prints it)
  }
}

/** Test seam: forget this minute's count. */
export function resetBudget() { Object.assign(sent, { minute: 0, count: 0, dropped: 0 }); }
