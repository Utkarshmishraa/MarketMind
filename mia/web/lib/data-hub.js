// T-586 follow-up + T-1565 (owner 24 Oct, data-architecture review steps 2, 4, 5): ONE reader of the backends per
// browser, not per tab. Every MIA tab of this origin runs a hub; the hubs elect ONE leader over a BroadcastChannel with
// a heartbeat (the oldest VISIBLE tab; with every tab hidden, the oldest tab). The leader alone fetches (through the one
// conditional GET of desk-poll.js createReader: ETag 304s and list deltas) and broadcasts each answer; the other tabs
// keep the broadcast answers and read from them. The leader also holds the browser's ONE Orchestrator event stream
// (the orchestrator proxy's /api/orchestrator/events, T-1651) and relays its frames to every tab and to the framed Desk (serveFrames).
//
//   hub.read(url, {maxAgeMs, timeoutMs, signal}) -> Promise<body>
//       A poll (maxAgeMs > 0): an answer at most maxAgeMs old (fetched by any tab) is reused; otherwise the leader fetches
//       (one request per URL in flight for the whole browser). A follower whose leader does not answer in time fetches
//       itself. A one-off read (no maxAgeMs: a candle page, a detail read) is this tab's own request; `signal` cancels it.
//   hub.onData(fn(key, data, at)) -> off      a fresh answer for a key arrived (this tab's fetch or a broadcast)
//   hub.onEvent(fn(type, ev)) -> off          'change' | 'resync' | 'decision' frames ({data, lastEventId, stale keys})
//                                             and 'stream' ({open}) changes; the stale keys are already dropped
//   hub.dropAll()   the header's Refresh: every tab forgets its kept answers (the next read of each is a request)
//   hub.streamOpen(), hub.isLeader(), hub.stats(), hub.close(), hub.serveFrames(window)
//
// Hidden tabs never poll: the pollers above (React Query timers, the Desk poller) pause while their tab is hidden; an
// event-driven re-read (a change event) is not a poll and reaches a hidden tab through the leader's stream.
// Read-only GETs only. Nothing secret is stored: answers live in memory, never in storage.
import deskPoll from '../../orchestrator/dashboard/desk-poll.js';
import {backendFetch, BACKEND_WRITE_EVENT} from './api-client';
import {orchestratorBaseUrl} from './backend-transport';
import {MIA_REFRESH_EVENT} from './mia-refresh';

export const HUB_CHANNEL = 'mm-data-hub-v1';
// the one event map and safety interval (desk-poll.js) for the web's polls
export const {pushCovered, PUSH_SAFETY_MS} = deskPoll;
/** Push first (T-586): the period of a poll of `url` now: while this browser's event stream is open, a read an event
 * covers polls only every PUSH_SAFETY_MS (its event re-reads it at once); otherwise its own period. */
export function pollPeriod(url, ms) {
  const hub = getDataHub();
  return hub && hub.streamOpen() && pushCovered(String(url)) ? Math.max(ms, PUSH_SAFETY_MS) : ms;
}
export const BEAT_MS = 1000;         // heartbeat period (technical value)
export const PEER_TTL_MS = 3500;     // a tab silent this long has gone
export const JOIN_MS = 150;          // a new tab listens this long for older tabs before it opens the event stream
export const LEADER_WAIT_MS = 10000; // a follower whose leader has not answered by then fetches itself
const MAX_CACHED = 96;               // answers kept per tab (the oldest go first; a page reads a few dozen URLs)
const PROXY_API = /^\/mia-backend\/orchestrator(\/api\/(orchestrator|operations|market|providers)\/)/;

/** The browser-wide key of a GET: same-origin path + query; the web's proxy path and the Desk's path of one Orchestrator
 * read are the same key (both reach the same backend through this origin). */
export function canonicalKey(url, origin = '') {
  let u = String(url);
  if (origin && u.startsWith(origin)) u = u.slice(origin.length);
  return u.replace(PROXY_API, '$1');
}

/** T-1651: the browser's ONE Orchestrator event stream URL: the orchestrator proxy + desk-poll.js EVENTS_PATH. */
export const eventsUrl = () => `${orchestratorBaseUrl()}${deskPoll.EVENTS_PATH}`;

