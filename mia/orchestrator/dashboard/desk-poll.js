"use strict";
// T-389.1 (docs/designs/T-389-orchestrator-desk-redesign.md, section 12): ONE shared poller per source URL.
// Read-only GETs only: nothing here approves, orders, writes or hides anything.
//
// API (window.MIA_DESK_POLL; loaded by index.html before every script that polls):
//
//   const stop = MIA_DESK_POLL.subscribe(url, intervalMs, onData, onError, opts?)
//     url         the source key and, by default, the GET target (getJson below). Subscribers to the SAME url share one
//                 timer and one in-flight request.
//     intervalMs  wanted period; the source runs at the SHORTEST period of its subscribers (floor 1000 ms). T-586 push
//                 first: while the event stream is open, a source an event names (CHANGE_PATHS) runs at least
//                 PUSH_SAFETY_MS apart (the event re-reads it at once; the poll is only the safety net).
//     onData(data)    called after every successful load (also with the cached payload, once, when you join a source that
//                     already has one). A throwing callback never affects the other subscribers.
//     onError(error)  called after every failed load (optional). The last good payload is NOT re-sent: nothing is inferred.
//     opts.load(url, {maxAgeMs})  async loader replacing the default GET (use it for a date-dependent query or a custom
//                     parser). The first subscriber's loader is the source's loader; later ones are ignored.
//     opts.delayMs    when this subscription starts the source: first load after this delay (default 0 = at once). A later
//                     subscriber without a delay that joins before that first load starts it at once (T-966).
//     opts.whileHidden  the source must reach a user who is on another tab (alerts-fx.js CRITICAL stop alerts, the tab
//                     title). While the tab is hidden it keeps polling ONLY when the event stream is not open; with the
//                     stream open it polls nothing and an event naming it re-reads it (T-586 follow-up: hidden tabs never
//                     poll while push works). Default false: hidden = no request at all.
//     returns stop(): removes this subscriber; the last one out stops the timer. Calling it twice is harmless.
//
//   MIA_DESK_POLL.refreshNow(url) -> Promise
//     loads the source now (also while hidden) and resets its timer. If a request is in flight, ONE follow-up load runs
//     right after it (never two requests at once) and the promise settles after that follow-up. Unknown url: resolves.
//
//   MIA_DESK_POLL.getJson(url) -> Promise<body>  the ONE conditional GET of the Desk and the web app (createReader below):
//     T-1564 the last ETag + body per url (memory only) sent back as If-None-Match, a 304 = the last body again; T-1565 a
//     list read whose answer named an X-Delta-Cursor is asked `since=<cursor>` and a delta answer is merged into the kept
//     body (mergeDelta); a delta against another cursor or a merge that cannot complete is a full reload.
//   MIA_DESK_POLL.changedUrls(changeEventData) -> the subscribed source urls a T-586 'change' event names (CHANGE_PATHS)
//   MIA_DESK_POLL.stats() -> {url: {subscribers, requests, errors, paused, intervalMs, notModified}} (diagnostics and tests)
//   MIA_DESK_POLL.create(env) -> a fresh poller; env = {setTimeout, clearTimeout, document, fetch, reader} (node tests).
//
// T-586 follow-up (one poller per browser): inside the web app's Desk page this file runs in a frame. It then asks the
// web shell (postMessage, createBridge) for every read: the shell's data hub (mia/web/lib/data-hub.js) answers from the
// one leader tab of the browser, which fetches and broadcasts, and the shell's one event stream is relayed here. The
// stand-alone Desk (no shell around it) reads and listens itself, as before.
//
// Behaviour:
//   - no overlapping requests per source; a timer is armed only after the previous load settled;
//   - document.hidden: sources stop their timers (zero requests; whileHidden ones only while the stream is down); on
//     visibilitychange back to visible each paused source loads ONCE at once and resumes its period;
//   - errors back off: period x 2, x 4, ... up to 5 minutes (never shorter than the period); the first success resets it.
(function (root) {
  const MIN_INTERVAL_MS = 1000, MAX_BACKOFF_MS = 300000;
  // T-586 follow-up: the safety poll of an event-covered source while the stream is open (technical value, no market rule)
  const PUSH_SAFETY_MS = 120000;
  // T-586 (docs/ORCHESTRATOR_EVENTS.md): which reads a 'change' event makes stale, by URL (the ONE map: the Desk, the web
  // hub and the Charts list all use it). T-1380: /monitor is re-read on monitor_changed only. decision_recorded is
  // trade-alarm.js's own 'decision' frame; position_changed re-reads the personal positions (the monitor follows with
  // its own monitor_changed). Unknown types name nothing.
  const IDEAS = /\/api\/orchestrator\/ideas(\/top)?(\?|$)/;
  const CHANGE_PATHS = Object.freeze({
    new_idea: [IDEAS], idea_state_changed: [IDEAS], inbox_changed: [/\/api\/orchestrator\/inbox(\?|$)/],
    alert_raised: [/\/api\/orchestrator\/alerts\/history(\?|$)/], alert_acked: [/\/api\/orchestrator\/alerts\/acks(\?|$)/],
    position_changed: [/\/api\/(tracker|orchestrator)\/personal\/positions(\?|$)/],
    monitor_changed: [/\/api\/orchestrator\/monitor(\?|$)/], decision_recorded: []});
  const ALL_CHANGE = Object.values(CHANGE_PATHS).flat();
  const pushCovered = url => ALL_CHANGE.some(re => re.test(String(url)));
  function changeType(raw) {
    let c = raw;
    if (typeof raw === 'string') { try { c = JSON.parse(raw); } catch { return null; } }
    const type = c && typeof c === 'object' ? c.type : null;
    return Object.prototype.hasOwnProperty.call(CHANGE_PATHS, type) ? type : null;
  }
  /** The urls of `urls` a 'change' event's data names (none for an unknown or broken hint). */
  function changedUrls(raw, urls) {
    const type = changeType(raw);
    return type ? [...urls].filter(u => CHANGE_PATHS[type].some(re => re.test(String(u)))) : [];
  }

  // T-1565: a delta answer {top-level fields..., delta: {base, cursor, id, changed, removed, order}} merged into the
  // previous whole body: the kept rows by id, the changed rows replacing theirs, in the new order. A row the delta names
  // but neither side holds means the bodies do not belong together: it throws and the caller reloads in full.
  function mergeDelta(previous, answer) {
    const d = answer.delta, rows = new Map();
    for (const r of (previous && previous.items) || []) rows.set(r[d.id], r);
    for (const r of d.changed || []) rows.set(r[d.id], r);
    const out = {};
    for (const k of Object.keys(answer)) if (k !== 'delta') out[k] = answer[k];
    out.items = (d.order || []).map(id => {
      if (!rows.has(id)) throw new Error('delta merge incomplete');
      return rows.get(id);
    });
    return out;
  }
  const withSince = (url, cursor) => `${url}${url.includes('?') ? '&' : '?'}since=${encodeURIComponent(cursor)}`;
  const header = (r, name) => (r && r.headers && typeof r.headers.get === 'function' ? r.headers.get(name) : null);

  // The ONE conditional GET (T-1564 ETag, T-1565 delta): env = {fetch}. getJson(url, {signal, key}) -> body; a non-2xx
  // answer throws Error(`HTTP <status>`) with .status and .detail (the body's detail text when it has one). `key` (default
  // the url) names the read: the web hub passes one key for the Desk's path and the web's proxy path of the same read, so
  // their ETag and delta cursor are one.
  function createReader(env) {
    const validators = new Map();   // key -> {etag, cursor, data, notModified}
    const MAX_VALIDATORS = 64;
    async function getJson(url, opts) {
      const fetchFn = env.fetch || root.fetch;
      url = String(url);
      const key = String((opts && opts.key) || url);
      const memo = validators.get(key);
      const headers = {Accept: 'application/json'};
      if (memo && memo.etag) headers['If-None-Match'] = memo.etag;
      const target = memo && memo.cursor ? withSince(url, memo.cursor) : url;
      const init = {headers, cache: 'no-store'};
      if (opts && opts.signal) init.signal = opts.signal;
      const r = await fetchFn(target, init);
      if (r.status === 304 && memo) { memo.notModified += 1; return memo.data; }
      if (!r.ok) {
        const err = new Error(`HTTP ${r.status}`);
        err.status = r.status;
        try { const b = await r.json(); if (b && b.detail) err.detail = String(b.detail); } catch { /* no JSON body */ }
        throw err;
      }
      let data = await r.json();
      if (data && typeof data === 'object' && data.delta) {
        try {
          if (!memo || data.delta.base !== memo.cursor) throw new Error('delta against another cursor');
          data = mergeDelta(memo.data, data);
        } catch {
          validators.delete(key);   // full reload: no validator, no cursor
          return getJson(url, opts);
        }
      }
      const etag = header(r, 'ETag'), cursor = header(r, 'X-Delta-Cursor');
      validators.delete(key);
      if (etag || cursor) {
        validators.set(key, {etag, cursor, data, notModified: memo ? memo.notModified : 0});
        if (validators.size > MAX_VALIDATORS) validators.delete(validators.keys().next().value);
      }
      return data;
    }
    return {getJson, notModified: url => (validators.get(String(url)) || {}).notModified || 0};
  }

  function create(env) {
    const T = env.setTimeout, C = env.clearTimeout, doc = env.document || null;
    const sources = new Map();
    const reader = env.reader || createReader(env);
    let pushHealthy = false;
    const isHidden = () => Boolean(doc && doc.hidden);
    const report = e => { try { if (root.console) root.console.error('desk-poll subscriber failed', e); } catch { /* ignore */ } };
    const safe = (fn, arg) => { if (typeof fn !== 'function') return; try { fn(arg); } catch (e) { report(e); } };
    const getJson = (url, opts) => reader.getJson(url, opts);
    const defaultLoad = (url, opts) => getJson(url, opts);

    const basePeriod = src => Math.max(MIN_INTERVAL_MS, Math.min(...[...src.subs].map(s => s.intervalMs)));
    const period = src => (pushHealthy && src.covered ? Math.max(PUSH_SAFETY_MS, basePeriod(src)) : basePeriod(src));
    const nextDelay = src => (src.errors ? Math.min(Math.max(MAX_BACKOFF_MS, period(src)), period(src) * 2 ** Math.min(src.errors, 10)) : period(src));
    const wakes = src => [...src.subs].some(s => s.whileHidden);
    const pausedByHidden = src => isHidden() && (!wakes(src) || pushHealthy);

    function clear(src) { if (src.timer !== null) { C(src.timer); src.timer = null; } }
    function schedule(src, ms) {
      clear(src);
      if (!src.subs.size || src.inflight) return;
      if (pausedByHidden(src)) { src.paused = true; return; }
      src.paused = false;
      src.timer = T(() => {
        src.timer = null;
        if (pausedByHidden(src)) { src.paused = true; return; }
        run(src);
      }, ms);
    }
    function run(src) {
      if (src.inflight) { src.again = true; return src.inflight; }
      clear(src);
      src.paused = false;
      src.requests += 1;
      const once = (async () => {
        let ok = false, data, error;
        // maxAgeMs: in the web shell's frame an answer another tab fetched within 80 % of the period is reused
        try { data = await src.load(src.url, {maxAgeMs: Math.floor(period(src) * 0.8)}); ok = true; } catch (e) { error = e; }
        if (ok) {
          src.errors = 0; src.data = data; src.hasData = true;
          for (const s of [...src.subs]) safe(s.onData, data);
        } else {
          src.errors += 1;
          for (const s of [...src.subs]) safe(s.onError, error);
        }
      })();
      src.inflight = once.then(() => {
        src.inflight = null;
        if (src.again && src.subs.size) { src.again = false; return run(src); }
        src.again = false;
        schedule(src, nextDelay(src));
      });
      return src.inflight;
    }

    function subscribe(url, intervalMs, onData, onError, opts) {
      const o = opts || {};
      url = String(url);
      let src = sources.get(url);
      if (!src) {
        src = {url, subs: new Set(), timer: null, inflight: null, again: false, errors: 0, requests: 0, paused: false,
          data: undefined, hasData: false, covered: pushCovered(url), load: typeof o.load === 'function' ? o.load : defaultLoad};
        sources.set(url, src);
      }
      const wasIdle = src.subs.size === 0;
      const sub = {intervalMs: Number(intervalMs) > 0 ? Number(intervalMs) : 15000, onData, onError, whileHidden: Boolean(o.whileHidden)};
      src.subs.add(sub);
      if (wasIdle) {
        const delay = Math.max(0, Number(o.delayMs) || 0);
        if (src.inflight) { /* a load is running: it re-arms the timer when it settles */ }
        else if (delay > 0) schedule(src, delay);
        else if (pausedByHidden(src)) src.paused = true;
        else run(src);
      } else {
        if (src.hasData) Promise.resolve().then(() => { if (src.subs.has(sub)) safe(sub.onData, src.data); });
        if (src.paused && !pausedByHidden(src)) run(src);           // a whileHidden subscriber joined a paused source
        // T-966: a subscriber without a delay that joins a source still waiting for its DELAYED first load (alerts-fx.js
        // subscribes the desk's /monitor with delayMs 1500 and, loaded first from cache, held the desk's first read back
        // 1.5 s) starts that first load now. Only a never-loaded source: an error backoff or a period is never shortened.
        else if (!src.requests && !src.inflight && !(Number(o.delayMs) > 0) && !pausedByHidden(src)) run(src);
      }
      let done = false;
      return function unsubscribe() {
        if (done) return;
        done = true;
        src.subs.delete(sub);
        if (!src.subs.size) { clear(src); src.paused = false; src.again = false; }
        else if (pausedByHidden(src) && src.timer !== null) { clear(src); src.paused = true; }
      };
    }
    function refreshNow(url, opts) {
      const src = sources.get(String(url));
      if (!src || !src.subs.size) return Promise.resolve();
      // T-586: a paused source loads on return anyway, except one that must reach a hidden user (whileHidden): the
      // event is its wake-up while the stream replaces its hidden poll
      if (opts && opts.unlessPaused && pausedByHidden(src) && !wakes(src)) return Promise.resolve();
      return run(src);
    }
    // T-586 'resync': every source with a subscriber loads once now; sources paused by a hidden tab load on return instead
    function refreshAll() {
      return Promise.all([...sources.values()].filter(src => src.subs.size && !pausedByHidden(src)).map(run));
    }
    function onVisibility() {
      for (const src of sources.values()) {
        if (!src.subs.size) continue;
        if (isHidden()) { if (pausedByHidden(src) && src.timer !== null) { clear(src); src.paused = true; } }
        else if (src.paused) run(src);                              // one immediate refresh on return
      }
    }
    if (doc && typeof doc.addEventListener === 'function') doc.addEventListener('visibilitychange', onVisibility);
    /** T-586 follow-up: the event stream opened (true) or went away (false): covered sources stretch or come back. */
    function setPushHealthy(healthy) {
      healthy = Boolean(healthy);
      if (healthy === pushHealthy) return;
      pushHealthy = healthy;
      for (const src of sources.values()) {
        if (!src.subs.size || src.inflight) continue;
        if (src.paused && !pausedByHidden(src)) { run(src); continue; }   // stream down: a hidden whileHidden source polls again
        if (src.timer !== null || src.paused) schedule(src, nextDelay(src));
      }
    }
    function stats() {
      const out = {};
      for (const src of sources.values()) {
        out[src.url] = {subscribers: src.subs.size, requests: src.requests, errors: src.errors, paused: src.paused,
          intervalMs: src.subs.size ? period(src) : null, notModified: reader.notModified(src.url)};
      }
      return out;
    }
    const urls = () => [...sources.keys()].filter(u => sources.get(u).subs.size);
    return {subscribe, refreshNow, refreshAll, stats, getJson, setPushHealthy,
      changedUrls: raw => changedUrls(raw, urls()), pushHealthy: () => pushHealthy};
  }

  // ── T-586: the ONE Orchestrator event stream of the page (docs/ORCHESTRATOR_EVENTS.md) ─────────────────────────────
  // An event only says WHAT changed; the data still comes from the polls above (refreshNow), so there is no second fetch
  // engine. MIA_DESK_POLL.events:
  //   on(type, fn) -> off()   listen to 'change', 'resync', 'decision' (or 'open' / 'error'); the first listener opens the
  //                           connection. fn gets the MessageEvent; a throwing listener never affects the others.
  //   state() -> 'open' | 'connecting' | 'closed';  stats() -> {connects, frames, errors, listeners, state}
  //   facade() -> an EventSource-shaped object on the shared connection (addEventListener / removeEventListener / close,
  //               onopen / onmessage / onerror, readyState). Used by trade-alarm.js via MIA_DESK_POLL.events.facade()
  //               so the page holds one connection, not two (R-110).
  // Behaviour: the browser's EventSource reconnects by itself (with Last-Event-ID); when it gives up (readyState CLOSED, e.g.
  // a 404 or a proxy that does not stream) this retries after 3 s, 6 s, ... up to 60 s. pagehide closes the connection,
  // pageshow reopens it when someone still listens. Polling never depends on it. env.onHealth(open) is told when the
  // connection opens (true) and when it errors or closes (false): the poller's push-first cadence follows it.
  // env.url (T-1651): the stream's URL; the old Desk keeps its own path (the default), the web app's data hub passes its
  // orchestrator proxy URL.
  const EVENTS_PATH = '/api/orchestrator/events';
  function createEvents(env) {
    const T = env.setTimeout, C = env.clearTimeout, ES = env.EventSource, win = env.window || null;
    const url = env.url ? String(env.url) : EVENTS_PATH;
    const handlers = new Map(), attached = new WeakMap();
    const st = {connects: 0, frames: 0, errors: 0};
    let es = null, retryT = null, retries = 0, hidden = false;
    const health = open => { try { if (typeof env.onHealth === 'function') env.onHealth(open); } catch { /* ignore */ } };
    const listening = () => [...handlers.values()].some(s => s.size);
    const report = e => { try { if (root.console) root.console.error('desk events listener failed', e); } catch { /* ignore */ } };
    function dispatch(type, ev) { for (const fn of [...(handlers.get(type) || [])]) { try { fn(ev); } catch (e) { report(e); } } }
    function attach(type) {
      if (!es || type === 'open' || type === 'error') return;
      const done = attached.get(es); if (done.has(type)) return; done.add(type);
      const s = es;
      s.addEventListener(type, ev => { if (es !== s) return; st.frames += 1; retries = 0; dispatch(type, ev); });   // a dead connection never delivers
    }
    function open() {
      if (es || hidden || !ES || !listening()) return;
      if (retryT !== null) { C(retryT); retryT = null; }
      let s;
      try { s = new ES(url); } catch (e) { st.errors += 1; retry(); return; }
      es = s; st.connects += 1; attached.set(s, new Set());
      s.onopen = ev => { if (es === s) { retries = 0; health(true); dispatch('open', ev); } };
      s.onerror = ev => {
        if (es !== s) return;
        st.errors += 1; health(false); dispatch('error', ev);
        if (s.readyState === 2) { es = null; retry(); }                // the browser gave up: retry later, polls carry on
      };
      for (const type of handlers.keys()) attach(type);
      if (s.readyState === 1) health(true);                           // a relayed stream may already be open
    }
    function retry() {
      if (retryT !== null || hidden || !listening()) return;
      const ms = Math.min(60000, 3000 * 2 ** Math.min(retries, 5)); retries += 1;
      retryT = T(() => { retryT = null; open(); }, ms);
    }
    function close() {
      if (retryT !== null) { C(retryT); retryT = null; }
      if (es) { const s = es; es = null; health(false); try { s.close(); } catch { /* ignore */ } }
    }
    function on(type, fn) {
      type = String(type);
      if (!handlers.has(type)) handlers.set(type, new Set());
      const set = handlers.get(type), entry = ev => fn(ev);
      set.add(entry);
      if (es) attach(type); else open();
      let done = false;
      return function off() {
        if (done) return; done = true; set.delete(entry);
        if (!listening()) close();
      };
    }
    const state = () => (es ? (es.readyState === 1 ? 'open' : 'connecting') : 'closed');
    function facade() {
      const offs = new Map(), props = {};
      let closed = false;
      const f = {
        url, withCredentials: false, CONNECTING: 0, OPEN: 1, CLOSED: 2,
        get readyState() { return closed ? 2 : es ? es.readyState : 0; },
        addEventListener(type, fn) {
          if (closed || typeof fn !== 'function') return;
          const key = `${type}\u0000`; if (!offs.has(key)) offs.set(key, new Map());
          if (!offs.get(key).has(fn)) offs.get(key).set(fn, on(type, fn));
        },
        removeEventListener(type, fn) { const m = offs.get(`${type}\u0000`); if (m && m.has(fn)) { m.get(fn)(); m.delete(fn); } },
        close() { closed = true; for (const m of offs.values()) for (const off of m.values()) off(); offs.clear(); for (const k of Object.keys(props)) { props[k](); delete props[k]; } },
      };
      for (const [prop, type] of [['onopen', 'open'], ['onmessage', 'message'], ['onerror', 'error']]) {
        let value = null;
        Object.defineProperty(f, prop, {get: () => value, set: fn => { if (props[prop]) { props[prop](); delete props[prop]; } value = typeof fn === 'function' ? fn : null; if (value && !closed) props[prop] = on(type, value); }});
      }
      return f;
    }
    if (win && typeof win.addEventListener === 'function') {
      win.addEventListener('pagehide', () => { hidden = true; close(); });
      win.addEventListener('pageshow', () => { hidden = false; retries = 0; open(); });
    }
    function stats() { return {...st, listeners: [...handlers.values()].reduce((n, s) => n + s.size, 0), state: state()}; }
    return {on, state, stats, facade, close};
  }

  // T-586 coalescing: add(keys) collects keys; ONE run(Set of keys) fires delayMs after the FIRST add of a burst (a fixed
  // window, so a steady stream of events still refreshes every delayMs instead of never). env = {setTimeout, clearTimeout}.
  function coalescer(run, delayMs, env) {
    const T = env.setTimeout, C = env.clearTimeout, keys = new Set();
    let timer = null;
    function flush() {
      if (timer !== null) { C(timer); timer = null; }
      if (!keys.size) return;
      const batch = new Set(keys); keys.clear();
      try { run(batch); } catch (e) { try { if (root.console) root.console.error('desk events refresh failed', e); } catch { /* ignore */ } }
    }
    function add(list) {
      for (const k of list || []) if (k != null) keys.add(k);
      if (keys.size && timer === null) timer = T(flush, Math.max(0, Number(delayMs) || 0));
    }
    function cancel() { if (timer !== null) { C(timer); timer = null; } keys.clear(); }
    return {add, flush, cancel, pending: () => new Set(keys)};
  }

  // ── T-586 follow-up: the frame side of the web shell's data hub (mia/web/lib/data-hub.js serveFrames) ─────────────
  // Used only when the parent page is the web shell on this origin and has a hub (window.__MM_DATA_HUB__, set before the
  // shell renders the Desk frame). Messages (same origin only): frame -> shell {mm: 'hub-read', v: 1, rid, url, maxAgeMs},
  // {mm: 'hub-stream?', v: 1}; shell -> frame {mm: 'hub-answer', rid, ok, data | message, status, detail},
  // {mm: 'hub-stream', open} and {mm: 'hub-event', type, data, lastEventId} (the shell's one event stream, relayed).
  const ANSWER_WAIT_MS = 20000;
  function createBridge(env) {
    const win = env.window, parent = env.parent, origin = env.origin, T = env.setTimeout, C = env.clearTimeout;
    let rid = 0, streamOpen = false;
    const pending = new Map(), streams = new Set();
    win.addEventListener('message', ev => {
      if (ev.source !== parent || ev.origin !== origin) return;
      const d = ev.data;
      if (!d || typeof d !== 'object') return;
      if (d.mm === 'hub-answer') {
        const p = pending.get(d.rid); if (!p) return;
        pending.delete(d.rid); C(p.timer);
        if (d.ok) p.resolve(d.data);
        else { const e = new Error(d.message || 'unavailable'); if (d.status) e.status = d.status; if (d.detail) e.detail = d.detail; p.reject(e); }
        return;
      }
      if (d.mm === 'hub-stream') { streamOpen = Boolean(d.open); for (const s of streams) s._state(streamOpen); return; }
      if (d.mm === 'hub-event') for (const s of streams) s._emit(String(d.type || 'message'), {data: d.data, lastEventId: d.lastEventId || ''});
    });
    function read(url, opts) {
      return new Promise((resolve, reject) => {
        const id = ++rid;
        const timer = T(() => { pending.delete(id); reject(new Error('timed out')); }, ANSWER_WAIT_MS);
        pending.set(id, {resolve, reject, timer});
        parent.postMessage({mm: 'hub-read', v: 1, rid: id, url: String(url), maxAgeMs: Number(opts && opts.maxAgeMs) || 0}, origin);
      });
    }
    // An EventSource-shaped view of the shell's one stream (createEvents takes it as its EventSource class)
    function RelayedEventSource() {
      const listeners = new Map(), s = this;
      s.readyState = streamOpen ? 1 : 0; s.onopen = null; s.onerror = null;
      s.addEventListener = (type, fn) => { if (!listeners.has(type)) listeners.set(type, new Set()); listeners.get(type).add(fn); };
      s.removeEventListener = (type, fn) => { const l = listeners.get(type); if (l) l.delete(fn); };
      s.close = () => { s.readyState = 2; streams.delete(s); };
      s._emit = (type, ev) => { for (const fn of [...(listeners.get(type) || [])]) fn(ev); };
      s._state = open => {
        s.readyState = open ? 1 : 0;
        if (open && typeof s.onopen === 'function') s.onopen({});
        if (!open && typeof s.onerror === 'function') s.onerror({});
      };
      streams.add(s);
      try { parent.postMessage({mm: 'hub-stream?', v: 1}, origin); } catch { /* the shell went away */ }
    }
    return {read, RelayedEventSource};
  }

  const api = {create, createReader, createEvents, createBridge, coalescer, mergeDelta, changedUrls, pushCovered,
    CHANGE_PATHS, EVENTS_PATH, PUSH_SAFETY_MS};
  if (typeof module === 'object' && module.exports) { module.exports = api; return; }
  const timers = {setTimeout: root.setTimeout.bind(root), clearTimeout: root.clearTimeout.bind(root)};
  // framed by the web shell (same origin, its data hub present): every read and the event stream are the shell's
  let framed = false;
  try { framed = root.parent !== root && root.parent.location.origin === root.location.origin && Boolean(root.parent.__MM_DATA_HUB__); } catch { framed = false; }
  const bridge = framed ? createBridge({...timers, window: root, parent: root.parent, origin: root.location.origin}) : null;
  const reader = bridge ? {getJson: bridge.read, notModified: () => 0} : createReader({fetch: (...args) => root.fetch(...args)});
  const poller = create({...timers, document: root.document, reader});
  const events = createEvents({...timers, EventSource: bridge ? bridge.RelayedEventSource : root.EventSource, window: root,
    onHealth: poller.setPushHealthy});
  // One stream per page (R-110): other desk scripts (trade-alarm.js) take a facade with MIA_DESK_POLL.events.facade().
  root.MIA_DESK_POLL = {...poller, create, events, mergeDelta, coalescer: (run, ms) => coalescer(run, ms, timers)};
})(typeof window !== 'undefined' ? window : globalThis);
