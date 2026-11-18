// @ts-nocheck T-4123: JSDoc backlog of tsconfig.checkjs.json; delete this line once the file checks clean
// T-3807 (owner 17 Nov 2026: "web is not showing any logs"; docker logs web had one line in total): what the web server
// says in docker logs, in the same shape as every Python service (shared/observability console_text): a level of three
// (INFO normal work, WARN degraded and carrying on, ALERT the owner must act) and one plain sentence.
//   - start-up: the build it runs, then the port it answers on;
//   - each failed (5xx) or slow page, read or proxied API call: the route (no query string, ids as ":id"), the status
//     and the time. Never a query, a body, a header, a cookie or a token;
//   - a server-side error (instrumentation onRequestError): what failed, where; the stack stays in the central row;
//   - quiet when all is well: one summary line per period ("Working: answered 1,234 pages and reads in the last 5 min
//     (2 slow, 0 failed)"), never a line per request;
//   - a line that repeats is said once and then counted, the same rule as shared/observability/repeats.py.
// Pure apart from `write` and `now` (both injectable): server.mjs creates the one instance; tests pass a fixed clock.

export const WINDOW_MS = 300000;      // a repeat inside 5 minutes is counted, not printed
export const SUMMARY_MS = 300000;     // the request summary once per 5 minutes
export const QUIET_MS = 900000;       // nothing at all for 15 minutes: one "still working" line
export const SLOW_MS = 2000;          // a page or read slower than this is said (streams excluded)
const MAX_KEYS = 2000;
// Next's onRequestError context.routeType in words
const KIND_WORDS = {render: 'the page', route: 'the read', action: 'the action', middleware: 'the request'};
/** The one instance of the running server (server.mjs sets it; Next's server code runs in the same process). */
export const WEB_LOG_KEY = Symbol.for('marketmind.webLog');

const ID_SEGMENT = /^(?:\d{4,}|[0-9a-f]{12,}|[0-9a-f]{8}-[0-9a-f-]{27,}|[A-Za-z0-9_-]{24,})$/i;