function errorFrom(e) {
  const err = new Error(e && e.message ? e.message : 'unavailable');
  if (e && e.status) err.status = e.status;
  if (e && e.detail) err.detail = e.detail;
  return err;
}

/**
 * env = {fetch, BroadcastChannel, EventSource, document, window, setTimeout, clearTimeout, setInterval, clearInterval,
 * now, id}. Missing BroadcastChannel = a hub of one tab (always the leader).
 */
export function createDataHub(env) {
  const T = env.setTimeout, C = env.clearTimeout, now = env.now || (() => Date.now());
  const doc = env.document || null, origin = env.origin || '';
  const startedAt = now();
  const id = env.id || `${startedAt.toString(36)}-${Math.random().toString(36).slice(2, 10)}`;
  const reader = deskPoll.createReader({fetch: env.fetch});
  const channel = typeof env.BroadcastChannel === 'function' ? new env.BroadcastChannel(HUB_CHANNEL) : null;
  const peers = new Map();            // id -> {at, startedAt, visible}
  const cache = new Map();            // key -> {data, at} or {error, at} (a failed poll is also one answer per period)
  const inflight = new Map();         // key -> Promise (this tab fetching)
  const waiting = new Map();          // key -> Set({minAt, resolve, reject, timer, url, opts})
  const dataFns = new Set(), eventFns = new Set();
  const st = {fetches: 0, broadcastsIn: 0, readsServed: 0, readsAsked: 0, fallbacks: 0, leaderChanges: 0};
  // a new tab reads at once as its own leader; the first beats (an answer to its hello) hand the lead to an older tab
  let leaderId = id, joined = !channel, stream = null, streamOpen = false, closed = false, beatTimer = null;

  const visible = () => !doc || doc.visibilityState !== 'hidden';
  const post = msg => { if (channel && !closed) { try { channel.postMessage(msg); } catch { /* channel closed */ } } };
  const emitData = (key, data, at) => { for (const fn of [...dataFns]) { try { fn(key, data, at); } catch { /* a listener */ } } };
  const emitEvent = (type, ev) => { for (const fn of [...eventFns]) { try { fn(type, ev); } catch { /* a listener */ } } };
  const isLeader = () => leaderId === id;

  function elect() {
    const t = now();
    for (const [pid, p] of peers) if (t - p.at > PEER_TTL_MS) peers.delete(pid);
    const all = [{id, startedAt, visible: visible()}, ...[...peers].map(([pid, p]) => ({id: pid, ...p}))];
    const pool = all.some(p => p.visible) ? all.filter(p => p.visible) : all;
    pool.sort((a, b) => a.startedAt - b.startedAt || (a.id < b.id ? -1 : a.id > b.id ? 1 : 0));
    const next = pool[0].id;
    if (next === leaderId) return;
    const was = isLeader();
    leaderId = next; st.leaderChanges += 1;
    if (isLeader() && !was) becomeLeader();
    if (!isLeader() && was) stepDown();
    for (const [key, set] of waiting) for (const w of set) ask(key, w);   // re-ask the new leader (or fetch: leader now)
  }

  // ── the one event stream (leader only) ─────────────────────────────────────────────────────────────────────────
  function setStream(open) {
    if (open === streamOpen) return;
    streamOpen = open;
    emitEvent('stream', {open});
  }
  function onFrame(type, ev) {
    const data = ev && ev.data, lastEventId = (ev && ev.lastEventId) || '';
    let stale = [];
    if (type === 'change') stale = deskPoll.changedUrls(data, [...new Set([...cache.keys(), ...inflight.keys(), ...waiting.keys()])]);
    if (type === 'resync') stale = [...cache.keys()];
    stale.forEach(k => cache.delete(k));
    post({t: 'event', type, data, lastEventId, stale, src: id});
    emitEvent(type, {data, lastEventId, stale});
  }
  function becomeLeader() {
    if (!joined || stream || typeof env.EventSource !== 'function' || closed) return;
    // T-1651: through the app's orchestrator proxy (the prefix every page reads through), not the framed old Desk's path
    stream = deskPoll.createEvents({setTimeout: T, clearTimeout: C, EventSource: env.EventSource, window: env.window || null,
      url: eventsUrl(),
      onHealth: open => { setStream(open); post({t: 'stream', open, src: id}); }});
    for (const type of ['change', 'resync', 'decision']) stream.on(type, ev => onFrame(type, ev));
  }
  function stepDown() {
    if (stream) { stream.close(); stream = null; }
  }

  // ── reads ──────────────────────────────────────────────────────────────────────────────────────────────────────
  function fresh(key, maxAgeMs) {
    const c = cache.get(key);
    return c && now() - c.at <= Math.max(0, Number(maxAgeMs) || 0) ? c : null;
  }
  function keep(key, entry) {
    cache.delete(key);
    cache.set(key, entry);
    while (cache.size > MAX_CACHED) cache.delete(cache.keys().next().value);
  }
  const answerOf = hit => (hit.error ? Promise.reject(errorFrom(hit.error)) : Promise.resolve(hit.data));
  function store(key, data, at) {
    const c = cache.get(key);
    if (c && c.at > at) return false;
    keep(key, {data, at});
    const set = waiting.get(key);
    if (set) for (const w of [...set]) if (at >= w.minAt) { set.delete(w); C(w.timer); w.resolve(data); }
    emitData(key, data, at);
    return true;
  }
  function fail(key, error, at) {
    const c = cache.get(key);
    if (!c || c.at <= at) keep(key, {error: {message: error.message, status: error.status, detail: error.detail}, at});
    const set = waiting.get(key);
    if (set) for (const w of [...set]) if (at >= w.minAt) { set.delete(w); C(w.timer); w.reject(errorFrom(error)); }
  }
  function fetchNow(key, url, timeoutMs, shared = true, signal = null) {
    if (shared && inflight.has(key)) return inflight.get(key);
    const controller = typeof AbortController === 'function' ? new AbortController() : null;
    const timer = controller ? T(() => controller.abort(), Math.max(1000, Number(timeoutMs) || 8000)) : null;
    if (signal && controller) signal.addEventListener('abort', () => controller.abort(), {once: true});   // a one-off read the caller cancels
    st.fetches += 1;
    const task = (async () => {
      try {
        const data = await reader.getJson(url, {key, ...(controller ? {signal: controller.signal} : {})});
        const at = now();
        if (shared) post({t: 'data', key, data, at});
        store(key, data, at);
        return data;
      } catch (e) {
        const err = e && e.name === 'AbortError' ? new Error(signal && signal.aborted ? 'aborted' : 'timed out') : errorFrom(e);
        const at = now();
        if (shared) post({t: 'fail', key, message: err.message, status: err.status || 0, detail: err.detail || '', at});
        fail(key, err, at);
        throw err;
      } finally {
        if (timer !== null) C(timer);
        if (inflight.get(key) === task) inflight.delete(key);
      }
    })();
    if (shared) inflight.set(key, task);
    return task;
  }
  function ask(key, w) {
    if (closed) return;
    if (isLeader()) { fetchNow(key, w.url, w.opts.timeoutMs).catch(() => { /* the waiter was told */ }); return; }
    st.readsAsked += 1;
    post({t: 'read', key, url: w.url, maxAgeMs: w.opts.maxAgeMs || 0, timeoutMs: w.opts.timeoutMs || 0, from: id});
  }
  async function read(url, opts = {}) {
    if (closed) throw new Error('unavailable');
    const key = canonicalKey(url, origin);
    // a one-off read (no age limit: a candle page, a detail read) is this tab's own; only polls are shared
    if (!(Number(opts.maxAgeMs) > 0)) return fetchNow(key, url, opts.timeoutMs, false, opts.signal || null);
    const hit = fresh(key, opts.maxAgeMs);
    if (hit) return answerOf(hit);
    if (isLeader()) return fetchNow(key, url, opts.timeoutMs);
    // a follower: the leader fetches (or answers from its own copy) and broadcasts; this tab waits for that answer
    return new Promise((resolve, reject) => {
      const w = {minAt: now() - Math.max(0, Number(opts.maxAgeMs) || 0), resolve, reject, url, opts, timer: null};
      w.timer = T(() => {                                  // the leader went quiet: read it ourselves
        const set = waiting.get(key); if (set) set.delete(w);
        st.fallbacks += 1;
        fetchNow(key, url, opts.timeoutMs).then(resolve, reject);
      }, LEADER_WAIT_MS);
      if (!waiting.has(key)) waiting.set(key, new Set());
      waiting.get(key).add(w);
      ask(key, w);
    });
  }

  // ── the channel ────────────────────────────────────────────────────────────────────────────────────────────────
  function beat() { post({t: 'beat', id, startedAt, visible: visible()}); }
  function onMessage(ev) {
    const m = ev && ev.data;
    if (!m || typeof m !== 'object' || m.id === id || m.from === id) return;
    if (m.t === 'hello' || m.t === 'beat') {
      peers.set(m.id, {at: now(), startedAt: Number(m.startedAt) || 0, visible: Boolean(m.visible)});
      if (m.t === 'hello') beat();
      elect();
      return;
    }
    if (m.t === 'bye') { peers.delete(m.id); elect(); return; }
    if (m.t === 'drop') { cache.clear(); return; }
    if (m.t === 'data') { st.broadcastsIn += 1; store(m.key, m.data, Number(m.at) || now()); return; }
    if (m.t === 'fail') { fail(m.key, {message: m.message, status: m.status, detail: m.detail}, Number(m.at) || now()); return; }
    if (m.t === 'read' && isLeader()) {
      st.readsServed += 1;
      const hit = fresh(m.key, m.maxAgeMs);
      if (hit && hit.error) post({t: 'fail', key: m.key, ...hit.error, at: hit.at});
      else if (hit) post({t: 'data', key: m.key, data: hit.data, at: hit.at});
      else fetchNow(m.key, m.url, m.timeoutMs).catch(() => { /* broadcast as 'fail' */ });
      return;
    }
    const fromLeader = !isLeader() && m.src === leaderId;   // a stepped-down leader's last frames are ignored
    if (m.t === 'stream' && fromLeader) { setStream(Boolean(m.open)); return; }
    if (m.t === 'event' && fromLeader) {
      (m.stale || []).forEach(k => cache.delete(k));
      emitEvent(m.type, {data: m.data, lastEventId: m.lastEventId || '', stale: m.stale || []});
    }
  }
  const onVisibility = () => { beat(); elect(); };
  const onLeave = () => { post({t: 'bye', id}); };

  if (channel) {
    channel.onmessage = onMessage;
    post({t: 'hello', id, startedAt, visible: visible()});
    beatTimer = env.setInterval(() => { beat(); elect(); }, BEAT_MS);
    T(() => { joined = true; elect(); if (isLeader()) becomeLeader(); }, JOIN_MS);
  } else {
    becomeLeader();
  }
  if (doc && typeof doc.addEventListener === 'function') doc.addEventListener('visibilitychange', onVisibility);
  if (env.window && typeof env.window.addEventListener === 'function') env.window.addEventListener('pagehide', onLeave);

  // ── the framed Desk (desk-poll.js createBridge) ───────────────────────────────────────────────────────────────
  function serveFrames(win) {
    const frames = new Set();
    const tell = msg => { for (const f of [...frames]) { try { if (f.closed) frames.delete(f); else f.postMessage(msg, win.location.origin); } catch { frames.delete(f); } } };
    const offEvents = onEvent((type, ev) => {
      if (type === 'stream') tell({mm: 'hub-stream', open: ev.open});
      else tell({mm: 'hub-event', type, data: ev.data, lastEventId: ev.lastEventId});
    });
    const onFrameMessage = ev => {
      const d = ev && ev.data;
      if (!d || typeof d !== 'object' || ev.origin !== win.location.origin || !ev.source || ev.source === win) return;
      if (d.mm === 'hub-stream?') { frames.add(ev.source); ev.source.postMessage({mm: 'hub-stream', open: streamOpen}, ev.origin); return; }
      if (d.mm !== 'hub-read') return;
      frames.add(ev.source);
      const reply = msg => { try { ev.source.postMessage({mm: 'hub-answer', rid: d.rid, ...msg}, ev.origin); } catch { /* the frame went away */ } };
      read(String(d.url), {maxAgeMs: Number(d.maxAgeMs) || 0}).then(data => reply({ok: true, data}),
        e => reply({ok: false, message: e.message, status: e.status || 0, detail: e.detail || ''}));
    };
    win.addEventListener('message', onFrameMessage);
    win.__MM_DATA_HUB__ = {v: 1};
    return () => { offEvents(); win.removeEventListener('message', onFrameMessage); delete win.__MM_DATA_HUB__; };
  }

  /** The header's Refresh: every tab of the browser forgets its kept answers, so the next read of each is fresh. */
  function dropAll() { cache.clear(); post({t: 'drop', from: id}); }
  function onData(fn) { dataFns.add(fn); return () => dataFns.delete(fn); }
  function onEvent(fn) { eventFns.add(fn); return () => eventFns.delete(fn); }
  function close() {
    if (closed) return;
    onLeave();
    closed = true;
    if (beatTimer !== null) env.clearInterval(beatTimer);
    stepDown();
    if (channel) { try { channel.close(); } catch { /* ignore */ } }
    if (doc && typeof doc.removeEventListener === 'function') doc.removeEventListener('visibilitychange', onVisibility);
    if (env.window && typeof env.window.removeEventListener === 'function') env.window.removeEventListener('pagehide', onLeave);
  }
  function stats() {
    return {...st, id, leader: leaderId, isLeader: isLeader(), peers: peers.size, cached: cache.size, streamOpen,
      stream: stream ? stream.stats() : null};
  }
  return {read, onData, onEvent, dropAll, streamOpen: () => streamOpen, isLeader, stats, close, serveFrames, id};
}

