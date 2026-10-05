"use strict";
// T-310 / T-311 (R-088): the Scanner panel and the per-stock Indicators table on the Orchestrator desk.
// Rising and Falling stocks are ranked by % change from the previous close (PDC) with the usual price-action tags
// (PDH/PDL breakout, opening-range breakout, gap, inside day). Display and observation only: nothing here is an alert,
// an approvable item or an order. Data comes from the same-origin Orchestrator API only (/api/orchestrator/scanner and
// /api/orchestrator/indicators/{symbol}); the browser never talks to the engine port or to Kite. Server text is written
// with textContent only. The only thing stored in the browser is the open/closed preference of the section.
//
// Stability rules (same as the other desk lists): rows are keyed by symbol and patched in place; the ORDER and the
// MEMBERSHIP of a list change only on the 15 s refresh tick and never while the pointer is over the panel (a pill
// "N updates ▲" applies them when the pointer leaves or when clicked); selecting a row never reorders anything.
(() => {
  const root = document.getElementById('scanner-panel');
  if (!root) return;
  const POLL_MS = 15000;
  const STALE_AFTER_S = 45;       // as_of older than this while the session is open is shown as stale
  const API = '/api/orchestrator';

  const el = (tag, cls, text) => { const n = document.createElement(tag); if (cls) n.className = cls; if (text !== undefined) n.textContent = text; return n; };
  const setText = (node, text, title) => {
    if (node.textContent !== text) node.textContent = text;
    if (title !== undefined && node.title !== title) node.title = title;
  };
  const setClass = (node, cls) => { if (node.className !== cls) node.className = cls; };
  const num = v => typeof v === 'number' && Number.isFinite(v);
  const price = v => num(v) ? v.toLocaleString('en-IN', {minimumFractionDigits: 2, maximumFractionDigits: 2}) : '—';
  const plain = v => num(v) ? v.toLocaleString('en-IN', {maximumFractionDigits: 2}) : '—';
  const pct = (v, digits = 2) => num(v) ? `${v > 0 ? '+' : v < 0 ? '−' : ''}${Math.abs(v).toFixed(digits)}%` : '—';
  const sideClass = v => num(v) ? (v > 0 ? 'up' : v < 0 ? 'down' : 'flat') : 'na';
  const clock = iso => (iso && !Number.isNaN(Date.parse(iso)))
    ? new Date(iso).toLocaleTimeString('en-IN', {timeZone: 'Asia/Kolkata', hour12: false}) : '—';
  const words = s => String(s || '').replaceAll('_', ' ');
  const pref = (key, fallback) => { try { const v = localStorage.getItem(key); return v === null ? fallback : v === '1'; } catch { return fallback; } };
  const setPref = (key, on) => { try { localStorage.setItem(key, on ? '1' : '0'); } catch {} };
  const phone = () => Boolean(window.matchMedia && window.matchMedia('(max-width: 480px)').matches);

  // ── tags ─────────────────────────────────────────────────────────────────────────────────────────────────────────
  const TAG_TEXT = {BREAKOUT_PDH: 'Breakout PDH', BREAKDOWN_PDL: 'Breakdown PDL', ORB_UP: 'ORB up', ORB_DOWN: 'ORB down', INSIDE: 'Inside day',
    GAP_UP: 'Gap up', GAP_DOWN: 'Gap down'};
  const TAG_TONE = {BREAKOUT_PDH: 'up', ORB_UP: 'up', GAP_UP: 'up', BREAKDOWN_PDL: 'down', ORB_DOWN: 'down', GAP_DOWN: 'down', INSIDE: 'flat'};
  const TAG_HELP = {BREAKOUT_PDH: 'Traded above the previous day high', BREAKDOWN_PDL: 'Traded below the previous day low',
    ORB_UP: 'Closed above the opening range high', ORB_DOWN: 'Closed below the opening range low',
    INSIDE: "Today's range is inside the previous day's range", GAP_UP: 'Opened above the previous close', GAP_DOWN: 'Opened below the previous close'};
  const tagsOf = r => Array.isArray(r.tags) ? r.tags : (r.tag ? [r.tag] : []);
  const FILTERS = [['all', 'All', () => true],
    ['breakouts', 'Breakouts', (r, d) => tagsOf(r).some(t => t === 'BREAKOUT_PDH' || t === 'ORB_UP') || (d.breakouts || []).includes(r.symbol)],
    ['breakdowns', 'Breakdowns', (r, d) => tagsOf(r).some(t => t === 'BREAKDOWN_PDL' || t === 'ORB_DOWN') || (d.breakdowns || []).includes(r.symbol)],
    ['gapup', 'Gap up', r => tagsOf(r).includes('GAP_UP')],
    ['gapdown', 'Gap down', r => tagsOf(r).includes('GAP_DOWN')]];

  // ── DOM ──────────────────────────────────────────────────────────────────────────────────────────────────────────
  root.className = 'mon-section scan-panel';
  root.setAttribute('aria-label', 'Scanner');
  root.open = pref('scanner-open', false);   // T-338: low-priority panel, collapsed by default; the summary line carries the counts
  const summary = el('summary', 'scan-summary');
  const title = el('span', 'scan-title', 'Scanner');
  const unproven = el('span', 'scan-unproven', 'UNPROVEN · observe-only · not alerts');
  unproven.title = 'Rising / falling and breakout tags are display filters on live prices. The rules are UNCALIBRATED and not validated on this system. Nothing here creates an alert, an approval or an order.';
  const engineBadge = el('span', 'scan-badge scan-badge-na', 'LOADING');
  summary.append(title, unproven, engineBadge);
  const body = el('div', 'scan-body');
  root.addEventListener('toggle', () => setPref('scanner-open', root.open));

  const statusLine = el('p', 'scan-status');
  statusLine.setAttribute('role', 'status');
  const ctxLine = el('div', 'scan-context');
  ctxLine.setAttribute('aria-label', 'Index context');
  const tools = el('div', 'scan-tools');
  const chipBar = el('div', 'scan-chips');
  chipBar.setAttribute('role', 'group');
  chipBar.setAttribute('aria-label', 'Scanner filter');
  const filterButtons = {};
  let filterKey = 'all';
  for (const [key, label] of FILTERS) {
    const b = el('button', 'scan-chip', label);
    b.type = 'button';
    b.title = 'Shows only the matching rows of the lists below (the top rows by % change); it never reorders them.';
    b.setAttribute('aria-pressed', String(key === filterKey));
    b.addEventListener('click', () => { filterKey = key; for (const [k, n] of Object.entries(filterButtons)) n.setAttribute('aria-pressed', String(k === key)); applyFilter(); });
    filterButtons[key] = b;
    chipBar.appendChild(b);
  }
  const sideBar = el('div', 'scan-sides');
  sideBar.setAttribute('role', 'group');
  sideBar.setAttribute('aria-label', 'List shown on a phone');
  let phoneSide = 'rising';
  const sideButtons = {};
  for (const [key, label] of [['rising', 'Rising'], ['falling', 'Falling']]) {
    const b = el('button', 'scan-chip scan-side', label);
    b.type = 'button';
    b.setAttribute('aria-pressed', String(key === phoneSide));
    b.addEventListener('click', () => { phoneSide = key; syncSides(); });
    sideButtons[key] = b;
    sideBar.appendChild(b);
  }
  const pill = el('button', 'new-pill scan-pill');
  pill.type = 'button';
  pill.hidden = true;
  pill.title = 'The lists were re-ranked while your pointer was over them. Click to apply, or just move the pointer away.';
  tools.append(chipBar, sideBar, pill);

  const COLS = [['Symbol', 'c-sym'], ['LTP', 'c-ltp'], ['% chg', 'c-chg'], ['Gap', 'c-gap'], ['vs PDH / PDL', 'c-pos'], ['Tag', 'c-tag'], ['Rel vol', 'c-rvol']];
  const lists = {};
  const listWrap = el('div', 'scan-lists');
  for (const [side, label] of [['rising', 'Rising'], ['falling', 'Falling']]) {
    const sec = el('section', `scan-list scan-${side}`);
    sec.setAttribute('aria-label', `${label} stocks`);
    const h = el('h4', 'scan-list-title', label);
    const count = el('span', 'scan-count');
    h.appendChild(count);
    const head = el('div', 'scan-row scan-headrow');
    head.setAttribute('role', 'row');
    COLS.forEach(([name, cls]) => { const c = el('span', `sc ${cls}`, name); c.setAttribute('role', 'columnheader'); head.appendChild(c); });
    const rowsBox = el('div', 'scan-rows');
    rowsBox.setAttribute('role', 'rowgroup');
    const empty = el('p', 'scan-empty');
    sec.append(h, head, rowsBox, empty);
    listWrap.appendChild(sec);
    lists[side] = {sec, count, body: rowsBox, empty, map: new Map(), order: []};
  }
  const note = el('p', 'scan-note');

  // Indicators (T-311)
  const ind = el('section', 'scan-ind');
  ind.hidden = true;
  ind.setAttribute('aria-label', 'Indicators');
  const indHead = el('div', 'scan-ind-head');
  const indTitle = el('strong', 'scan-ind-title', 'Indicators');
  const indSub = el('span', 'scan-ind-sub');
  const indChart = el('button', 'btn btn-small scan-ind-chart', 'Show chart');
  indChart.type = 'button';
  indChart.addEventListener('click', () => { if (window.MIA_DESK?.showChart) window.MIA_DESK.showChart(); });
  indHead.append(indTitle, indSub, indChart);
  const indStatus = el('p', 'scan-ind-status');
  indStatus.setAttribute('role', 'status');
  const indPrice = el('div', 'scan-ind-price');
  const indTable = el('table', 'scan-ind-table');
  const indRules = el('div', 'scan-rules');
  const indFoot = el('p', 'scan-note', 'Values come from closed bars (the forming bar is never used). Display only: the rule conditions are the signal engine\'s, shown so you can see why a stock is or is not a candidate.');
  ind.append(indHead, indStatus, indPrice, indTable, indRules, indFoot);

  body.append(statusLine, ctxLine, tools, listWrap, note, ind);
  root.replaceChildren(summary, body);

  // Move into the desk's left column, below the approval queue and the alerts (above the collapsed paper ideas, which
  // sit under the whole desk). If the desk is not there (older build) the panel stays where index.html put it.
  const deskLeft = document.querySelector('.desk-left');
  if (deskLeft) deskLeft.appendChild(root);
  root.hidden = false;

  function syncSides() {
    listWrap.dataset.side = phoneSide;
    for (const [k, b] of Object.entries(sideButtons)) b.setAttribute('aria-pressed', String(k === phoneSide));
  }
  syncSides();

  // ── rows ─────────────────────────────────────────────────────────────────────────────────────────────────────────
  let selected = null;          // symbol shown in the dock and the Indicators table
  let dockKeyIsMine = false;    // the dock currently shows the stock picked here (cleared when another row is selected)
  const posText = r => {
    if (num(r.ltp) && num(r.pdh) && r.pdh > 0 && r.ltp > r.pdh) return ['up', `▲ PDH ${pct((r.ltp / r.pdh - 1) * 100, 1)}`];
    if (num(r.ltp) && num(r.pdl) && r.pdl > 0 && r.ltp < r.pdl) return ['down', `▼ PDL ${pct((r.ltp / r.pdl - 1) * 100, 1)}`];
    if (num(r.ltp) && num(r.pdh) && num(r.pdl)) return ['flat', 'inside range'];
    return ['na', '—'];
  };
  function makeRow(side, r) {
    const node = el('div', 'scan-row');
    node.setAttribute('role', 'row');
    node.dataset.symbol = r.symbol;
    node.tabIndex = 0;
    const cells = {};
    for (const [name, cls] of COLS) {
      const c = el('span', `sc ${cls}`);
      c.setAttribute('role', 'cell');
      if (cls !== 'c-sym' && cls !== 'c-ltp' && cls !== 'c-chg') c.dataset.label = name;
      cells[cls] = c;
      node.appendChild(c);
    }
    const bits = window.MIA_DESK?.kiteSymbolBits ? window.MIA_DESK.kiteSymbolBits({tradingsymbol: r.symbol, exchange: 'NSE'}) : [el('code', 'kite-symbol', r.symbol)];
    cells['c-sym'].append(...bits);
    cells['c-tag'].appendChild(el('span', 'scan-tag'));
    const entry = {node, cells, data: r, side};
    const pick = () => select(entry.data);
    node.addEventListener('click', pick);
    node.addEventListener('keydown', event => { if ((event.key === 'Enter' || event.key === ' ') && event.target === node) { event.preventDefault(); pick(); } });
    return entry;
  }
  function patchRow(entry, r) {
    entry.data = r;
    const c = entry.cells;
    const tone = sideClass(r.change_pct);
    setText(c['c-ltp'], price(r.ltp));
    setClass(c['c-chg'], `sc c-chg tone-${tone}${r.strong ? ' is-strong' : ''}`);
    setText(c['c-chg'], pct(r.change_pct), `Change from the previous close ${price(r.pdc)}: ${num(r.change_abs) ? (r.change_abs > 0 ? '+' : '−') + price(Math.abs(r.change_abs)) : '—'}${r.strong ? ' · strong move' : ''}`);
    setClass(c['c-gap'], `sc c-gap tone-${sideClass(r.gap_pct)}`);
    setText(c['c-gap'], pct(r.gap_pct, 1), "Today's open versus the previous close");
    const [ptone, ptext] = posText(r);
    setClass(c['c-pos'], `sc c-pos tone-${ptone}`);
    setText(c['c-pos'], ptext, `PDH ${price(r.pdh)} · PDL ${price(r.pdl)} · day high ${price(r.day_high)} · day low ${price(r.day_low)}`);
    const tag = c['c-tag'].firstChild;
    const t = r.tag;
    setClass(tag, `scan-tag tag-${TAG_TONE[t] || 'none'}`);
    setText(tag, t ? (TAG_TEXT[t] || words(t)) : '—', tagsOf(r).map(x => `${TAG_TEXT[x] || words(x)}: ${TAG_HELP[x] || ''}`).join('\n') || 'No price-action tag');
    setText(c['c-rvol'], num(r.rel_volume) ? `${r.rel_volume.toFixed(1)}×` : '—',
      'Volume so far versus the average at the same time of day over recent sessions; unknown until enough sessions are stored');
    entry.node.setAttribute('aria-label', `${r.symbol} ${pct(r.change_pct)}`);
    entry.node.classList.toggle('is-selected', dockKeyIsMine && selected === r.symbol);
  }

  let state = {data: null, pendingChanges: 0, hasData: false, missing: false, failure: null};
  const hovering = () => root.open && root.matches(':hover');

  // Patches the values of rows already on screen, and (only when allowed) re-ranks: adds, removes, reorders.
  // Returns how many structural changes are waiting.
  function reconcile(side, list, structural) {
    const ls = lists[side];
    const seen = new Set();
    const rows = (Array.isArray(list) ? list : []).filter(r => r && typeof r.symbol === 'string' && !seen.has(r.symbol) && seen.add(r.symbol));
    for (const r of rows) { const e = ls.map.get(r.symbol); if (e) patchRow(e, r); }
    const want = rows.map(r => r.symbol);
    const added = want.filter(s => !ls.map.has(s)).length;
    const removed = ls.order.filter(s => !seen.has(s)).length;
    const haveCommon = ls.order.filter(s => seen.has(s));
    const wantCommon = want.filter(s => ls.map.has(s));
    const moved = haveCommon.reduce((n, s, i) => n + (wantCommon[i] !== s ? 1 : 0), 0);
    const waiting = added + removed + moved;
    if (!structural && ls.map.size > 0) return waiting;
    ls.order.filter(s => !seen.has(s)).forEach(s => { ls.map.get(s).node.remove(); ls.map.delete(s); });
    for (const r of rows) if (!ls.map.has(r.symbol)) { const e = makeRow(side, r); ls.map.set(r.symbol, e); patchRow(e, r); }
    want.forEach((s, i) => { const node = ls.map.get(s).node; if (ls.body.children[i] !== node) ls.body.insertBefore(node, ls.body.children[i] || null); });
    ls.order = want;
    return 0;
  }

  const filterFn = () => (FILTERS.find(f => f[0] === filterKey) || FILTERS[0])[2];
  function emptyReason(data, side) {
    if (state.missing) return 'Scanner not available in this build.';
    if (!data) return state.failure ? `No data yet: the Orchestrator could not be reached (${state.failure}).` : 'No data yet.';
    if (data.engine === 'UNREACHABLE') return 'The signal engine is not reachable, so there are no rows. Nothing is being scanned.';
    if (data.stale) return `No rows: the engine's data is stale${data.reason ? ` (${words(data.reason)})` : ''}.`;
    if (data.session_open === false && !(data[side] || []).length) return 'No rows: the market is closed and no prices have been received.';
    return `No ${side} stocks right now (needs at least ${num(data.thresholds?.min_move_pct) ? data.thresholds.min_move_pct : '—'}% from the previous close).`;
  }
  function applyFilter() {
    const data = state.data || {};
    const test = filterFn();
    for (const side of ['rising', 'falling']) {
      const ls = lists[side];
      let visible = 0;
      ls.map.forEach(e => { const show = test(e.data, data); e.node.hidden = !show; if (show) visible += 1; });
      const total = ls.map.size;
      setText(ls.count, total ? ` ${visible === total ? total : `${visible} of ${total}`}` : '');
      if (visible) { ls.empty.hidden = true; }
      else {
        ls.empty.hidden = false;
        setText(ls.empty, total ? `No row in the top ${total} matches this filter.` : emptyReason(state.data, side));
      }
      ls.sec.classList.toggle('is-empty', !visible);
    }
  }

  function renderContext(ctx) {
    const items = Array.isArray(ctx) ? ctx : [];
    const keep = new Set(items.map(c => c.symbol));
    [...ctxLine.children].forEach(n => { if (!keep.has(n.dataset.symbol)) n.remove(); });
    for (const c of items) {
      let n = ctxLine.querySelector(`[data-symbol="${CSS.escape(String(c.symbol))}"]`);
      if (!n) { n = el('span', 'scan-ctx'); n.dataset.symbol = c.symbol; n.append(el('b'), el('span', 'cx-ltp'), el('span', 'cx-chg'), el('span', 'cx-gap'), el('span', 'cx-tag')); ctxLine.appendChild(n); }
      setText(n.children[0], String(c.symbol));
      setText(n.children[1], price(c.ltp));
      setClass(n.children[2], `cx-chg tone-${sideClass(c.change_pct)}`);
      setText(n.children[2], pct(c.change_pct), `Change from the previous close ${price(c.pdc)}`);
      setText(n.children[3], num(c.gap_pct) ? `gap ${pct(c.gap_pct, 1)}` : '');
      setText(n.children[4], c.tag ? (TAG_TEXT[c.tag] || words(c.tag)) : '');
    }
  }

  // The engine state is always spelled out: an empty list is never shown without its reason.
  function renderStatus(data, failure) {
    let tone = 'na', badge = 'LOADING', text = '';
    if (failure === 'missing') { badge = 'NOT AVAILABLE'; text = 'Scanner not available in this build (the Orchestrator has no /scanner endpoint).'; }
    else if (failure) {
      tone = 'warn'; badge = 'UNREACHABLE';
      text = `The Orchestrator could not be reached (${failure}).${state.hasData ? ` Showing the last data from ${clock(state.data?.as_of)} IST; it is not current.` : ''}`;
    } else if (data) {
      const age = Date.parse(data.as_of) ? (Date.now() - Date.parse(data.as_of)) / 1000 : null;
      const universe = `${data.ticking ?? '—'} of ${data.universe ?? '—'} stocks ticking`;
      if (data.engine === 'UNREACHABLE') { tone = 'bad'; badge = 'ENGINE UNREACHABLE'; text = `The signal engine cannot be reached${data.reason && !/unreachable/i.test(data.reason) ? ` (${words(data.reason)})` : ''}. No scan is running; values below, if any, are not live.`; }
      else if (data.stale) { tone = 'warn'; badge = 'STALE'; text = `Engine data is stale${data.reason ? `: ${words(data.reason)}` : ''}. ${universe}.`; }
      else if (data.session_open === false) { tone = 'na'; badge = 'MARKET CLOSED'; text = `Market closed. Last values as of ${clock(data.as_of)} IST. ${universe}.`; }
      else if (age !== null && age > STALE_AFTER_S) { tone = 'warn'; badge = 'STALE'; text = `Last scan ${Math.round(age)} s old (as of ${clock(data.as_of)} IST). ${universe}.`; }
      else { tone = 'good'; badge = 'LIVE'; text = `As of ${clock(data.as_of)} IST · ${universe} · mode ${String(data.mode || 'observe').toUpperCase()}.`; }
      const c = (data.stale || data.engine === 'UNREACHABLE') ? null : data.counts;
      if (c) text += ` Rising ${c.rising ?? '—'} · falling ${c.falling ?? '—'} · flat ${c.flat ?? '—'} · breakouts ${c.breakout ?? '—'} · breakdowns ${c.breakdown ?? '—'}.`;
    }
    setClass(engineBadge, `scan-badge scan-badge-${tone}`);
    setText(engineBadge, badge);
    setText(statusLine, text);
    setClass(statusLine, `scan-status scan-status-${tone}`);
    root.classList.toggle('scan-degraded', tone === 'warn' || tone === 'bad');
  }
  function renderNote(data) {
    const t = data?.thresholds;
    if (!t) { setText(note, 'Rising / falling = change from the previous close (PDC). Thresholds are configuration values and UNCALIBRATED.'); return; }
    setText(note, `Rising ≥ +${plain(t.min_move_pct)}% / falling ≤ −${plain(t.min_move_pct)}% from the previous close · strong ≥ ${plain(t.strong_move_pct)}% · gap ≥ ${plain(t.gap_min_pct)}% · opening range ${plain(t.orb_minutes)} min · ${t.confirm_on_close ? 'breakouts confirmed on a closed 5m bar' : 'breakouts on last price'} · top ${plain(t.top_n)} each side. UNCALIBRATED defaults, not alerts.`);
  }

  function showPill(n) {
    state.pendingChanges = n;
    pill.hidden = n <= 0;
    if (n > 0) pill.textContent = `${n} update${n === 1 ? '' : 's'} ▲`;
  }
  function render(force) {
    const data = state.data;
    if (!data) return;
    const structural = Boolean(force) || !hovering();
    let waiting = 0;
    waiting += reconcile('rising', data.rising, structural);
    waiting += reconcile('falling', data.falling, structural);
    showPill(structural ? 0 : waiting);
    renderContext(data.context);
    renderNote(data);
    applyFilter();
  }
  pill.addEventListener('click', () => render(true));
  root.addEventListener('mouseleave', () => { if (state.pendingChanges > 0) render(true); });

  // ── polling ──────────────────────────────────────────────────────────────────────────────────────────────────────
  let busy = false;
  async function poll() {
    if (busy) return;
    busy = true;
    try {
      const response = await fetch(`${API}/scanner`, {cache: 'no-store'});
      if (response.status === 404 || response.status === 501) { state.missing = true; state.data = null; state.hasData = false; reconcile('rising', [], true); reconcile('falling', [], true); showPill(0); renderContext([]); renderNote(null); renderStatus(null, 'missing'); applyFilter(); return; }
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      const data = await response.json();
      if (!data || typeof data !== 'object') throw new Error('unexpected response');
      state.missing = false;
      state.failure = null;
      state.data = data;
      state.hasData = true;
      renderStatus(data, null);
      render(false);
    } catch (error) {
      if (!state.missing) { state.failure = error?.message || 'network error'; renderStatus(null, state.failure); applyFilter(); }
    } finally { busy = false; }
  }

  // ── selection: dock + indicators ─────────────────────────────────────────────────────────────────────────────────
  function select(r) {
    selected = r.symbol;
    dockKeyIsMine = true;
    lists.rising.map.forEach(e => e.node.classList.toggle('is-selected', e.data.symbol === selected));
    lists.falling.map.forEach(e => e.node.classList.toggle('is-selected', e.data.symbol === selected));
    if (window.MIA_DESK?.selectSymbol) {
      window.MIA_DESK.selectSymbol({symbol: r.symbol, instrument_token: r.instrument_token, label: `${r.symbol} · scanner`,
        figures: [['LTP', price(r.ltp)], ['% chg', pct(r.change_pct)], ['PDC', price(r.pdc)], ['PDH', price(r.pdh)], ['PDL', price(r.pdl)]]});
    }
    ind.hidden = false;
    setText(indTitle, `Indicators · ${r.symbol}`);
    setText(indSub, '');
    setText(indStatus, 'Loading indicators…');
    loadIndicators(true);
  }
  window.addEventListener('desk-select', event => {
    dockKeyIsMine = Boolean(selected) && event.detail?.key === `ext:${selected}`;
    [lists.rising, lists.falling].forEach(ls => ls.map.forEach(e => e.node.classList.toggle('is-selected', dockKeyIsMine && e.data.symbol === selected)));
  });

  const TFS = ['5m', '15m', '60m'];
  const IND_ROWS = [['Close', 'close', price], ['EMA 9', 'ema9', price], ['EMA 21', 'ema21', price], ['EMA 44', 'ema44', price], ['EMA 200', 'ema200', price],
    ['RSI 14', 'rsi14', v => (num(v) ? v.toFixed(1) : '—')], ['ATR 14', 'atr14', price], ['Vol MA 20', 'vol_ma20', v => (num(v) ? Math.round(v).toLocaleString('en-IN') : '—')],
    ['VWAP (session)', 'vwap', price]];
  const indHeadCells = {}, indCells = {};
  {
    const thead = el('thead'), tr = el('tr');
    tr.appendChild(el('th', null, ''));
    TFS.forEach(tf => { const th = el('th', null, tf); indHeadCells[tf] = th; tr.appendChild(th); });
    thead.appendChild(tr);
    const tbody = el('tbody');
    for (const [label, key] of IND_ROWS) {
      const row = el('tr');
      row.appendChild(el('th', null, label));
      TFS.forEach(tf => { const td = el('td', null, '—'); indCells[`${tf}|${key}`] = td; row.appendChild(td); });
      tbody.appendChild(row);
    }
    indTable.append(thead, tbody);
  }
  const priceChips = {};
  for (const [key, label] of [['ltp', 'LTP'], ['pdc', 'PDC'], ['pdh', 'PDH'], ['pdl', 'PDL'], ['change_pct', '% chg'], ['gap_pct', 'Gap'], ['tag', 'Tag']]) {
    const s = el('span', 'scan-pchip');
    s.append(el('em', null, label), el('strong', null, '—'));
    priceChips[key] = s.lastChild;
    indPrice.appendChild(s);
  }
  const ruleBoxes = {};
  for (const side of ['ce', 'pe']) {
    const box = el('div', 'scan-rule');
    const head = el('div', 'scan-rule-head');
    head.append(el('b', null, side.toUpperCase()), el('span', 'scan-rule-state', '—'));
    const chips = el('div', 'scan-conds');
    box.append(head, chips);
    indRules.appendChild(box);
    ruleBoxes[side] = {state: head.lastChild, chips, ids: ''};
  }
  indRules.appendChild(el('p', 'scan-rule-pre'));
  const preNote = indRules.lastChild;

  function renderIndicators(d, symbol) {
    setText(indTitle, `Indicators · ${d.symbol || symbol}`);
    setText(indSub, `as of ${clock(d.as_of)} IST${d.indicator_backend ? ` · ${d.indicator_backend}` : ''}`);
    setText(indStatus, '');
    indStatus.hidden = true;
    ind.classList.remove('is-stale');
    const p = d.price || {};
    const pf = {ltp: price(p.ltp), pdc: price(p.pdc), pdh: price(p.pdh), pdl: price(p.pdl), change_pct: pct(p.change_pct), gap_pct: pct(p.gap_pct, 1),
      tag: p.tag ? (TAG_TEXT[p.tag] || words(p.tag)) : '—'};
    for (const [k, node] of Object.entries(priceChips)) {
      setText(node, pf[k]);
      if (k === 'change_pct' || k === 'gap_pct') setClass(node, `tone-${sideClass(p[k])}`);
    }
    const warm = d.warm || {};
    for (const tf of TFS) {
      const row = (d.tf || {})[tf] || {};
      setText(indHeadCells[tf], warm[tf] === false ? `${tf} · warming up` : tf, warm[tf] === false ? 'Not enough closed bars yet for every indicator on this timeframe' : '');
      for (const [, key, fmt] of IND_ROWS) setText(indCells[`${tf}|${key}`], fmt(row[key]));
    }
    for (const side of ['ce', 'pe']) {
      const rule = (d.rules || {})[side] || {};
      const box = ruleBoxes[side];
      setText(box.state, rule.state ? words(rule.state) : '—');
      const conds = Array.isArray(rule.conditions) ? rule.conditions : [];
      const ids = conds.map(c => c.id).join('|');
      if (ids !== box.ids) {
        box.ids = ids;
        box.chips.replaceChildren(...conds.map(c => { const s = el('span', 'scan-cond'); s.dataset.id = c.id; return s; }));
        if (!conds.length) box.chips.appendChild(el('span', 'scan-cond-none', 'no conditions reported'));
      }
      conds.forEach((c, i) => {
        const node = box.chips.children[i];
        if (!node || !node.dataset) return;
        setClass(node, `scan-cond ${c.ok === true ? 'cond-ok' : c.ok === false ? 'cond-no' : 'cond-unk'}`);
        setText(node, `${c.ok === true ? '✓' : c.ok === false ? '✗' : '?'} ${c.label || c.id || ''}`,
          `${c.id || ''}${c.id ? ': ' : ''}${c.ok === true ? 'met' : c.ok === false ? 'not met' : 'unknown (a required value is missing)'} · value ${num(c.value) ? plain(c.value) : 'unknown'}`);
      });
    }
    const f = d.prefilter;
    setText(preNote, f ? `Price-action pre-filter ${f.enabled ? 'on' : 'off'}: CE ${f.ce === true ? 'passes' : f.ce === false ? 'does not pass' : 'unknown'} · PE ${f.pe === true ? 'passes' : f.pe === false ? 'does not pass' : 'unknown'}.` : '');
  }
  function clearIndicators(message) {
    indStatus.hidden = false;
    setText(indStatus, message);
    ind.classList.add('is-stale');
  }
  let indToken = 0, indTimer = null;
  async function loadIndicators(fresh) {
    if (!selected) return;
    const symbol = selected, token = ++indToken;
    if (fresh) {
      for (const node of Object.values(indCells)) setText(node, '—');
      for (const node of Object.values(priceChips)) setText(node, '—');
      for (const box of Object.values(ruleBoxes)) { box.ids = ''; box.chips.replaceChildren(); setText(box.state, '—'); }
      setText(preNote, '');
      indStatus.hidden = false;
    }
    try {
      const response = await fetch(`${API}/indicators/${encodeURIComponent(symbol)}`, {cache: 'no-store'});
      if (token !== indToken) return;
      if (response.status === 404 || response.status === 422) { clearIndicators(`No indicator data for ${symbol}: the engine does not know this symbol (or indicators are not available in this build).`); return; }
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      const data = await response.json();
      if (token !== indToken) return;
      renderIndicators(data, symbol);
    } catch (error) {
      if (token === indToken) clearIndicators(`Indicators unavailable (${error?.message || 'network error'}). Values shown are the last received, if any.`);
    }
  }

  poll();
  setInterval(() => { if (!document.hidden) poll(); }, POLL_MS);
  indTimer = setInterval(() => { if (!document.hidden && selected && root.open) loadIndicators(false); }, POLL_MS);
  root.addEventListener('toggle', () => { if (root.open && !document.hidden) poll(); });
  window.MIA_SCANNER = {poll, select: sym => { const e = lists.rising.map.get(sym) || lists.falling.map.get(sym); if (e) select(e.data); }};
})();
