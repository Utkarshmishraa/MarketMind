// T-2795: the browser's ONE read order. The app is served over HTTP/1.1 (Next's `next start` is a plain Node HTTP server
// and browsers speak HTTP/2 only over TLS; the live app is http://127.0.0.1:4000), so a browser opens at most 6
// connections to this origin and the leader tab's event stream (/api/ideas/events) holds one of them. When a page opened
// ~17 reads in one burst, the cheap header reads (6-37 ms on the server) waited 100-865 ms in the browser's own queue
// behind the heavy lists (~1 s each). Every browser GET of lib/api-client (the data hub's fetches, so every getJson
// read, and the app's other GETs) now passes this one scheduler, in two lanes (T-3266: the 'later' lane went with the
// old Desk's low-priority panels, its only readers):
//   first  the shell's header facts: they start at once and always find a connection (normal reads keep one free)
//   normal everything not named here
// Nothing is polled more often and no read is skipped: the scheduler only decides when each request goes out. Writes and
// streams pass straight through. A read is released when its answer's headers arrive (the server's work is the slow part
// of these reads; the body follows on the same connection).
export const MAX_IN_FLIGHT = 5;          // 6 HTTP/1.1 connections per origin, less the one event stream
export const SHARED_LANE_LIMIT = MAX_IN_FLIGHT - 1;   // normal reads in flight: one connection stays free for header facts

// The shell's header facts (lib/use-shell-status.js, the AI switch, the TEST banner); tests/t2795-read-order.test.js
// checks each against the constant its reader uses.
export const FIRST_PATHS: readonly string[] = Object.freeze([
  '/api/ideas/ui-prefs/switches', '/api/ideas/session/mode', '/api/ideas/config-context', '/api/shell/machine',
  '/api/broker/session/today', '/api/shell/health', '/api/ideas/market/indices', '/api/ideas/test-mode',
]);

export type Lane = 'first' | 'normal';
const LANES: readonly string[] = Object.freeze(['first', 'normal']);
const first = new Set(FIRST_PATHS);

/** The lane of a GET: by its same-origin path (query and origin ignored). */
export function laneOf(url: unknown): Lane {
  let path = String(url || '');
  const scheme = path.indexOf('://');
  if (scheme >= 0) { const slash = path.indexOf('/', scheme + 3); path = slash < 0 ? '/' : path.slice(slash); }
  path = path.split('?')[0].split('#')[0];
  return first.has(path) ? 'first' : 'normal';
}

function abortError(): Error {
  const e = new Error('aborted');
  e.name = 'AbortError';
  return e;
}

type Job = {
  start: () => unknown;
  resolve: (value: unknown) => void;
  reject: (reason: unknown) => void;
  off: (() => void) | null;
};

export type ReadScheduler = {
  run: <T>(lane: string, start: () => T | PromiseLike<T>, signal?: AbortSignal | null) => Promise<Awaited<T>>;
  stats: () => {inFlight: Record<Lane, number>; queued: Record<Lane, number>};
};

/**
 * run(lane, start, signal?) -> start()'s promise, started when the lane's turn comes (at once when a connection is free
 * for it). A queued read whose signal aborts leaves the queue with AbortError.
 */
export function createReadScheduler(): ReadScheduler {
  const queues: Record<Lane, Job[]> = {first: [], normal: []};
  const busy: Record<Lane, number> = {first: 0, normal: 0};

  const total = () => busy.first + busy.normal;

  function launch(lane: Lane, job: Job) {
    if (job.off) job.off();
    busy[lane] += 1;
    let p: Promise<unknown>;
    try { p = Promise.resolve(job.start()); } catch (e) { p = Promise.reject(e); }
    const done = () => { busy[lane] -= 1; pump(); };
    p.then(done, done);
    p.then(job.resolve, job.reject);
  }
  function pump() {
    while (queues.first.length && total() < MAX_IN_FLIGHT) launch('first', queues.first.shift()!);
    while (queues.normal.length && total() < MAX_IN_FLIGHT && busy.normal < SHARED_LANE_LIMIT) launch('normal', queues.normal.shift()!);
  }
  function run<T>(lane: string, start: () => T | PromiseLike<T>, signal: AbortSignal | null = null): Promise<Awaited<T>> {
    const name: Lane = LANES.includes(lane) ? lane as Lane : 'normal';
    if (signal && signal.aborted) return Promise.reject(abortError());
    return new Promise<Awaited<T>>((resolve, reject) => {
      const job: Job = {start, resolve: resolve as (value: unknown) => void, reject, off: null};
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
  const stats = () => ({inFlight: {...busy}, queued: {first: queues.first.length, normal: queues.normal.length}});
  return {run, stats};
}
