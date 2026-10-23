"use strict";
// T-389.1 (docs/designs/T-389-orchestrator-desk-redesign.md, section 12): ONE shared poller per source URL.
// Read-only GETs only: nothing here approves, orders, writes or hides anything.
//
// API (window.MIA_DESK_POLL; loaded by index.html before every script that polls):
//
//   const stop = MIA_DESK_POLL.subscribe(url, intervalMs, onData, onError, opts?)
//     url         the source key and, by default, the GET target (getJson below: fetch(url, {cache: 'no-store', Accept: JSON,
//                 If-None-Match: the last ETag}), a 304 = the last body again, other non-2xx = error, the body parsed as
//                 JSON). Subscribers to the SAME url share one timer and one in-flight request.
//     intervalMs  wanted period; the source runs at the SHORTEST period of its subscribers (floor 1000 ms).
//     onData(data)    called after every successful load (also with the cached payload, once, when you join a source that
//                     already has one). A throwing callback never affects the other subscribers.
//     onError(error)  called after every failed load (optional). The last good payload is NOT re-sent: nothing is inferred.
//     opts.load(url)  async loader replacing the default GET (use it for a date-dependent query or a custom parser). The
//                     first subscriber's loader is the source's loader; later ones are ignored.
//     opts.delayMs    when this subscription starts the source: first load after this delay (default 0 = at once). A later
//                     subscriber without a delay that joins before that first load starts it at once (T-966).
//     opts.whileHidden  true keeps the source polling while document.hidden (only for alerts that must reach a user who is
//                     on another tab, e.g. alerts-fx.js CRITICAL stop alerts and the tab title). Default false.
//     returns stop(): removes this subscriber; the last one out stops the timer. Calling it twice is harmless.
//
//   MIA_DESK_POLL.refreshNow(url) -> Promise
//     loads the source now (also while hidden) and resets its timer. If a request is in flight, ONE follow-up load runs
//     right after it (never two requests at once) and the promise settles after that follow-up. Unknown url: resolves.
//
//   MIA_DESK_POLL.getJson(url) -> Promise<body>  (T-1564) the conditional GET the default loader uses; custom loaders call
//     it so their reads send If-None-Match too (one ETag + body kept per url, memory only).
//   MIA_DESK_POLL.stats() -> {url: {subscribers, requests, errors, paused, intervalMs, notModified}} (diagnostics and tests)
//   MIA_DESK_POLL.create(env) -> a fresh poller; env = {setTimeout, clearTimeout, document, fetch} (node tests: fake timers).
//
// Behaviour:
//   - no overlapping requests per source; a timer is armed only after the previous load settled;
//   - document.hidden: sources without a whileHidden subscriber stop their timers (zero requests); on visibilitychange back
//     to visible each paused source loads ONCE at once and resumes its period;
//   - errors back off: period x 2, x 4, ... up to 5 minutes (never shorter than the period); the first success resets it.
(function (root) {
  const MIN_INTERVAL_MS = 1000, MAX_BACKOFF_MS = 300000;

  function create(env) {
    const T = env.setTimeout, C = env.clearTimeout, doc = env.document || null;
    const sources = new Map();
    const isHidden = () => Boolean(doc && doc.hidden);
    const report = e => { try { if (root.console) root.console.error('desk-poll subscriber failed', e); } catch { /* ignore */ } };
    const safe = (fn, arg) => { if (typeof fn !== 'function') return; try { fn(arg); } catch (e) { report(e); } };
    // T-1564 (data-architecture review 24 Oct: the server's ETag / 304 support was never used, because every read went
    // out with cache 'no-store' and no validator, so each poll re-sent the whole 0.3-1 MB body): the last ETag and parsed
    // body are kept per URL (memory only, this page) and sent back as If-None-Match. A 304 hands the subscribers that same
    // body again; nothing in it is re-dated, so every age on screen is still computed from the body's own timestamps and
    // keeps counting up. 'no-store' stays: the browser cache is not used, the validator is ours.
    const validators = new Map();   // url -> {etag, data, notModified}
    const MAX_VALIDATORS = 64;
    async function getJson(url) {
      const fetchFn = env.fetch || root.fetch;
      url = String(url);
      const memo = validators.get(url);
      const headers = {Accept: 'application/json'};
      if (memo) headers['If-None-Match'] = memo.etag;
      const r = await fetchFn(url, {headers, cache: 'no-store'});
      if (r.status === 304 && memo) { memo.notModified += 1; return memo.data; }
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      const data = await r.json();
      const etag = r.headers && typeof r.headers.get === 'function' ? r.headers.get('ETag') : null;
      validators.delete(url);
      if (etag) {
        validators.set(url, {etag, data, notModified: memo ? memo.notModified : 0});
        if (validators.size > MAX_VALIDATORS) validators.delete(validators.keys().next().value);
      }
      return data;
    }
    const defaultLoad = url => getJson(url);

    const period = src => Math.max(MIN_INTERVAL_MS, Math.min(...[...src.subs].map(s => s.intervalMs)));
    const nextDelay = src => (src.errors ? Math.min(Math.max(MAX_BACKOFF_MS, period(src)), period(src) * 2 ** Math.min(src.errors, 10)) : period(src));
    const pausedByHidden = src => isHidden() && ![...src.subs].some(s => s.whileHidden);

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
        try { data = await src.load(src.url); ok = true; } catch (e) { error = e; }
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
          data: undefined, hasData: false, load: typeof o.load === 'function' ? o.load : defaultLoad};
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
      if (opts && opts.unlessPaused && pausedByHidden(src)) return Promise.resolve();   // T-586: it loads on return anyway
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
    function stats() {
      const out = {};
      for (const src of sources.values()) {
        out[src.url] = {subscribers: src.subs.size, requests: src.requests, errors: src.errors, paused: src.paused,
          intervalMs: src.subs.size ? period(src) : null, notModified: validators.get(src.url)?.notModified || 0};
      }
      return out;
    }
    return {subscribe, refreshNow, refreshAll, stats, getJson};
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
  // pageshow reopens it when someone still listens. Polling never depends on it.
  const EVENTS_PATH = '/api/orchestrator/events';
  function createEvents(env) {
    const T = env.setTimeout, C = env.clearTimeout, ES = env.EventSource, win = env.window || null;
    const handlers = new Map(), attached = new WeakMap();
    const st = {connects: 0, frames: 0, errors: 0};
    let es = null, retryT = null, retries = 0, hidden = false;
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
      try { s = new ES(EVENTS_PATH); } catch (e) { st.errors += 1; retry(); return; }
      es = s; st.connects += 1; attached.set(s, new Set());
      s.onopen = ev => { if (es === s) { retries = 0; dispatch('open', ev); } };
      s.onerror = ev => {
        if (es !== s) return;
        st.errors += 1; dispatch('error', ev);
        if (s.readyState === 2) { es = null; retry(); }                // the browser gave up: retry later, polls carry on
      };
      for (const type of handlers.keys()) attach(type);
    }
    function retry() {
      if (retryT !== null || hidden || !listening()) return;
      const ms = Math.min(60000, 3000 * 2 ** Math.min(retries, 5)); retries += 1;
      retryT = T(() => { retryT = null; open(); }, ms);
    }
    function close() {
      if (retryT !== null) { C(retryT); retryT = null; }
      if (es) { const s = es; es = null; try { s.close(); } catch { /* ignore */ } }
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
        url: EVENTS_PATH, withCredentials: false, CONNECTING: 0, OPEN: 1, CLOSED: 2,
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

  const api = {create, createEvents, coalescer, EVENTS_PATH};
  if (typeof module === 'object' && module.exports) { module.exports = api; return; }
  const timers = {setTimeout: root.setTimeout.bind(root), clearTimeout: root.clearTimeout.bind(root)};
  const poller = create({...timers, document: root.document, fetch: (...args) => root.fetch(...args)});
  const NativeES = root.EventSource;
  const events = createEvents({...timers, EventSource: NativeES, window: root});
  // One stream per page (R-110): other desk scripts (trade-alarm.js) take a facade with MIA_DESK_POLL.events.facade().
  root.MIA_DESK_POLL = {...poller, create, events, coalescer: (run, ms) => coalescer(run, ms, timers)};
})(typeof window !== 'undefined' ? window : globalThis);
