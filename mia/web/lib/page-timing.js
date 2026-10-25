// T-1661 dev perf capture (owner 24 Oct: "capture this automatically"): the real-user page timing beacon. Loaded by the
// shell after the first paint (dynamic import) only while the one switch is on: deploy/ops.conf PERF_CAPTURE_ENABLED,
// which the web server reports as /api/shell/machine perfCapture. Rule numbers: mia/config/ui/perf-budget.json capture.
// Per page view (the first load and every in-app route change) it measures
//   settled_ms  from the view's start until its data reads settled: the end of the view's first busy period, which
//               begins AT the view's start and runs while something starts within capture.settleQuietMs of the latest
//               end so far: this tab's data reads, the reads the shared data hub answered without a request
//               (lib/data-hub.js onServed: another tab's fetch or a kept answer), script / style chunks and long tasks.
//               T-1928 (live 25 Oct: Desk 5.1 s, Dev board 6.1 s, Backtest 7.9 s while every read took < 0.5 s): the
//               first read used to join however late it started, so in a tab whose data came from the hub (or from
//               React Query's kept answers) the first poll or click seconds later was timed as "loading". A quiet gap
//               from the view's start now ends loading; serial reads, a slow chunk or a long render still extend it.
//   pending     (an unsettled view only) the read paths still in flight when it was cut or left
//   reads       every /api/* and /mia-backend/* read this tab made during the view (PerformanceResourceTiming): path only (the
//               query and fragment are never kept), duration and size, the slowest per path, slowest first, at most
//               capture.maxReadsPerView
// and queues ONE page_timing event through lib/telemetry.js (POST /api/operations/events, its T-586 rule: nothing is
// sent while the tab is hidden). Every view is kept (one trader: a few hundred small events a day). A view the tab spent
// hidden is dropped (background timers make its timing meaningless). No cookie, token, query value or body is read or
// sent. The Desk (/orchestrator) is a framed page: its reads happen inside the frame and are not seen here.
// Retire: docs/SYSTEM_STATUS.md "Retire the dev perf capture".
import budget from '../../config/ui/perf-budget.json';
import {getDataHub} from './data-hub';
import {flush, recordEvent} from './telemetry';

export const CAPTURE = Object.freeze({settleQuietMs: 1000, minObserveMs: 10000, maxObserveMs: 60000,
  maxReadsPerView: 20, ...(budget.capture || {})});
const READ = /^\/(?:api|mia-backend)\//;
const CHUNK = new Set(['script', 'link', 'css']);   // resource initiators that are the page's own code and styles
const TICK_MS = 250;

/** The path of a data read worth timing, or null: same origin, /api/* or /mia-backend/*, never the telemetry itself.
 *  Only the pathname is returned: the query string and fragment are dropped here. */
export function readPath(url, origin = typeof window !== 'undefined' ? window.location.origin : 'http://localhost') {
  let u;
  try { u = new URL(String(url), origin); } catch { return null; }
  if (u.origin !== origin || !READ.test(u.pathname) || u.pathname.includes('/api/operations')) return null;
  return u.pathname;
}

/** End of the first busy period after viewStart (items {start, end}, ms on the performance clock: reads, hub answers,
 *  chunks, long tasks). The period begins at viewStart; an item joins while it starts within quietMs of the latest end
 *  so far (viewStart before any item). Returns the latest end in the period, or null when nothing started in time. */
export function busyEnd(items, viewStart, quietMs) {
  let edge = viewStart, end = null;
  for (const r of [...items].sort((a, b) => a.start - b.start)) {
    if (r.start < viewStart) continue;
    if (r.start > edge + quietMs) break;
    edge = Math.max(edge, r.end);
    end = Math.max(end ?? r.end, r.end);
  }
  return end;
}

/** The view's busy items: its reads, the hub's answers, chunks and long tasks. */
const busyItems = v => [...v.reads, ...v.other];

