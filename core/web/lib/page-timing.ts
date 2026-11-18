// T-1661 dev perf capture (owner 24 Oct: "capture this automatically"): the real-user page timing beacon. Loaded by the
// shell after the first paint (dynamic import) only while the one switch is on: deploy/ops.conf PERF_CAPTURE_ENABLED,
// which the web server reports as /api/shell/machine perfCapture. Rule numbers: core/config/ui/perf-budget.json capture.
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
//   reads       every /api/* read this tab made during the view (PerformanceResourceTiming): path only (the
//               query and fragment are never kept), duration and size, the slowest per path, slowest first, at most
//               capture.maxReadsPerView
//   streams     T-2110 (live 28 Oct: "Stream read takes 15.4 s", "Charts takes 60.6 s to finish"): the long-lived streams
//               (lib/stream-paths.cjs, the one rule: the price stream, the decisions event stream, any EventSource or
//               text/event-stream answer) are never reads and never keep a view loading (their resource entry lasts as
//               long as the connection did). Each stream opened during the view is reported here as connection health:
//               {path, first_event_ms (from opening to its first event, null while none came), errors}, never judged
//               against a read budget.
// and queues ONE page_timing event through lib/telemetry.ts (POST /api/ideas/operations/events, its T-586 rule: nothing is
// sent while the tab is hidden). Every view is kept (one trader: a few hundred small events a day). A view the tab spent
// hidden is dropped (background timers make its timing meaningless). No cookie, token, query value or body is read or
// sent. The Desk (/ideas) is a framed page: its reads happen inside the frame and are not seen here.
// Retire: docs/ARCHITECTURE.md section 11 "Retire the dev perf capture".
import budget from '../../config/ui/perf-budget.json';
import {getDataHub} from './data-hub';
import {isStreamPath, isStreamType} from './stream-paths.cjs';
import {loadingReads} from './poll-repeat.cjs';   // T-1928 / T-2008: the one poll-repeat rule (also the probe's)
import {flush, recordEvent} from './telemetry';

type Span = {start: number; end: number};
type Read = Span & {path: string; duration: number; size: number};
type StreamRow = {path: string; start: number; firstEventAt: number | null; errors: number};
type View = {page: string; kind: 'load' | 'route'; start: number; reads: Read[]; other: Span[]; hidden: boolean};
type TimingEntry = {name: string; contentType?: string; initiatorType?: string};

export const CAPTURE = Object.freeze({settleQuietMs: 1000, minObserveMs: 10000, maxObserveMs: 60000,
  maxReadsPerView: 20, ...((budget.capture || {}) as Record<string, unknown>)});   // the budget file's numbers win
const READ = /^\/api\//;
const CHUNK = new Set(['script', 'link', 'css']);   // resource initiators that are the page's own code and styles
const TICK_MS = 250;

/** The path of a data read worth timing, or null: same origin, /api/*, never the telemetry itself.
 *  Only the pathname is returned: the query string and fragment are dropped here. */
export function readPath(url: unknown, origin: string = typeof window !== 'undefined' ? window.location.origin : 'http://localhost'): string | null {
  let u: URL;
  try { u = new URL(String(url), origin); } catch { return null; }
  if (u.origin !== origin || !READ.test(u.pathname) || u.pathname.includes('/api/ideas/operations')) return null;
  return u.pathname;
}

/** What a resource entry is for the view: {kind: 'read' | 'stream' | 'chunk', path} or null (not timed). A stream (the
 *  one rule, lib/stream-paths.cjs, or a path this tab saw answer as a stream) is never a read. */
export function entryKind(e: TimingEntry, streamSeen: Set<string> = new Set(), origin?: string): {kind: 'stream' | 'read' | 'chunk'; path: string | null} | null {
  const path = readPath(e.name, origin);
  if (path) {
    const stream = isStreamPath(path) || isStreamType(e.contentType) || streamSeen.has(path);
    return {kind: stream ? 'stream' : 'read', path};
  }
  return CHUNK.has(e.initiatorType as string) ? {kind: 'chunk', path: null} : null;
}

