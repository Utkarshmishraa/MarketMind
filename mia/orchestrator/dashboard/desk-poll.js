"use strict";
// T-389.1 (docs/designs/T-389-orchestrator-desk-redesign.md, section 12): ONE shared poller per source URL.
// Read-only GETs only: nothing here approves, orders, writes or hides anything.
//
// API (window.MIA_DESK_POLL; loaded by index.html before every script that polls):
//
//   const stop = MIA_DESK_POLL.subscribe(url, intervalMs, onData, onError, opts?)
//     url         the source key and, by default, the GET target (fetch(url, {cache: 'no-store', Accept: JSON}), non-2xx = error,
//                 the body parsed as JSON). Subscribers to the SAME url share one timer and one in-flight request.
//     intervalMs  wanted period; the source runs at the SHORTEST period of its subscribers (floor 1000 ms).
//     onData(data)    called after every successful load (also with the cached payload, once, when you join a source that
//                     already has one). A throwing callback never affects the other subscribers.
//     onError(error)  called after every failed load (optional). The last good payload is NOT re-sent: nothing is inferred.
//     opts.load(url)  async loader replacing the default GET (use it for a date-dependent query or a custom parser). The
//                     first subscriber's loader is the source's loader; later ones are ignored.
//     opts.delayMs    when this subscription starts the source: first load after this delay (default 0 = at once).
//     opts.whileHidden  true keeps the source polling while document.hidden (only for alerts that must reach a user who is
//                     on another tab, e.g. alerts-fx.js CRITICAL stop alerts and the tab title). Default false.
//     returns stop(): removes this subscriber; the last one out stops the timer. Calling it twice is harmless.
//
//   MIA_DESK_POLL.refreshNow(url) -> Promise
//     loads the source now (also while hidden) and resets its timer. If a request is in flight, ONE follow-up load runs
//     right after it (never two requests at once) and the promise settles after that follow-up. Unknown url: resolves.
//
//   MIA_DESK_POLL.stats() -> {url: {subscribers, requests, errors, paused, intervalMs}} (diagnostics and tests)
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
    async function defaultLoad(url) {
      const fetchFn = env.fetch || root.fetch;
      const r = await fetchFn(url, {headers: {Accept: 'application/json'}, cache: 'no-store'});
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      return r.json();
    }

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
    function refreshNow(url) {
      const src = sources.get(String(url));
      if (!src || !src.subs.size) return Promise.resolve();
      return run(src);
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
          intervalMs: src.subs.size ? period(src) : null};
      }
      return out;
    }
    return {subscribe, refreshNow, stats};
  }

  const api = {create};
  if (typeof module === 'object' && module.exports) { module.exports = api; return; }
  const poller = create({setTimeout: root.setTimeout.bind(root), clearTimeout: root.clearTimeout.bind(root), document: root.document,
    fetch: (...args) => root.fetch(...args)});
  root.MIA_DESK_POLL = {...poller, create};
})(typeof window !== 'undefined' ? window : globalThis);