/** The paths of reads in flight that started inside the busy period (ending at `end`, or the view's start). */
export function pendingPaths(inflightRows, viewStart, end, quietMs) {
  const edge = (end ?? viewStart) + quietMs;
  return [...new Set(inflightRows.filter(r => r.start >= viewStart && r.start <= edge).map(r => r.path))];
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
const inflight = new Map();   // read id -> {start (performance clock), path}, reads started after the beacon loaded

function install() {
  installed = true;
  try {
    new PerformanceObserver(list => {
      if (!view) return;
      for (const e of list.getEntries()) {
        if (e.startTime < view.start) continue;
        const path = readPath(e.name), end = e.responseEnd || e.startTime + e.duration;
        if (path) view.reads.push({path, start: e.startTime, end, duration: e.duration, size: e.transferSize || e.encodedBodySize || 0});
        else if (CHUNK.has(e.initiatorType)) view.other.push({start: e.startTime, end});
      }
    }).observe({type: 'resource', buffered: true});
  } catch { /* no resource timing: settled time and reads stay unknown */ }
  try {
    new PerformanceObserver(list => {
      if (!view) return;
      for (const e of list.getEntries()) if (e.startTime >= view.start) view.other.push({start: e.startTime, end: e.startTime + e.duration});
    }).observe({type: 'longtask', buffered: true});
  } catch { /* no long-task timing (not Chromium): reads and chunks still count */ }
  const hub = getDataHub(), origin = performance.timeOrigin;
  if (hub && Number.isFinite(origin)) {
    hub.onServed((key, from, to) => {
      if (view && readPath(key)) view.other.push({start: from - origin, end: to - origin});
    });
  }
  const original = window.fetch;
  if (typeof original === 'function') {
    let next = 0;
    window.fetch = function timedFetch(input, init) {
      const path = readPath(typeof input === 'string' ? input : input?.url);
      const result = original.apply(this, arguments);
      if (path) {
        const id = ++next;
        inflight.set(id, {start: performance.now(), path});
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
  const end = busyEnd(busyItems(v), v.start, CAPTURE.settleQuietMs);
  const pending = pendingPaths([...inflight.values()], v.start, end, CAPTURE.settleQuietMs);
  const settled = !pending.length && now >= (end ?? v.start) + CAPTURE.settleQuietMs;
  // a view left (or cut at maxObserveMs) while still loading counts the time it was seen loading: a lower bound
  const settledMs = Math.round(settled ? (end === null ? 0 : end - v.start) : now - v.start);
  recordEvent('page_timing', {page: v.page, view: v.kind, settled, settled_ms: settledMs, reads_total: v.reads.length,
    reads: readRows(v.reads, CAPTURE.maxReadsPerView), ...(settled ? {} : {pending}), ...(leaving ? {left: true} : {})});
}

function tick() {
  const v = view;
  if (!v) return;
  if (document.hidden) { v.hidden = true; return; }
  const now = performance.now(), age = now - v.start;
  if (age >= CAPTURE.maxObserveMs) { finish(); return; }
  if (age < CAPTURE.minObserveMs) return;
  const end = busyEnd(busyItems(v), v.start, CAPTURE.settleQuietMs);
  const quiet = now >= (end ?? v.start) + CAPTURE.settleQuietMs;
  if (quiet && !pendingPaths([...inflight.values()], v.start, end, CAPTURE.settleQuietMs).length) finish();
}

/** A page view starts (the shell calls this on load and on every route change). The first view is the page load and is
 *  measured from navigation start; a route change from now. An unfinished earlier view is recorded as it stands. */
export function pageView(pathname) {
  if (typeof window === 'undefined' || typeof document === 'undefined') return;
  if (!installed) install();
  if (view) finish(true);
  const page = readPathless(pathname);
  view = {page, kind: views === 0 ? 'load' : 'route', start: views === 0 ? 0 : performance.now(), reads: [], other: [],
    hidden: Boolean(document.hidden)};
  views += 1;
  if (!timer) timer = setInterval(tick, TICK_MS);
}

/** The page's pathname only (no query, no fragment). */
function readPathless(pathname) {
  try { return new URL(String(pathname || '/'), 'http://localhost').pathname; } catch { return '/'; }
}