/** Connection health of the streams opened at or after viewStart (rows {path, start, firstEventAt, errors}): one row per
 *  path (its latest opening), first_event_ms from opening to the first event (null while none came), by path. */
export function streamRows(rows: readonly StreamRow[], viewStart: number) {
  const by = new Map<string, StreamRow>();
  for (const r of rows) if (r.start >= viewStart && (!by.has(r.path) || (by.get(r.path) as StreamRow).start <= r.start)) by.set(r.path, r);
  return [...by.values()].sort((a, b) => a.path.localeCompare(b.path)).map(r => ({path: r.path,
    first_event_ms: r.firstEventAt == null ? null : Math.round(r.firstEventAt - r.start), errors: r.errors}));
}

/** End of the first busy period after viewStart (items {start, end}, ms on the performance clock: reads, hub answers,
 *  chunks, long tasks). The period begins at viewStart; an item joins while it starts within quietMs of the latest end
 *  so far (viewStart before any item). Returns the latest end in the period, or null when nothing started in time. */
export function busyEnd(items: readonly Span[], viewStart: number, quietMs: number): number | null {
  let edge = viewStart, end: number | null = null;
  for (const r of [...items].sort((a, b) => a.start - b.start)) {
    if (r.start < viewStart) continue;
    if (r.start > edge + quietMs) break;
    edge = Math.max(edge, r.end);
    end = Math.max(end ?? r.end, r.end);
  }
  return end;
}

/** The view's busy items: its loading reads, the hub's answers, chunks and long tasks. */
const busyItems = (v: View): Span[] => [...(loadingReads(v.reads) as Span[]), ...v.other];

/** The paths of reads in flight that started inside the busy period (ending at `end`, or the view's start). */
export function pendingPaths(inflightRows: ReadonlyArray<{start: number; path: string}>, viewStart: number, end: number | null, quietMs: number): string[] {
  const edge = (end ?? viewStart) + quietMs;
  return [...new Set(inflightRows.filter(r => r.start >= viewStart && r.start <= edge).map(r => r.path))];
}

/** The reads of a view grouped by path: the slowest of each, its count, slowest first, at most `max`. */
type ReadRow = {path: string; duration_ms: number; size_bytes: number; count: number};
export function readRows(reads: readonly Read[], max: number): ReadRow[] {
  const by = new Map<string, ReadRow>();
  for (const r of reads) {
    const row = by.get(r.path);
    if (!row) by.set(r.path, {path: r.path, duration_ms: r.duration, size_bytes: r.size, count: 1});
    else { row.count += 1; if (r.duration > row.duration_ms) { row.duration_ms = r.duration; row.size_bytes = r.size; } }
  }
  return [...by.values()].sort((a, b) => b.duration_ms - a.duration_ms).slice(0, max)
    .map(r => ({...r, duration_ms: Math.round(r.duration_ms)}));
}

let view: View | null = null, timer: ReturnType<typeof setInterval> | null = null, installed = false, views = 0;
const inflight = new Map<number, {start: number; path: string}>();   // read id -> {start (performance clock), path}, reads started after the beacon loaded
const streamSeen = new Set<string>(); // paths this tab saw answer as a stream (text/event-stream) though not on the list
const streams: StreamRow[] = [];           // {path, start, firstEventAt, errors}: the streams opened after the beacon loaded
const MAX_STREAMS = 50;

/** A stream opened now: its health row (time to first event, errors), kept for streamRows. */
function openStream(path: string): StreamRow {
  const row: StreamRow = {path, start: performance.now(), firstEventAt: null, errors: 0};
  streams.push(row);
  if (streams.length > MAX_STREAMS) streams.shift();
  return row;
}
const firstEvent = (row: StreamRow): void => { if (row.firstEventAt == null) row.firstEventAt = performance.now(); };

