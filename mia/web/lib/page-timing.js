// T-1661 dev perf capture (owner 24 Oct: "capture this automatically"): the real-user page timing beacon. Loaded by the
// shell after the first paint (dynamic import) only while the one switch is on: deploy/ops.conf PERF_CAPTURE_ENABLED,
// which the web server reports as /api/shell/context perfCapture. Rule numbers: mia/config/ui/perf-budget.json capture.
// Per page view (the first load and every in-app route change) it measures
//   settled_ms  from the view's start until its data reads settled: the last read of the first busy period finished and
//               no read started for capture.settleQuietMs (polls after that quiet gap are not part of loading)
//   reads       every /api/* and /mia-backend/* read seen during the view (PerformanceResourceTiming): path only (the
//               query and fragment are never kept), duration and size, the slowest per path, slowest first, at most
//               capture.maxReadsPerView
// and queues ONE page_timing event through lib/telemetry.js (POST /api/operations/events, its T-586 rule: nothing is
// sent while the tab is hidden). Every view is kept (one trader: a few hundred small events a day). A view the tab spent
// hidden is dropped (background timers make its timing meaningless). No cookie, token, query value or body is read or
// sent. The Desk (/orchestrator) is a framed page: its reads happen inside the frame and are not seen here.
// Retire: docs/SYSTEM_STATUS.md "Retire the dev perf capture".
import budget from '../../config/ui/perf-budget.json';
import {flush, recordEvent} from './telemetry';

export const CAPTURE = Object.freeze({settleQuietMs: 1000, minObserveMs: 10000, maxObserveMs: 60000,
  maxReadsPerView: 20, ...(budget.capture || {})});
const READ = /^\/(?:api|mia-backend)\//;
const TICK_MS = 250;

/** The path of a data read worth timing, or null: same origin, /api/* or /mia-backend/*, never the telemetry itself.
 *  Only the pathname is returned: the query string and fragment are dropped here. */
export function readPath(url, origin = typeof window !== 'undefined' ? window.location.origin : 'http://localhost') {
  let u;
  try { u = new URL(String(url), origin); } catch { return null; }
  if (u.origin !== origin || !READ.test(u.pathname) || u.pathname.includes('/api/operations')) return null;
  return u.pathname;
}

/** End of the first busy period of reads ({start, end}, ms on the performance clock) after viewStart: a read joins it
 *  while it starts within quietMs of the latest end so far (the first read always joins). Returns that end or null. */
export function busyEnd(reads, viewStart, quietMs) {
  let end = null;
  for (const r of [...reads].sort((a, b) => a.start - b.start)) {
    if (r.start < viewStart) continue;
    if (end !== null && r.start > end + quietMs) break;
    end = Math.max(end ?? r.end, r.end);
  }
  return end;
}

/** The reads of a view grouped by path: the slowest of each, its count, slowest first, at most `max`. */
export function readRows(reads, max) {
  const by = new Map();
  for (const r of reads) {
    const row = by.get(r.path);
    if (!row) by.set(r.path, {path: r.path, duration_ms: r.duration, size_bytes: r.size, count: 1});
    else { row.count += 1; if (r.duration > row.duration_ms) { row.duration_ms = r.duration; row.size_bytes = r.size; } }
  }
  return [...by.values()].sort((a, b) => b.duration_ms - a.duration_ms).slice(0, max)
    .map(r => ({...r, duration_ms: Math.round(r.duration_ms)}));
}

let view = null, timer = null, installed = false, views = 0;
const inflight = new Map();   // read id -> start (performance clock), reads started after the beacon loaded

function install() {
  installed = true;
  try {
    new PerformanceObserver(list => {
      if (!view) return;
      for (const e of list.getEntries()) {
        const path = readPath(e.name);
        if (path && e.startTime >= view.start) view.reads.push({path, start: e.startTime, end: e.responseEnd || e.startTime + e.duration,
          duration: e.duration, size: e.transferSize || e.encodedBodySize || 0});
      }
    }).observe({type: 'resource', buffered: true});
  } catch { /* no resource timing: settled time and reads stay unknown */ }
  const original = window.fetch;
  if (typeof original === 'function') {
    let next = 0;
    window.fetch = function timedFetch(input, init) {
      const path = readPath(typeof input === 'string' ? input : input?.url);
      const result = original.apply(this, arguments);
      if (path) {
        const id = ++next;
        inflight.set(id, performance.now());
        const done = () => { inflight.delete(id); };
        Promise.resolve(result).then(done, done);
      }
      return result;
    };
  }
  document.addEventListener('visibilitychange', () => { if (document.hidden && view) view.hidden = true; });
  window.addEventListener('pagehide', () => { finish(true); flush({keepalive: true}); });
}

function finish(leaving = false) {
  const v = view;
  if (!v) return;
  view = null;
  if (v.hidden) return;
  const now = performance.now();
  const end = busyEnd(v.reads, v.start, CAPTURE.settleQuietMs);
  const pending = [...inflight.values()].some(s => s >= v.start && (end === null || s <= end + CAPTURE.settleQuietMs));
  const settled = !pending && (end === null || now >= end + CAPTURE.settleQuietMs);
  // a view left (or cut at maxObserveMs) while still loading counts the time it was seen loading: a lower bound
  const settledMs = Math.round(settled ? (end === null ? 0 : end - v.start) : now - v.start);
  recordEvent('page_timing', {page: v.page, view: v.kind, settled, settled_ms: settledMs, reads_total: v.reads.length,
    reads: readRows(v.reads, CAPTURE.maxReadsPerView), ...(leaving ? {left: true} : {})});
}

function tick() {
  const v = view;
  if (!v) return;
  if (document.hidden) { v.hidden = true; return; }
  const now = performance.now(), age = now - v.start;
  if (age >= CAPTURE.maxObserveMs) { finish(); return; }
  if (age < CAPTURE.minObserveMs) return;
  const end = busyEnd(v.reads, v.start, CAPTURE.settleQuietMs);
  const quiet = end === null || now >= end + CAPTURE.settleQuietMs;
  const pending = [...inflight.values()].some(s => s >= v.start && (end === null || s <= end + CAPTURE.settleQuietMs));
  if (quiet && !pending) finish();
}

/** A page view starts (the shell calls this on load and on every route change). The first view is the page load and is
 *  measured from navigation start; a route change from now. An unfinished earlier view is recorded as it stands. */
export function pageView(pathname) {
  if (typeof window === 'undefined' || typeof document === 'undefined') return;
  if (!installed) install();
  if (view) finish(true);
  const page = readPathless(pathname);
  view = {page, kind: views === 0 ? 'load' : 'route', start: views === 0 ? 0 : performance.now(), reads: [],
    hidden: Boolean(document.hidden)};
  views += 1;
  if (!timer) timer = setInterval(tick, TICK_MS);
}

/** The page's pathname only (no query, no fragment). */
function readPathless(pathname) {
  try { return new URL(String(pathname || '/'), 'http://localhost').pathname; } catch { return '/'; }
}
