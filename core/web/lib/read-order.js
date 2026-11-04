// T-2795: the browser's ONE read order. The app is served over HTTP/1.1 (Next's `next start` is a plain Node HTTP server
// and browsers speak HTTP/2 only over TLS; the live app is http://127.0.0.1:4000), so a browser opens at most 6
// connections to this origin and the leader tab's event stream (/api/ideas/events) holds one of them. When a page opened
// ~17 reads in one burst, the cheap header reads (6-37 ms on the server) waited 100-865 ms in the browser's own queue
// behind the heavy lists (~1 s each). Every browser GET of lib/api-client (the data hub's fetches, so every getJson
// read, and the app's other GETs) now passes this one scheduler, in three lanes:
//   first  the shell's header facts: they start at once and always find a connection (the other lanes keep one free)
//   normal everything not named here
//   later  low-priority panels (desk-sources.js `lane: 'later'`): they start once no first/normal read is waiting or in
//          flight (the page's first data has arrived), or after LATER_MAX_WAIT_MS at the latest: delayed, never dropped
// Nothing is polled more often and no read is skipped: the scheduler only decides when each request goes out. Writes and
// streams pass straight through. A read is released when its answer's headers arrive (the server's work is the slow part
// of these reads; the body follows on the same connection).
import deskSources from './desk-logic/desk-sources.js';

export const MAX_IN_FLIGHT = 5;          // 6 HTTP/1.1 connections per origin, less the one event stream
export const SHARED_LANE_LIMIT = MAX_IN_FLIGHT - 1;   // normal + later reads in flight: one connection stays free for header facts
export const LATER_MAX_WAIT_MS = 3000;   // a later read waits at most this long for the first reads to settle

// The shell's header facts (lib/use-shell-status.js, the AI switch, the TEST banner); tests/t2795-read-order.test.js
// checks each against the constant its reader uses.
export const FIRST_PATHS = Object.freeze([
  '/api/ideas/ui-prefs/switches', '/api/ideas/session/mode', '/api/ideas/config-context', '/api/shell/machine',
  '/api/broker/session/today', '/api/shell/health', '/api/ideas/market/indices', '/api/ideas/test-mode',
]);
export const LATER_PATHS = Object.freeze(Object.values(deskSources.SOURCES).filter(s => s.lane === 'later').map(s => s.url.split('?')[0]));

const LANES = Object.freeze(['first', 'normal', 'later']);
const first = new Set(FIRST_PATHS), later = new Set(LATER_PATHS);

/** The lane of a GET: by its same-origin path (query and origin ignored). */
export function laneOf(url) {
  let path = String(url || '');
  const scheme = path.indexOf('://');
  if (scheme >= 0) { const slash = path.indexOf('/', scheme + 3); path = slash < 0 ? '/' : path.slice(slash); }
  path = path.split('?')[0].split('#')[0];
  return first.has(path) ? 'first' : later.has(path) ? 'later' : 'normal';
}

function abortError() {
  const e = new Error('aborted');
  e.name = 'AbortError';
  return e;
}

/**
 * env = {setTimeout, clearTimeout, now}. run(lane, start, signal?) -> start()'s promise, started when the lane's turn
 * comes (at once when a connection is free for it). A queued read whose signal aborts leaves the queue with AbortError.
 */
export function createReadScheduler(env = {}) {
  const T = env.setTimeout || globalThis.setTimeout, C = env.clearTimeout || globalThis.clearTimeout;
  const now = env.now || (() => Date.now());
  const queues = {first: [], normal: [], later: []};
  const busy = {first: 0, normal: 0, later: 0};
  let timer = null;

  const total = () => busy.first + busy.normal + busy.later;
  const shared = () => busy.normal + busy.later;
  const earlyWork = () => busy.first + busy.normal + queues.first.length + queues.normal.length > 0;

  function launch(lane, job) {
    if (job.off) job.off();
    busy[lane] += 1;
    let p;
    try { p = Promise.resolve(job.start()); } catch (e) { p = Promise.reject(e); }
    const done = () => { busy[lane] -= 1; pump(); };
    p.then(done, done);
    p.then(job.resolve, job.reject);
  }
  function pump() {
    if (timer !== null) { C(timer); timer = null; }
    while (queues.first.length && total() < MAX_IN_FLIGHT) launch('first', queues.first.shift());
    while (queues.normal.length && total() < MAX_IN_FLIGHT && shared() < SHARED_LANE_LIMIT) launch('normal', queues.normal.shift());
    while (queues.later.length && total() < MAX_IN_FLIGHT && shared() < SHARED_LANE_LIMIT
      && (!earlyWork() || now() - queues.later[0].at >= LATER_MAX_WAIT_MS)) launch('later', queues.later.shift());
    if (queues.later.length && earlyWork()) {
      timer = T(pump, Math.max(0, LATER_MAX_WAIT_MS - (now() - queues.later[0].at)));
    }
  }
  function run(lane, start, signal = null) {
    const name = LANES.includes(lane) ? lane : 'normal';
    if (signal && signal.aborted) return Promise.reject(abortError());
    return new Promise((resolve, reject) => {
      const job = {start, resolve, reject, at: now(), off: null};
      if (signal && typeof signal.addEventListener === 'function') {
        const onAbort = () => {
          const q = queues[name], i = q.indexOf(job);
          if (i >= 0) { q.splice(i, 1); reject(abortError()); pump(); }
        };
        signal.addEventListener('abort', onAbort, {once: true});
        job.off = () => signal.removeEventListener('abort', onAbort);
      }
      queues[name].push(job);
      pump();
    });
  }
  const stats = () => ({inFlight: {...busy}, queued: {first: queues.first.length, normal: queues.normal.length, later: queues.later.length}});
  return {run, stats};
}