function install(): void {
  installed = true;
  try {
    new PerformanceObserver(list => {
      if (!view) return;
      for (const e of list.getEntries()) {
        if (e.startTime < view.start) continue;
        const r = e as PerformanceResourceTiming;
        const what = entryKind(r, streamSeen), end = r.responseEnd || e.startTime + e.duration;
        if (what?.kind === 'read') view.reads.push({path: what.path as string, start: e.startTime, end, duration: e.duration, size: r.transferSize || r.encodedBodySize || 0});
        else if (what?.kind === 'chunk') view.other.push({start: e.startTime, end});
      }
    }).observe({type: 'resource', buffered: true});
  } catch { /* no resource timing: settled time and reads stay unknown */ }
  try {
    new PerformanceObserver(list => {
      if (!view) return;
      for (const e of list.getEntries()) if (e.startTime >= (view as View).start) (view as View).other.push({start: e.startTime, end: e.startTime + e.duration});
    }).observe({type: 'longtask', buffered: true});
  } catch { /* no long-task timing (not Chromium): reads and chunks still count */ }
  const hub = getDataHub(), origin = performance.timeOrigin;
  if (hub && Number.isFinite(origin)) {
    hub.onServed((key: string, from: number, to: number) => {
      const path = readPath(key);
      if (view && path && !isStreamPath(path)) view.other.push({start: from - origin, end: to - origin});
    });
  }
  const original = window.fetch;
  if (typeof original === 'function') {
    let next = 0;
    window.fetch = function timedFetch(this: unknown, input: RequestInfo | URL, init?: RequestInit) {
      const path = readPath(typeof input === 'string' ? input : (input as Request)?.url);
      // eslint-disable-next-line prefer-rest-params
      const result = original.apply(this, arguments as unknown as [RequestInfo | URL, RequestInit?]);
      if (path && isStreamPath(path)) {
        // a stream read with fetch: connection health only (its headers are its first event), never a read in flight
        const row = openStream(path), mark = () => firstEvent(row), fail = () => { row.errors += 1; };
        Promise.resolve(result).then(mark, fail);
      } else if (path) {
        const id = ++next;
        inflight.set(id, {start: performance.now(), path});
        const done = () => { inflight.delete(id); };
        Promise.resolve(result).then((response: Response) => {
          // an answer that turns out to be a stream stops counting at its headers, and its path is a stream from now on
          if (isStreamType(response?.headers?.get?.('content-type'))) { streamSeen.add(path); firstEvent(openStream(path)); }
          done();
        }, done);
      }
      return result;
    };
  }
  const NativeEventSource = window.EventSource;
  if (typeof NativeEventSource === 'function') {
    // every EventSource is a stream: its time to first event and its errors are its health (statics such as CLOSED
    // are inherited, so callers comparing readyState keep working)
    window.EventSource = class TimedEventSource extends NativeEventSource {
      constructor(url: string | URL, init?: EventSourceInit) {
        super(url, init);
        const row = openStream(readPath(url) || readPathless(url));
        this.addEventListener('message', () => firstEvent(row));
        this.addEventListener('error', () => { row.errors += 1; });
      }
    };
  }
  document.addEventListener('visibilitychange', () => { if (document.hidden && view) view.hidden = true; });
  window.addEventListener('pagehide', () => { finish(true); flush({keepalive: true}); });
}

function finish(leaving = false): void {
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
    reads: readRows(v.reads, CAPTURE.maxReadsPerView), streams: streamRows(streams, v.start), ...(settled ? {} : {pending}), ...(leaving ? {left: true} : {})});
}

function tick(): void {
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
export function pageView(pathname: unknown): void {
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
function readPathless(pathname: unknown): string {
  try { return new URL(String(pathname || '/'), 'http://localhost').pathname; } catch { return '/'; }
}