/**
 * The hub's clock: epoch milliseconds that only move forward (the page's time origin plus its monotonic clock), shared by
 * every tab within clock precision. Root cause of the 24 Oct client precheck (T-1431 / T-1594 specs): ages were measured
 * with Date.now(), so a wall clock that stands still (a fixed test clock) or steps back (an NTP correction, a resumed
 * laptop) made every kept answer, a failed read too, look fresh for ever: a re-read never reached the backend.
 */
export function hubClock(win = typeof window === 'undefined' ? null : window) {
  const perf = win && win.performance;
  return perf && Number.isFinite(perf.timeOrigin) && typeof perf.now === 'function'
    ? () => perf.timeOrigin + perf.now() : () => Date.now();
}

let browserHub = null;
/** Tests: forget this tab's hub (the next getDataHub() makes a fresh one). */
export function resetDataHub() { if (browserHub) browserHub.close(); browserHub = null; }
/** The hub of this tab (created on first use in a browser; null on the server). */
export function getDataHub() {
  if (typeof window === 'undefined') return null;
  if (!browserHub) {
    browserHub = createDataHub({fetch: backendFetch, BroadcastChannel: window.BroadcastChannel,
      EventSource: window.EventSource, document, window, origin: window.location.origin, now: hubClock(window),
      setTimeout: window.setTimeout.bind(window), clearTimeout: window.clearTimeout.bind(window),
      setInterval: window.setInterval.bind(window), clearInterval: window.clearInterval.bind(window)});
    browserHub.serveFrames(window);
    // the header's Refresh (lib/mia-refresh.js) reads fresh: registered first, so the kept answers are gone before any
    // page's own refresh listener re-reads
    window.addEventListener(MIA_REFRESH_EVENT, () => browserHub && browserHub.dropAll());
    // a write this tab made (api-client's BACKEND_WRITE_EVENT) can change any read: the next read of each is a request,
    // so the re-read after a write never gets the answer from before it (T-1594: a Day review mark vanished again)
    window.addEventListener(BACKEND_WRITE_EVENT, () => browserHub && browserHub.dropAll());
    window.__MM_HUB_STATS__ = () => browserHub.stats();   // diagnostics (tests and the console)
  }
  return browserHub;
}
