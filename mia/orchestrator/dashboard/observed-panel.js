"use strict";
// T-333 (R-098): "Observed signals (observe-only)" - the live board of every signal the engine has OBSERVED this session, so
// the user can watch the engine's recommendations play out ("system should generate alerts but we will be observing the
// recommendations and track it live from the board", 6 Oct 2026). OBSERVE-ONLY: there is no Approve / Reject / Act control, no
// sound, no notification and nothing here can reach an order API; the signals are UNPROVEN and the label says so on every
// row. One same-origin endpoint, GET /api/orchestrator/observed-signals; the browser never talks to the engine port or to
// Kite. Server text is written with textContent only. The only thing stored in the browser is the open/closed preference.
//
// Stability (same rules as the picks board): one persistent DOM node per signal, patched in place; row membership/order
// changes (a new signal, a signal moving between the Running/Closed filter) are held back while the pointer is over the
// panel and offered through an "N updates ▲" pill; numbers keep patching. Selecting a row only drives the chart dock.
// The "N new observed signals" INFO line in the alert area is NOT built: it needs a hook in ideas-view.js (another agent's
// file); the collapsed summary here carries the count instead.
(() => {
  const root = document.getElementById('observed-panel');
  if (!root) return;
  const POLL_MS = 10000;
  const FLASH_MS = 600;
  const API = '/api/orchestrator/observed-signals';

  const el = (tag, cls, text) => { const n = document.createElement(tag); if (cls) n.className = cls; if (text !== undefined) n.textContent = text; return n; };
  const num = v => typeof v === 'number' && Number.isFinite(v);
  const arr = v => Array.isArray(v) ? v : [];
  const str = v => (v === null || v === undefined) ? '' : String(v);
  const price = v => num(v) ? v.toLocaleString('en-IN', {minimumFractionDigits: 2, maximumFractionDigits: 2}) : '—';
  const rfmt = v => num(v) ? `${v > 0 ? '+' : v < 0 ? '−' : ''}${Math.abs(v).toFixed(2)}R` : '—';
  const clockHM = iso => (iso && !Number.isNaN(Date.parse(iso)))
    ? new Date(iso).toLocaleTimeString('en-IN', {timeZone: 'Asia/Kolkata', hour12: false, hour: '2-digit', minute: '2-digit'}) : '—';
  const clockHMS = iso => (iso && !Number.isNaN(Date.parse(iso)))
    ? new Date(iso).toLocaleTimeString('en-IN', {timeZone: 'Asia/Kolkata', hour12: false}) : '—';
  const mins = v => num(v) ? (v >= 60 ? `${Math.floor(v / 60)}h ${String(Math.round(v % 60)).padStart(2, '0')}m` : `${Math.round(v)}m`) : '—';
  const pref = (key, fallback) => { try { const v = localStorage.getItem(key); return v === null ? fallback : v === '1'; } catch { return fallback; } };
  const setPref = (key, on) => { try { localStorage.setItem(key, on ? '1' : '0'); } catch {} };
  const setClass = (node, cls) => { if (node.className !== cls) node.className = cls; };

  const STATUS = {
    WATCHING: ['WATCHING', 'st-watching', 'The signal bar has closed; no price has been tracked after it yet.'],
    RUNNING: ['RUNNING', 'st-run', 'Tracking: neither the stop nor 1R has been touched.'],
    R1_HIT: ['1R HIT', 'st-hit', '1R was reached before the stop. Still tracking toward 1.5R (or the stop / time exit).'],
    R15_HIT: ['1.5R HIT', 'st-hit', '1.5R was reached before the stop.'],
    UNCERTAIN: ['UNCERTAIN', 'st-off', 'A target touch was seen after a long gap between price samples: the stop may have been touched first. The post-close outcome is the record.'],
    STOP: ['STOP', 'st-stop', 'The stop (the signal invalidation) was touched before any target.'],
    TIME_EXIT: ['TIME EXIT', 'st-time', 'The time exit passed with neither the stop nor 1R touched; R is measured at the last price.'],
    EXPIRED: ['EXPIRED', 'st-off', 'The session ended and no tracking data was captured for this signal.'],
    UNTRACKED: ['NOT TRACKED', 'st-off', 'No live price is available for this signal right now (see the reason on the row).'],
  };
  const REASON = {
    ENGINE_UNREACHABLE: 'The signal engine is not reachable, so there is no live price. Nothing is estimated.',
    SYMBOL_UNKNOWN: 'The engine does not know this symbol.', NO_LTP: 'The engine has no last price for this symbol yet.',
    NO_SAMPLES_YET: 'No price has been read yet (the board reads one every 10 s while this tab is visible).',
    SIGNAL_BAR_NOT_CLOSED: 'The signal bar has not closed yet.', INVALID_RISK: 'The stop is not on the stop side of the entry, so R cannot be measured.',
    SESSION_OVER_NO_SAMPLES: 'The session is over and no live prices were captured for this signal; see the post-close outcome report.',
  };
  const FILTERS = [['all', 'All'], ['running', 'Running'], ['closed', 'Closed']];

  // ── skeleton ─────────────────────────────────────────────────────────────────────────────────────────────────────
  root.className = 'mon-section ob-panel';
  root.setAttribute('aria-label', 'Observed signals (observe-only)');
  root.open = pref('observed-open', false);        // collapsed by default (also on desktop)
  root.hidden = false;
  const summary = el('summary', 'ob-summary');
  const title = el('span', 'ob-title', 'Observed signals (observe-only)');
  const unproven = el('span', 'ob-unproven', 'UNPROVEN · observe-only · not approvable');
  unproven.title = 'Engine signals recorded for observation. They are not alerts, approvals or orders; the rules are UNCALIBRATED and not validated on this system.';
  const engineBadge = el('span', 'ob-badge ob-badge-na', 'LOADING');
  const countBadge = el('span', 'ob-count', '');
  const pill = el('button', 'new-pill ob-pill');
  pill.type = 'button';
  pill.hidden = true;
  pill.title = 'The list changed while your pointer was over it. Click to apply, or just move the pointer away.';
  summary.append(title, unproven, engineBadge, countBadge, pill);
  const body = el('div', 'ob-body');
  const statusLine = el('p', 'ob-statusline');
  statusLine.setAttribute('role', 'status');
  const filterBar = el('div', 'ob-filters');
  filterBar.setAttribute('role', 'group');
  filterBar.setAttribute('aria-label', 'Filter observed signals');
  const filterBtns = new Map();
  let filter = 'all';
  FILTERS.forEach(([key, label]) => {
    const b = el('button', 'ob-filter', label);
    b.type = 'button';
    b.setAttribute('aria-pressed', key === filter ? 'true' : 'false');
    b.addEventListener('click', () => { filter = key; filterBtns.forEach((btn, k) => btn.setAttribute('aria-pressed', k === key ? 'true' : 'false')); if (state.data) applyLayout(state.data); });
    filterBtns.set(key, b);
    filterBar.appendChild(b);
  });
  const COLS = [['Time', 'ob-c-time'], ['Symbol', 'ob-c-sym'], ['Side', 'ob-c-side'], ['Status', 'ob-c-status'], ['Entry · SL', 'ob-c-es'], ['1R · 1.5R', 'ob-c-tt'], ['R so far', 'ob-c-r'], ['Price', 'ob-c-px'], ['Age', 'ob-c-age']];
  const head = el('div', 'ob-row ob-headrow');
  head.setAttribute('role', 'row');
  COLS.forEach(([name, cls]) => { const c = el('span', `ob-c ${cls}`, name); c.setAttribute('role', 'columnheader'); head.appendChild(c); });
  const rows = el('div', 'ob-rows');
  rows.setAttribute('role', 'rowgroup');
  const table = el('div', 'ob-table');
  table.setAttribute('role', 'table');
  table.setAttribute('aria-label', 'Observed signals, newest first');
  table.append(head, rows);
  const empty = el('p', 'ob-empty', 'No observed signals yet this session.');
  body.append(statusLine, filterBar, table, empty);
  root.replaceChildren(summary, body);
  root.addEventListener('toggle', () => setPref('observed-open', root.open));

  // directly under Today's picks (inside the desk's left column); stays where index.html put it on an older build
  function mount() {
    const picks = document.getElementById('picks-panel');
    if (!picks || !picks.parentElement || !picks.parentElement.classList.contains('desk-left')) return false;
    if (picks.nextElementSibling !== root) picks.after(root);
    return true;
  }
  if (!mount()) {
    let tries = 0;
    const retry = setInterval(() => { tries += 1; if (mount() || tries > 20) clearInterval(retry); }, 500);
  }

  // ── rows ─────────────────────────────────────────────────────────────────────────────────────────────────────────
  const state = {data: null, missing: false, failure: null};
  const entries = new Map();          // signal id -> {node, cells, data, sig}
  let selected = null, selSig = '', pending = null, applied = [], busy = false;
  const hovering = () => root.matches(':hover');

  function put(node, text, flash) {
    if (node.textContent === text) return false;
    node.textContent = text;
    if (flash) { node.classList.remove('ob-flash'); void node.offsetWidth; node.classList.add('ob-flash'); setTimeout(() => node.classList.remove('ob-flash'), FLASH_MS); }
    return true;
  }
  const span = (cls, text) => el('span', cls, text);

  function makeEntry(id) {
    const node = el('div', 'ob-item');
    const row = el('div', 'ob-row ob-data');
    row.setAttribute('role', 'row');
    row.tabIndex = 0;
    row.dataset.id = id;
    const cells = {};
    const cell = (cls, ...kids) => { const c = el('span', `ob-c ${cls}`); c.setAttribute('role', 'cell'); c.append(...kids); row.appendChild(c); return c; };
    cells.time = span('ob-v ob-time', '');
    cells.sym = span('ob-v ob-sym', '');
    cells.side = span('ob-chip ob-side', '');
    cells.status = span('ob-chip ob-status st-watching', '');
    cells.entry = span('ob-v ob-entry', '');
    cells.sl = span('ob-v ob-sl', '');
    cells.t1 = span('ob-v ob-t1', '');
    cells.t15 = span('ob-v ob-t15', '');
    cells.r = span('ob-v ob-rv', '');
    cells.px = span('ob-v ob-pxv', '');
    cells.age = span('ob-v ob-agev', '');
    cell('ob-c-time', cells.time); cell('ob-c-sym', cells.sym); cell('ob-c-side', cells.side); cell('ob-c-status', cells.status);
    cell('ob-c-es', cells.entry, cells.sl); cell('ob-c-tt', cells.t1, cells.t15); cell('ob-c-r', cells.r); cell('ob-c-px', cells.px); cell('ob-c-age', cells.age);
    const why = el('div', 'ob-why');
    cells.why = span('ob-why-text', '');
    cells.mm = span('ob-mm', '');
    why.append(cells.why, cells.mm);
    node.append(row, why);
    const e = {node, row, cells, data: null, sig: ''};
    row.addEventListener('click', () => select(e));
    row.addEventListener('keydown', ev => { if (ev.key === 'Enter' || ev.key === ' ') { ev.preventDefault(); select(e); } });
    return e;
  }

  function patchRow(e, s) {
    const c = e.cells, t = s.tracking || null;
    e.data = s;
    put(c.time, clockHM(s.signal_at));
    put(c.sym, str(s.symbol));
    put(c.side, str(s.side));
    c.side.title = str(s.direction);
    const st = STATUS[str(s.status).toUpperCase()] || [str(s.status), 'st-off', ''];
    const stText = t && t.stopped && (s.status === 'R1_HIT' || s.status === 'R15_HIT') ? `${st[0]} · then stop` : st[0];
    if (put(c.status, stText)) e.row.classList.add('ob-chg-row'), setTimeout(() => e.row.classList.remove('ob-chg-row'), 1800);
    setClass(c.status, `ob-chip ob-status ${st[1]}`);
    c.status.title = `${st[2]}${s.tracking_reason && REASON[s.tracking_reason] ? ` ${REASON[s.tracking_reason]}` : ''}`.trim();
    put(c.entry, price(s.entry));
    put(c.sl, price(s.stop));
    put(c.t1, price(s.target_1r));
    put(c.t15, price(s.target_1_5r));
    put(c.r, t ? rfmt(t.r_so_far) : '—', true);
    setClass(c.r, `ob-v ob-rv${t && num(t.r_so_far) ? (t.r_so_far > 0 ? ' up' : t.r_so_far < 0 ? ' down' : '') : ''}`);
    put(c.px, t && num(t.price_now) ? price(t.price_now) : '—', true);
    setClass(c.px, `ob-v ob-pxv${t && t.stale ? ' is-stale' : ''}`);
    c.px.title = t && t.stale ? (t.stale_reason || 'Last price read; the engine could not be reached just now.') : (t && t.price_at ? `Price last changed ${clockHMS(t.price_at)} IST` : '');
    put(c.age, t ? mins(t.minutes_since_signal) : '—');
    put(c.why, str(s.why));
    c.why.title = `${str(s.label_text)} · ${str(s.family)} · config ${str(s.config_hash)}`;
    put(c.mm, t && num(t.mae_r) ? `MAE ${rfmt(-t.mae_r)} · MFE ${rfmt(t.mfe_r)}${t.partial ? ' · partial' : ''}` : (s.tracking_reason ? (REASON[s.tracking_reason] || s.tracking_reason) : ''));
    c.mm.title = t ? str(t.note) : '';
    e.row.setAttribute('aria-selected', selected === s.id ? 'true' : 'false');
    e.row.classList.toggle('is-selected', selected === s.id);
    e.row.classList.toggle('is-closed', Boolean(s.closed));
    e.row.setAttribute('aria-label', `${s.symbol} ${s.side} observed signal, ${st[0]}, not approvable`);
  }

  // ── layout: membership + order (frozen while hovering) ───────────────────────────────────────────────────────────
  const visibleIds = data => arr(data.signals).filter(s => s && s.id && (filter === 'all' || (filter === 'closed' ? s.closed : !s.closed))).map(s => s.id);
  const bySignal = data => new Map(arr(data.signals).filter(s => s && s.id).map(s => [s.id, s]));
  function patchValues(data) {
    const m = bySignal(data);
    entries.forEach((e, id) => { if (m.has(id)) patchRow(e, m.get(id)); });
  }
  function applyLayout(data) {
    const m = bySignal(data), ids = visibleIds(data);
    for (const [id, e] of entries) if (!ids.includes(id)) { e.node.remove(); entries.delete(id); }
    ids.forEach((id, i) => {
      let e = entries.get(id);
      if (!e) { e = makeEntry(id); entries.set(id, e); }
      patchRow(e, m.get(id));
      if (rows.children[i] !== e.node) rows.insertBefore(e.node, rows.children[i] || null);
    });
    applied = ids;
    empty.hidden = ids.length > 0;
    empty.textContent = arr(data.signals).length ? `No ${filter} signals.` : 'No observed signals yet this session.';
    table.hidden = ids.length === 0;
    syncSelection(data);
  }
  const diffCount = (a, b) => b.filter(id => !a.includes(id)).length + a.filter(id => !b.includes(id)).length
    + (a.length === b.length && b.every(id => a.includes(id)) && a.some((id, i) => id !== b[i]) ? 1 : 0);

  function render(data) {
    state.data = data;
    const ids = visibleIds(data);
    const diff = diffCount(applied, ids);
    if (entries.size && diff > 0 && hovering()) {
      pending = data;
      patchValues(data);
      pill.hidden = false;
      put(pill, `${diff} update${diff > 1 ? 's' : ''} ▲`);
    } else {
      pending = null;
      pill.hidden = true;
      if (diff > 0 || !entries.size) applyLayout(data); else patchValues(data);
    }
    renderStatus(data);
  }
  function thaw() {
    if (!pending) { pill.hidden = true; return; }
    const data = pending;
    pending = null;
    pill.hidden = true;
    applyLayout(data);
    renderStatus(data);
  }
  pill.addEventListener('click', thaw);
  root.addEventListener('mouseleave', () => { if (pending) thaw(); });

  function setBadge(text, cls, tip) { put(engineBadge, text); engineBadge.title = tip || ''; setClass(engineBadge, `ob-badge ob-badge-${cls}`); }
  function renderStatus(data, error) {
    root.classList.toggle('ob-missing', state.missing);
    if (state.missing) {
      setBadge('NOT AVAILABLE', 'na', 'This build has no /api/orchestrator/observed-signals endpoint.');
      put(countBadge, '');
      put(statusLine, 'Observed signals are not available in this build.');
      return;
    }
    if (!data) {
      setBadge('UNAVAILABLE', 'bad', error || '');
      put(countBadge, '');
      put(statusLine, `Observed signals could not be loaded (${error || 'no answer'}). Retrying every ${POLL_MS / 1000} s while this tab is visible.`);
      setClass(statusLine, 'ob-statusline is-bad');
      return;
    }
    const counts = data.counts || {}, engine = str(data.engine).toUpperCase() || 'UNKNOWN';
    put(countBadge, `${num(counts.total) ? counts.total : 0} signal${counts.total === 1 ? '' : 's'} · ${num(counts.running) ? counts.running : 0} running`);
    setBadge(engine === 'NOT_NEEDED' ? 'NO LIVE PRICES' : engine, engine === 'OK' ? 'good' : engine === 'UNREACHABLE' || engine === 'NO_PRICE' ? 'bad' : 'na', 'Signal engine price source');
    const bits = [str(data.notice)];
    let bad = false;
    if (engine === 'UNREACHABLE') { bits.push('The signal engine is not reachable: there is no live price, so rows are NOT being tracked (nothing is estimated).'); bad = true; }
    if (engine === 'NO_PRICE') { bits.push('The engine returned no price for the symbols below.'); bad = true; }
    if (data.session_live === false && arr(data.signals).length) bits.push('This session is over: statuses are final for what was tracked; see the post-close outcome report for the record.');
    if (arr(data.signals).some(s => s.tracking && s.tracking.partial)) bits.push('Rows marked partial began tracking after the signal; earlier highs and lows are unknown.');
    bits.push('Prices are sampled, not tick-by-tick.');
    if (error) { bits.push(`Could not refresh just now (${error}); showing values from ${clockHMS(data.as_of)} IST.`); bad = true; }
    put(statusLine, bits.join(' · '));
    setClass(statusLine, `ob-statusline${bad ? ' is-bad' : ''}`);
  }

  // ── selection: chart dock with entry / stop / 1R / 1.5R lines (observe-only) ─────────────────────────────────────
  function dockSpec(s) {
    const t = s.tracking || {};
    const st = (STATUS[str(s.status).toUpperCase()] || [str(s.status)])[0];
    return {symbol: s.symbol, instrument_token: s.token || undefined, label: `${s.symbol} · observed ${s.side}`,
      sub: `Observed signal · ${s.side} · ${st} · UNPROVEN · observe-only · not approvable`,
      headline: 'Observe-only signal: levels for watching, nothing to approve or place here.',
      levels: {entry: s.entry, stop: s.stop, targets: [s.target_1r, s.target_1_5r].filter(num)},
      figures: [['R so far', t && num(t.r_so_far) ? rfmt(t.r_so_far) : '—'], ['Signal', clockHM(s.signal_at)]],
      lines: [str(s.why)].filter(Boolean)};
  }
  const specSig = s => JSON.stringify([s.id, s.status, s.entry, s.stop, s.target_1r, s.target_1_5r]);   // not on every price tick
  function select(e) {
    const s = e.data;
    if (!s) return;
    selected = s.id;
    selSig = specSig(s);
    entries.forEach(x => { x.row.classList.toggle('is-selected', x.data && x.data.id === selected); x.row.setAttribute('aria-selected', x.data && x.data.id === selected ? 'true' : 'false'); });
    if (window.MIA_DESK?.selectSymbol) window.MIA_DESK.selectSymbol(dockSpec(s));
  }
  function syncSelection(data) {
    if (!selected) return;
    const s = bySignal(data).get(selected);
    if (s && specSig(s) !== selSig) { selSig = specSig(s); if (window.MIA_DESK?.selectSymbol) window.MIA_DESK.selectSymbol(dockSpec(s)); }
  }
  window.addEventListener('desk-select', event => {
    if (selected && !String(event.detail?.key || '').startsWith('ext:')) { selected = null; entries.forEach(x => { x.row.classList.remove('is-selected'); x.row.setAttribute('aria-selected', 'false'); }); }
    else if (selected) { const s = entries.get(selected)?.data; if (s && event.detail?.key !== `ext:${String(s.symbol).toUpperCase()}`) { selected = null; entries.forEach(x => { x.row.classList.remove('is-selected'); x.row.setAttribute('aria-selected', 'false'); }); } }
  });

  // ── polling: every 10 s while the tab is visible (each read also takes the next price sample on the server) ──────
  async function poll() {
    if (busy || state.missing) return;
    busy = true;
    const ctl = typeof AbortController === 'function' ? new AbortController() : null;
    const timer = ctl ? setTimeout(() => ctl.abort(), 8000) : null;
    try {
      const response = await fetch(API, {headers: {Accept: 'application/json'}, signal: ctl ? ctl.signal : undefined});
      if (response.status === 404) {
        let missingEndpoint = true;
        try { const j = await response.json(); if (j && j.detail && !/not found/i.test(String(j.detail))) missingEndpoint = false; } catch { /* no body: missing */ }
        if (missingEndpoint) { state.missing = true; renderStatus(null); return; }
        throw new Error('HTTP 404');
      }
      if (!(response.headers.get('content-type') || '').includes('application/json')) throw new Error(`HTTP ${response.status}, not JSON`);
      const data = await response.json();
      if (!response.ok) throw new Error(typeof data?.detail === 'string' ? data.detail : `HTTP ${response.status}`);
      if (!data || typeof data !== 'object' || !Array.isArray(data.signals)) throw new Error('unexpected payload');
      state.failure = null;
      render(data);
      // count hook for ideas-view.js's INFO line "N new observed signals" (T-333): a number only, no row data
      try { window.dispatchEvent(new CustomEvent('mia-observed-counts', {detail: {total: Number(data.counts?.total) || 0, running: Number(data.counts?.running) || 0}})); } catch { /* optional */ }
    } catch (error) {
      state.failure = error?.name === 'AbortError' ? 'timed out' : (error?.message || 'network error');
      renderStatus(state.data, state.failure);
    } finally { if (timer) clearTimeout(timer); busy = false; }
  }
  setInterval(() => { if (!document.hidden) poll(); }, POLL_MS);
  document.addEventListener('visibilitychange', () => { if (!document.hidden) poll(); });
  window.MIA_OBSERVED = {poll, thaw};
  put(statusLine, 'Loading observed signals…');
  setBadge('LOADING', 'na');
  table.hidden = true;
  poll();
})();