/** The path of a request as the owner line shows it: no query string, id-like parts as ":id". */
export function cleanPath(url) {
  const path = String(url || '/').split(/[?#]/)[0] || '/';
  return path.split('/').map((part) => (part && ID_SEGMENT.test(part) ? ':id' : part)).join('/').slice(0, 160);
}

const seconds = (ms) => (ms >= 1000 ? `${(ms / 1000).toFixed(1)} s` : `${Math.round(ms)} ms`);
const minutes = (ms) => `${Math.max(1, Math.round(ms / 60000))} min`;

/** "a read from the ideas service" / "a page" / "a write to the trades service" for one request. */
export function whatWords(method, path) {
  const service = /^\/api\/([a-z-]+)\//.exec(path)?.[1];
  if (!path.startsWith('/api/')) return 'A page';
  const verb = method === 'GET' || method === 'HEAD' ? 'A read' : 'A write';
  return service ? `${verb} of the ${service} service` : verb;
}

export function createWebLog({write = (text) => process.stdout.write(`${text}\n`), now = Date.now, slowMs = SLOW_MS,
  windowMs = WINDOW_MS, summaryMs = SUMMARY_MS, quietMs = QUIET_MS} = {}) {
  const open = new Map();   // key -> {started, level, words, count}
  const start = now();
  let counts = {answered: 0, slow: 0, failed: 0, since: start};
  let printedAt = start;

  const emit = (text) => { printedAt = now(); write(text); };
  const close = (w) => (w.count ? [`${w.level.padEnd(5)} ${w.words} (${w.count === 1 ? '1 more time' : `${w.count} more times`} in the last ${minutes(Math.min(now() - w.started, windowMs))})`] : []);

  function sweep() {
    const at = now();
    const out = [];
    for (const [key, w] of open) {
      if (at - w.started >= windowMs) { out.push(...close(w)); open.delete(key); }
    }
    if (at - counts.since >= summaryMs) {
      if (counts.answered) {
        out.push(`INFO  Working: answered ${counts.answered.toLocaleString('en-US')} pages and reads in the last ${minutes(at - counts.since)} (${counts.slow} slow, ${counts.failed} failed)`);
      }
      counts = {answered: 0, slow: 0, failed: 0, since: at};
    }
    if (!out.length && at - printedAt >= quietMs) out.push(`INFO  Working: no requests in the last ${minutes(at - printedAt)}`);
    out.forEach(emit);
    return out;
  }

  /** Print `words` at `level` unless the same `key` (default: the words) was said in this window: then count it. */
  function line(level, words, key = `${level}|${words}`) {
    sweep();
    const seen = open.get(key);
    if (seen) { seen.count += 1; return false; }
    if (open.size >= MAX_KEYS) {
      const [oldKey, oldest] = open.entries().next().value;
      close(oldest).forEach(emit);
      open.delete(oldKey);
    }
    open.set(key, {started: now(), level, words, count: 0});
    emit(`${level.padEnd(5)} ${words}`);
    return true;
  }

  return {
    line,
    sweep,
    started({build, hostname, port}) {
      emit(`INFO  Starting: web server${build ? ` (build ${String(build).slice(0, 9)})` : ''}`);
      emit(`INFO  Ready: answering pages and reads on ${hostname}:${port}`);
    },
    /** Times one request from its start: 'finish' (answered) or 'close' before it (the browser left: aborted); counted
     *  once. Never throws (review 17 Nov: a log failure must not reach the request). */
    track(req, res, clock = () => performance.now()) {
      try {
        const started = clock();
        const {method, url} = req;
        let done = false;
        const end = (aborted) => {
          if (done) return;
          done = true;
          try {
            const type = typeof res.getHeader === 'function' ? res.getHeader('content-type') : '';
            this.request({method, url, status: res.statusCode, ms: clock() - started, aborted,
              stream: String(type || '').includes('text/event-stream')});
          } catch { /* the request is already answered; nothing to say it on */ }
        };
        res.once('finish', () => end(false));
        res.once('close', () => end(!res.writableFinished));
      } catch { /* never stops a request */ }
    },
    /** One finished request: counted; said only when it failed (5xx), was slow, or the browser left a slow one. */
    request({method = 'GET', url, status, ms, stream = false, aborted = false}) {
      counts.answered += 1;
      const path = cleanPath(url);
      const what = whatWords(String(method).toUpperCase(), path);
      if (aborted) {
        counts.aborted = (counts.aborted || 0) + 1;
        if (!stream && ms >= slowMs) {
          counts.slow += 1;
          line('WARN', `${what} was left before its answer: ${path} had waited ${seconds(ms)}`, `left|${path}`);
        }
      } else if (status >= 500) {
        counts.failed += 1;
        const why = status === 503 ? 'the service is not answering, it may be restarting; the page retries by itself'
          : status === 504 ? 'the service took too long; the page retries by itself' : 'the page shows an error for it';
        line('WARN', `${what} failed: ${path} answered ${status} after ${seconds(ms)} (${why})`, `fail|${status}|${path}`);
      } else if (!stream && ms >= slowMs) {
        counts.slow += 1;
        line('WARN', `${what} was slow: ${path} took ${seconds(ms)} (answered ${status})`, `slow|${path}`);
      }
    },
    /** A server-side error (a page, layout or route handler threw): what and where; the stack goes central. */
    serverError({path, kind, name}) {
      const what = KIND_WORDS[kind] || 'the page';
      line('WARN', `The web server could not answer ${what} ${cleanPath(path)} (${name || 'Error'}); the page shows an error card and the details are on the Logs page`, `error|${cleanPath(path)}|${name}`);
    },
    counts: () => ({...counts}),
  };
}
