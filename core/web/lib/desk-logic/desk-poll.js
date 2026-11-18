// @ts-nocheck T-4123: JSDoc backlog of tsconfig.checkjs.json; delete this line once the file checks clean
"use strict";
// T-389.1 / T-586 / T-1564 / T-1565: the browser's read plumbing the web app's data hub (core/web/lib/data-hub.js, the one
// leader tab, T-1745) runs. Read-only GETs only: nothing here approves, orders, writes or hides anything.
//
//   createReader(env).getJson(url) -> Promise<body>  the ONE conditional GET of the web app: T-1564 the last ETag + body
//     per url (memory only) sent back as If-None-Match, a 304 = the last body again; T-1565 a list read whose answer named
//     an X-Delta-Cursor is asked `since=<cursor>` and a delta answer is merged into the kept body (mergeDelta); a delta
//     against another cursor or a merge that cannot complete is a full reload.
//   createEvents(env) -> the ONE event stream (/api/ideas/events) for every listener, retried with back-off.
//   changedUrls(changeEventData, urls) -> the urls a T-586 'change' event names (CHANGE_PATHS); pushCovered(url) -> whether
//     an event names that read at all (the hub then polls it only every PUSH_SAFETY_MS while the stream is open).
// T-3266: the old Desk's own poller (create, its coalescer and visibility pausing) is deleted with the old Desk.
(function (root) {
  // T-586 follow-up: the safety poll of an event-covered source while the stream is open (technical value, no market rule)
  const PUSH_SAFETY_MS = 120000;
  // T-586 (docs/ARCHITECTURE.md section 11): which reads a 'change' event makes stale, by URL (the ONE map: the Desk, the web
  // hub and the Charts list all use it). T-1380: /monitor is re-read on monitor_changed only; position_changed re-reads
  // the personal positions (the monitor follows with its own monitor_changed). Unknown types name nothing.
  const IDEAS = /\/api\/ideas\/list(\/top)?(\?|$)/;
  const CHANGE_PATHS = Object.freeze({
    new_idea: [IDEAS], idea_state_changed: [IDEAS], inbox_changed: [/\/api\/ideas\/inbox(\?|$)/],
    alert_raised: [/\/api\/ideas\/alerts\/history(\?|$)/], alert_acked: [/\/api\/ideas\/alerts\/acks(\?|$)/],
    position_changed: [/\/api\/(trades|ideas)\/personal\/positions(\?|$)/],
    monitor_changed: [/\/api\/ideas\/monitor(\?|$)/],
    // T-3266: the Desk's one prepared read was rebuilt (the NIFTY card and the observed board went with the old Desk)
    desk_view_changed: [/\/api\/ideas\/desk\/view(\?|$)/]});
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


  // ── T-586: the ONE Orchestrator event stream of the page (docs/ARCHITECTURE.md section 11) ─────────────────────────────
  // An event only says WHAT changed; the data still comes from the polls above (refreshNow), so there is no second fetch
  // engine. deskPoll.events:
  //   on(type, fn) -> off()   listen to 'change', 'resync' (or 'open' / 'error'); the first listener opens the
  //                           connection. fn gets the MessageEvent; a throwing listener never affects the others.
  //   state() -> 'open' | 'connecting' | 'closed';  stats() -> {connects, frames, errors, listeners, state}
  //   facade() -> an EventSource-shaped object on the shared connection (addEventListener / removeEventListener / close,
  //               onopen / onmessage / onerror, readyState). Used by trade-alarm.js via deskPoll.events.facade()
  //               so the page holds one connection, not two (R-110).
  // Behaviour: the browser's EventSource reconnects by itself (with Last-Event-ID); when it gives up (readyState CLOSED, e.g.
  // a 404 or a proxy that does not stream) this retries after 3 s, 6 s, ... up to 60 s. pagehide closes the connection,
  // pageshow reopens it when someone still listens. Polling never depends on it. env.onHealth(open) is told when the
  // connection opens (true) and when it errors or closes (false): the poller's push-first cadence follows it.
  // env.url (T-1651): the stream's URL; the old Desk keeps its own path (the default), the web app's data hub passes its
  // orchestrator proxy URL.
  const EVENTS_PATH = '/api/ideas/events';
  // T-3111: the server sends a heartbeat frame every 15 s (ideas/events.py HEARTBEAT_SECONDS). Three missed = a half-dead
  // connection (a sleep, a dropped proxy): the browser still reads it as open, so this closes it and connects again.
  const STREAM_SILENCE_MS = 45000;
  function createEvents(env) {
    const T = env.setTimeout, C = env.clearTimeout, ES = env.EventSource, win = env.window || null;
    const url = env.url ? String(env.url) : EVENTS_PATH;
    const handlers = new Map(), attached = new WeakMap();
    const st = {connects: 0, frames: 0, errors: 0};
    const silenceMs = env.silenceMs || STREAM_SILENCE_MS;
    let es = null, retryT = null, retries = 0, hidden = false, silenceT = null;
    const health = open => { try { if (typeof env.onHealth === 'function') env.onHealth(open); } catch { /* ignore */ } };
    const listening = () => [...handlers.values()].some(s => s.size);
    const report = e => { try { if (root.console) root.console.error('desk events listener failed', e); } catch { /* ignore */ } };
    function dispatch(type, ev) { for (const fn of [...(handlers.get(type) || [])]) { try { fn(ev); } catch (e) { report(e); } } }
    function hush() { if (silenceT !== null) { C(silenceT); silenceT = null; } }
    function listen() {   // any frame from the server re-arms it; a silent connection is replaced, polls carry on meanwhile
      hush();
      silenceT = T(() => {
        silenceT = null;
        if (!es) return;
        const s = es; es = null; st.silent = (st.silent || 0) + 1; health(false);
        try { s.close(); } catch { /* ignore */ }
        retry();
      }, silenceMs);
    }
    function attach(type) {
      if (!es || type === 'open' || type === 'error') return;
      const done = attached.get(es); if (done.has(type)) return; done.add(type);
      const s = es;
      s.addEventListener(type, ev => { if (es !== s) return; st.frames += 1; retries = 0; listen(); dispatch(type, ev); });   // a dead connection never delivers
    }
    function open() {
      if (es || hidden || !ES || !listening()) return;
      if (retryT !== null) { C(retryT); retryT = null; }
      let s;
      try { s = new ES(url); } catch (e) { st.errors += 1; retry(); return; }
      es = s; st.connects += 1; attached.set(s, new Set());
      s.onopen = ev => { if (es === s) { retries = 0; listen(); health(true); dispatch('open', ev); } };
      s.onerror = ev => {
        if (es !== s) return;
        st.errors += 1; health(false); dispatch('error', ev);
        if (s.readyState === 2) { es = null; retry(); }                // the browser gave up: retry later, polls carry on
      };
      s.addEventListener?.('heartbeat', () => { if (es === s) { st.frames += 1; retries = 0; listen(); } });
      for (const type of handlers.keys()) if (type !== 'heartbeat') attach(type);
      if (s.readyState === 1) { listen(); health(true); }             // a relayed stream may already be open
    }
    function retry() {
      if (retryT !== null || hidden || !listening()) return;
      const ms = Math.min(60000, 3000 * 2 ** Math.min(retries, 5)); retries += 1;
      retryT = T(() => { retryT = null; open(); }, ms);
    }
    function close() {
      if (retryT !== null) { C(retryT); retryT = null; }
      hush();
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


  const api = {createReader, createEvents, mergeDelta, changedUrls, pushCovered,
    CHANGE_PATHS, EVENTS_PATH, PUSH_SAFETY_MS};
  module.exports = api;
})(typeof window !== 'undefined' ? window : globalThis);
