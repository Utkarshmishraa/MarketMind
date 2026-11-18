// @ts-nocheck T-4123: JSDoc backlog of tsconfig.checkjs.json; delete this line once the file checks clean
// The ONE JSON read of the web app (owner 24 Oct: one fetch helper, no copies). In a browser every read goes through
// this tab's data hub (lib/data-hub.js): one leader tab per browser fetches, with the Desk's conditional GET (ETag 304s,
// T-1565 list deltas), and broadcasts the answer to the other tabs. On the server (SSR, route handlers) it is a plain
// conditional GET of its own.
//
//   getJson(url, options?) -> Promise<body>
//     options: a number (the time limit in ms, default 8000), an AbortSignal (the caller can cancel; then the third
//     argument is the time limit), or {timeoutMs, signal, maxAgeMs}. maxAgeMs > 0 reuses an answer at most that old
//     that any tab of this browser fetched (a poll passes its own period, so N tabs make one request per period).
//   Errors: one contract for every page. The server's `detail` text when it sent one, else "HTTP <status>";
//   "timed out" past the limit, "aborted" when the caller cancelled, "unreachable" when no answer came, "no JSON body".
import deskPoll from './desk-logic/desk-poll.js';
import {getDataHub} from './data-hub';

let serverReader = null;

function options(arg, signalTimeoutMs) {
  if (arg && typeof arg === 'object' && 'aborted' in arg) return {signal: arg, timeoutMs: signalTimeoutMs};
  if (arg && typeof arg === 'object') return {timeoutMs: 8000, ...arg};
  return {timeoutMs: Number.isFinite(Number(arg)) && Number(arg) > 0 ? Number(arg) : 8000};
}

/** The contract's words for a failed read. */
export function readError(error) {
  if (!error) return new Error('unreachable');
  if (error.message === 'timed out' || error.message === 'aborted') return new Error(error.message);
  if (error.name === 'AbortError') return new Error('timed out');
  if (error.name === 'SyntaxError') return new Error('no JSON body');
  const out = new Error(error.detail || (error.status ? `HTTP ${error.status}` : (/^HTTP \d+$/.test(error.message || '') ? error.message : 'unreachable')));
  if (error.status) out.status = error.status;
  return out;
}

async function serverRead(url, timeoutMs) {
  serverReader = serverReader || deskPoll.createReader({fetch: (...a) => globalThis.fetch(...a)});
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try { return await serverReader.getJson(url, {signal: controller.signal}); } finally { clearTimeout(timer); }
}

/**
 * @template [T=any]
 * @param {string} url
 * @param {number | AbortSignal | {timeoutMs?: number, signal?: AbortSignal | null, maxAgeMs?: number}} [arg]
 * @param {number} [signalTimeoutMs]
 * @returns {Promise<T>}
 */
export async function getJson(url, arg = 8000, signalTimeoutMs = 8000) {
  const o = options(arg, signalTimeoutMs);
  if (o.signal?.aborted) throw new Error('aborted');
  const hub = getDataHub();
  const shared = Number(o.maxAgeMs) > 0;
  const read = hub ? hub.read(String(url), {maxAgeMs: o.maxAgeMs || 0, timeoutMs: o.timeoutMs, signal: shared ? null : o.signal || null})
    : serverRead(String(url), o.timeoutMs);
  let body;
  try {
    // the caller's signal stops its wait (a one-off read is also cancelled; a shared poll carries on for the other readers)
    body = o.signal ? await new Promise((resolve, reject) => {
      const abort = () => reject(new Error('aborted'));
      o.signal.addEventListener('abort', abort, {once: true});
      read.then(resolve, reject).finally(() => o.signal.removeEventListener('abort', abort));
    }) : await read;
  } catch (error) {
    throw readError(error);
  }
  if (body === null || body === undefined) throw new Error('no JSON body');
  return body;
}
