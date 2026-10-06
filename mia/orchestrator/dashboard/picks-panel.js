"use strict";
// T-327 (R-093): "Today's picks" - the breakout / breakdown watch board on the Orchestrator desk. Up to 5 stocks that are
// nearing a trigger, each with ENTRY / SL / T1-T3, how far price is from the trigger, and why it was chosen (the Liquide-style
// board the user asked for). DECISION SUPPORT ONLY: nothing here is an order, an approval or an alert; the selection rules
// are UNPROVEN and the label says so. Data comes from ONE same-origin endpoint, GET /api/orchestrator/picks; the browser
// never talks to the engine port or to Kite. Server text is written with textContent only. The only thing stored in the
// browser is the open/closed preference of the panel.
//
// Stability (the user's key complaint is things that jump): the 5 slot rows are persistent DOM nodes patched in place;
// slot order and membership change only when the SERVER payload changes them (it freezes between re-rank times) and never
// while the pointer is over the panel (a pill "N updates ▲" applies them on pointer-leave or on click; numbers still patch
// in place). A changed number flashes for 600 ms without moving anything; a status change adds a short row highlight. An
// expanded row is never opened or closed by a poll. Selecting a stock only drives the chart dock; it never reorders.
(() => {
  const root = document.getElementById('picks-panel');
  if (!root) return;
  const POLL_MS = 10000;
  const STALE_AFTER_S = 45;       // as_of older than this while the session is open is shown as stale
  const FLASH_MS = 600;
  const MAX_EVENTS = 10;
  const API = '/api/orchestrator/picks';

  const el = (tag, cls, text) => { const n = document.createElement(tag); if (cls) n.className = cls; if (text !== undefined) n.textContent = text; return n; };
  const setClass = (node, cls) => { if (node.className !== cls) node.className = cls; };
  const num = v => typeof v === 'number' && Number.isFinite(v);
  const price = v => num(v) ? v.toLocaleString('en-IN', {minimumFractionDigits: 2, maximumFractionDigits: 2}) : '—';
  const one = v => num(v) ? v.toFixed(1) : '—';
  const signedPct = v => num(v) ? `${v > 0 ? '+' : v < 0 ? '−' : ''}${Math.abs(v).toFixed(1)}%` : '—';
  const clockHM = iso => (iso && !Number.isNaN(Date.parse(iso)))
    ? new Date(iso).toLocaleTimeString('en-IN', {timeZone: 'Asia/Kolkata', hour12: false, hour: '2-digit', minute: '2-digit'}) : '—';
  const clockHMS = iso => (iso && !Number.isNaN(Date.parse(iso)))
    ? new Date(iso).toLocaleTimeString('en-IN', {timeZone: 'Asia/Kolkata', hour12: false}) : '—';
  const words = s => String(s || '').replaceAll('_', ' ');
  const pref = (key, fallback) => { try { const v = localStorage.getItem(key); return v === null ? fallback : v === '1'; } catch { return fallback; } };
  const setPref = (key, on) => { try { localStorage.setItem(key, on ? '1' : '0'); } catch {} };
  const phone = () => Boolean(window.matchMedia && window.matchMedia('(max-width: 480px)').matches);
  const istNow = () => new Intl.DateTimeFormat('en-GB', {timeZone: 'Asia/Kolkata', hour: '2-digit', minute: '2-digit', hourCycle: 'h23'}).format(new Date());
  const arr = v => Array.isArray(v) ? v : [];
  const str = v => (v === null || v === undefined) ? '' : String(v);

  // ── status vocabulary ────────────────────────────────────────────────────────────────────────────────────────────
  const STATUS = {
    WATCHING: ['WATCHING', 'st-watching', 'Qualifies for the board; not yet near its trigger level.'],
    NEAR: ['NEAR', 'st-near', 'Within the near-trigger distance (ATR) of its entry level.'],
    TRIGGERED: ['TRIGGERED', 'st-trig', 'The trigger level was crossed and the rule was met on a closed candle (a rule match, not a validation). The pick is locked for today.'],
    ACTIVE: ['ACTIVE', 'st-trig', 'Triggered and still running; entry, SL and targets are locked.'],
    T1: ['T1 HIT', 'st-hit', 'Target 1 reached.'], T2: ['T2 HIT', 'st-hit', 'Target 2 reached.'], T3: ['T3 HIT', 'st-hit', 'Target 3 reached.'],
    STOP: ['STOP', 'st-stop', 'The stop was hit.'],
    INVALID: ['INVALID', 'st-off', 'The setup no longer holds (the idea was invalidated before it triggered).'],
    EXPIRED: ['EXPIRED', 'st-off', 'The setup timed out without triggering.'],
    CAP_REACHED: ['CAP', 'st-cap', 'The daily limit of triggered picks was reached; no new triggers are taken today.'],
  };
  const TRIGGERED_SET = new Set(['TRIGGERED', 'ACTIVE', 'T1', 'T2', 'T3', 'STOP']);
  const ACK = {NONE: ['—', 'ack-none', 'Not yet acknowledged by you or the Orchestrator'], ACKNOWLEDGED: ['ACK', 'ack-ack', 'Acknowledged'],
    APPROVED: ['APPROVED', 'ack-ok', 'Approved by the Orchestrator'], REJECTED: ['REJECTED', 'ack-no', 'Rejected']};
  const KIND_TEXT = {PDH: 'PDH ▲', PDL: 'PDL ▼', ORB_HIGH: 'ORB ▲', ORB_LOW: 'ORB ▼', '20D_HIGH': '20D ▲', '20D_LOW': '20D ▼', OTHER: 'LEVEL'};
  const KIND_HELP = {PDH: 'Previous day high', PDL: 'Previous day low', ORB_HIGH: 'Opening range high', ORB_LOW: 'Opening range low',
    '20D_HIGH': '20-day high', '20D_LOW': '20-day low', OTHER: 'Other trigger level'};
  const PARTS = [['momentum', 'Momentum'], ['proximity', 'Proximity'], ['rvol', 'Rel volume'], ['market', 'Market'], ['rr', 'Reward : risk'],
    ['liquidity', 'Liquidity'], ['compression', 'Compression']];

  // ── DOM skeleton ─────────────────────────────────────────────────────────────────────────────────────────────────
  root.className = 'mon-section pk-panel';
  root.setAttribute('aria-label', "Today's picks");
  root.open = pref('picks-open', !phone());
  const summary = el('summary', 'pk-summary');
  const title = el('span', 'pk-title', 'Watchlist candidates (max 5, ranked by uncalibrated points)');
  const unproven = el('span', 'pk-unproven', 'Decision support · not orders · UNPROVEN selection');
  unproven.title = 'These are candidates for you to look at, not instructions. The ranking rules are UNCALIBRATED and not validated on this system. Nothing here creates an alert, an approval or an order.';
  const engineBadge = el('span', 'pk-badge pk-badge-na', 'LOADING');
  const countBadge = el('span', 'pk-count', '');
  const pill = el('button', 'new-pill pk-pill');
  pill.type = 'button';
  pill.hidden = true;
  pill.title = 'The server changed which stocks are on the board while your pointer was over it. Click to apply, or just move the pointer away.';
  summary.append(title, unproven, engineBadge, countBadge, pill);
  const body = el('div', 'pk-body');
  const statusLine = el('p', 'pk-statusline');
  statusLine.setAttribute('role', 'status');
  const headText = el('span', 'pk-status-head');
  const reasonText = el('span', 'pk-status-reason');
  statusLine.append(headText, reasonText);
  const simBanner = el('p', 'pk-sim', 'SIMULATED DATA: demo / replay values, not live recommendations');
  simBanner.hidden = true;

  const COLS = [['#', 'c-slot'], ['Symbol', 'c-sym'], ['Side', 'c-side'], ['Status', 'c-status'], ['Entry · SL', 'c-es'], ['T1 · T2', 'c-tt'],
    ['R:R', 'c-rr'], ['LTP', 'c-ltp'], ['To trigger', 'c-dist']];
  const makeHead = () => {
    const head = el('div', 'pk-row pk-headrow');
    head.setAttribute('role', 'row');
    COLS.forEach(([name, cls]) => { const c = el('span', `pk-c ${cls}`, name); c.setAttribute('role', 'columnheader'); head.appendChild(c); });
    return head;
  };
  const table = el('div', 'pk-table');
  table.setAttribute('role', 'table');
  table.setAttribute('aria-label', "Today's picks, one row per slot");
  const headWrap = el('div', 'pk-head');
  headWrap.setAttribute('role', 'rowgroup');
  headWrap.appendChild(makeHead());
  const mainBody = el('div', 'pk-rows');
  mainBody.setAttribute('role', 'rowgroup');
  table.append(headWrap, mainBody);

  const foot = el('div', 'pk-foot');
  const moreBox = el('details', 'pk-sub-box pk-more');
  const moreSum = el('summary', null, 'More candidates (0)');
  const moreTable = el('div', 'pk-table pk-more-table');
  moreTable.setAttribute('role', 'table');
  moreTable.setAttribute('aria-label', 'More candidates');
  const moreHead = el('div', 'pk-head');
  moreHead.setAttribute('role', 'rowgroup');
  moreHead.appendChild(makeHead());
  const moreBody = el('div', 'pk-rows');
  moreBody.setAttribute('role', 'rowgroup');
  const moreEmpty = el('p', 'pk-empty', 'No further candidates right now.');
  moreTable.append(moreHead, moreBody);
  moreBox.append(moreSum, moreTable, moreEmpty);
  const evBox = el('details', 'pk-sub-box pk-events');
  const evSum = el('summary', null, 'Events (0)');
  const evList = el('ol', 'pk-ev-list');
  const evEmpty = el('p', 'pk-empty', 'No events yet today.');
  evBox.append(evSum, evList, evEmpty);
  foot.append(moreBox, evBox);
  body.append(statusLine, simBanner, table, foot);
  root.replaceChildren(summary, body);
  root.addEventListener('toggle', () => setPref('picks-open', root.open));

  // Move into the desk's left column directly below Active trades (above waiting / approval queue). If the desk is not
  // there (older build) the panel stays where index.html put it.
  function mount() {
    const left = document.querySelector('.desk-left');
    const active = left && left.querySelector('.mon-active');
    if (!left || !active) return false;
    if (active.nextElementSibling !== root) active.after(root);
    return true;
  }
  if (!mount()) {
    let tries = 0;
    const retry = setInterval(() => { tries += 1; if (mount() || tries > 20) clearInterval(retry); }, 500);
  }
  root.hidden = false;

  // ── state ────────────────────────────────────────────────────────────────────────────────────────────────────────
  const state = {data: null, failure: null, missing: false, rules: {}, slots: 5};
  let applied = null;                           // what the DOM currently shows (membership + order); null until the first payload
  let pending = null;                           // newest payload whose membership change was held back by hover
  let busy = false, applyNow = false, selected = null, selSig = '';
  const mainEntries = [];                       // persistent slot rows
  const moreEntries = new Map();                // symbol -> entry
  const hovering = () => !applyNow && root.matches(':hover');

  // ── tiny helpers that never move anything ───────────────────────────────────────────────────────────────────────
  const flash = node => {
    node.classList.remove('pk-flash');
    void node.offsetWidth;
    node.classList.add('pk-flash');
    clearTimeout(node.__fl);
    node.__fl = setTimeout(() => node.classList.remove('pk-flash'), FLASH_MS);
  };
  // text + optional title; flashes only when an already-shown value changes
  const put = (node, text, quiet, title) => {
    if (node.textContent !== text) { const had = node.textContent !== ''; node.textContent = text; if (!quiet && had) flash(node); }
    if (title !== undefined && node.title !== title) node.title = title;
  };
  const span = (cls, text) => el('span', cls, text);
  const chip = (cls, text) => el('span', `pk-chip ${cls}`, text);

  // ── row factory ──────────────────────────────────────────────────────────────────────────────────────────────────
  function makeEntry(slot, kind) {
    const node = el('div', 'pk-item');
    node.setAttribute('role', 'rowgroup');
    const row = el('div', 'pk-row pk-data');
    row.setAttribute('role', 'row');
    const c = {};
    const cell = (cls, ...kids) => { const n = el('span', `pk-c ${cls}`); n.setAttribute('role', 'cell'); n.append(...kids); c[cls] = n; return n; };
    c.slotNum = span('pk-slotnum', kind === 'main' ? String(slot) : '·');
    c.lock = span('pk-lock', '🔒');
    c.lock.hidden = true;
    c.lock.title = 'Locked: a triggered pick keeps its slot, entry, SL and targets for the rest of the day.';
    c.symLine = el('span', 'pk-l1');
    c.symLine.prepend(c.lock);
    c.trig = chip('pk-kind', '');
    c.rvol = span('pk-rvol', '');
    c.sub = el('span', 'pk-l2');
    c.sub.append(c.trig, c.rvol);
    c.side = chip('pk-side', '—');
    c.sideL1 = el('span', 'pk-l1'); c.sideL1.appendChild(c.side);
    c.ack = chip('pk-ack ack-none', '—');
    c.sideL2 = el('span', 'pk-l2'); c.sideL2.appendChild(c.ack);
    c.stChip = chip('pk-status', '—');
    c.score = span('pk-score', '');
    c.stLine1 = el('span', 'pk-l1');
    c.stLine1.appendChild(c.stChip);
    c.stLine2 = el('span', 'pk-l2');
    c.partial = chip('pk-partial', 'partial'); c.partial.hidden = true;   // score_is_partial: some score components had no data
    c.stLine2.append(c.score, c.partial);
    c.entry = span('pk-v pk-entry', '—'); c.sl = span('pk-v pk-sl', '—'); c.t1 = span('pk-v pk-t1', '—'); c.t2 = span('pk-v pk-t2', '—');
    c.rr = span('pk-v', '—');
    c.ltp = span('pk-v pk-ltpv', '—'); c.chg = span('pk-v pk-chg', '');
    c.dtext = span('pk-dtext', '—');
    c.bar = el('span', 'pk-bar'); c.barFill = el('i'); c.bar.appendChild(c.barFill);
    row.append(
      cell('c-slot', c.slotNum),
      cell('c-sym', c.symLine, c.sub),
      cell('c-side', c.sideL1, c.sideL2),
      cell('c-status', c.stLine1, c.stLine2),
      cell('c-es', c.entry, c.sl),
      cell('c-tt', c.t1, c.t2),
      cell('c-rr', c.rr),
      cell('c-ltp', c.ltp, c.chg),
      cell('c-dist', c.dtext, c.bar));
    const detail = el('div', 'pk-detail');
    detail.setAttribute('role', 'row');
    detail.hidden = true;
    node.append(row, detail);
    const e = {node, row, detail, c, kind, slot, data: null, symbol: '', status: '', expanded: false, built: null, bitsFor: '', chgTimer: null, quiet: true};
    row.addEventListener('click', event => {
      if (event.target.closest('.kite-copy')) return;
      if (event.target.closest('.kite-symbol')) { select(e); return; }
      if (event.target.closest('.pk-detail')) return;
      toggle(e);
    });
    row.addEventListener('keydown', event => {
      if (event.target === row && (event.key === 'Enter' || event.key === ' ')) { event.preventDefault(); toggle(e); return; }
      if (event.target.classList?.contains('kite-symbol') && (event.key === 'Enter' || event.key === ' ')) { event.preventDefault(); select(e); }
    });
    return e;
  }
  function rowClass(e) {
    const st = e.data ? (STATUS[e.status] || ['', 'st-watching'])[1] : 'pk-empty-row';
    return `pk-row pk-data ${st}${e.data ? '' : ' is-empty'}${e.data && e.data.locked ? ' is-locked' : ''}${e.expanded ? ' is-open' : ''}${e.chg ? ' pk-chg-row' : ''}` +
      `${e.data && selected && selected === e.symbol ? ' is-selected' : ''}${e.stale ? ' is-stale' : ''}`;
  }
  function restyle(e) { setClass(e.row, rowClass(e)); }
  function toggle(e) {
    if (!e.data) return;
    e.expanded = !e.expanded;
    e.row.setAttribute('aria-expanded', String(e.expanded));
    e.detail.hidden = !e.expanded;
    if (e.expanded) { buildDetail(e); patchDetail(e, e.data, true); }
    restyle(e);
  }

  function kindText(p) { const k = p.trigger && p.trigger.kind; return k ? (KIND_TEXT[k] || words(k)) : '—'; }
  function distanceScale() { return (num(state.rules.near_atr) && state.rules.near_atr > 0 ? state.rules.near_atr : 0.5) * 4; }
  // 0 = far (>= 4 x the near distance, 2 ATR with the default), 1 = at the trigger or already past it.
  function progress(p, st) {
    if (TRIGGERED_SET.has(st)) return 1;
    if (num(p.distance_atr)) return Math.max(0, Math.min(1, 1 - Math.abs(p.distance_atr) / distanceScale()));
    if (num(p.distance_pct)) return Math.max(0, Math.min(1, 1 - Math.abs(p.distance_pct) / 2));
    return null;
  }

  function patchRow(e, p, quiet) {
    const c = e.c;
    const symbolChanged = Boolean(p) && e.symbol !== p.symbol;
    const q = quiet || e.quiet || symbolChanged;
    e.data = p;
    if (!p) {
      e.symbol = ''; e.status = ''; e.stale = false;
      e.row.removeAttribute('aria-expanded');
      e.row.tabIndex = -1;
      c.lock.hidden = true;
      if (e.bitsFor) { c.symLine.replaceChildren(c.lock); e.bitsFor = ''; }
      if (!c.symLine.querySelector('.pk-none')) c.symLine.appendChild(span('pk-none', 'no pick yet'));
      put(c.trig, '', true); c.trig.hidden = true;
      put(c.rvol, '', true); put(c.side, '—', true); setClass(c.side, 'pk-chip pk-side'); put(c.ack, '—', true); setClass(c.ack, 'pk-chip pk-ack ack-none');
      put(c.stChip, '—', true); setClass(c.stChip, 'pk-chip pk-status'); put(c.score, '', true);
      [c.entry, c.sl, c.t1, c.t2, c.rr, c.ltp].forEach(n => put(n, '—', true));
      put(c.chg, '', true); put(c.dtext, '—', true); c.barFill.style.width = '0%';
      if (e.expanded) { e.expanded = false; e.detail.hidden = true; }
      restyle(e);
      return;
    }
    const st = str(p.status).toUpperCase();
    if (e.symbol !== p.symbol) {
      // a different stock in this slot (only ever applied on the server's re-rank, never while hovering)
      if (e.symbol) { e.expanded = false; e.detail.hidden = true; e.built = null; }
      e.symbol = p.symbol; e.status = ''; e.stale = false;
      c.symLine.replaceChildren(c.lock);
      const bits = window.MIA_DESK?.kiteSymbolBits ? window.MIA_DESK.kiteSymbolBits({tradingsymbol: p.symbol, exchange: 'NSE'}) : [el('code', 'kite-symbol', p.symbol)];
      bits.forEach(b => { if (b.classList.contains('kite-symbol')) { b.tabIndex = 0; b.setAttribute('role', 'button'); b.setAttribute('aria-label', `Show ${p.symbol} on the chart`); b.title = `${p.name || p.symbol}: click to show on the chart. Kite tradingsymbol NSE:${p.symbol}`; } });
      c.symLine.append(...bits);
      e.bitsFor = p.symbol;
      e.row.tabIndex = 0;
      e.row.setAttribute('aria-expanded', String(e.expanded));
    }
    if (e.status && e.status !== st && !q) markChanged(e);
    e.status = st;
    const sdef = STATUS[st] || [words(st) || '—', 'st-off', 'Status not recognised by this build.'];
    c.lock.hidden = !p.locked;
    put(c.slotNum, e.kind === 'main' ? String(e.slot) : '·', true);
    const buy = str(p.side).toUpperCase() === 'BUY', sell = str(p.side).toUpperCase() === 'SELL';
    put(c.side, buy ? '▲ BUY' : sell ? '▼ SELL' : '—', q);
    c.trig.hidden = false;
    put(c.trig, kindText(p), q, p.trigger ? `${KIND_HELP[p.trigger.kind] || 'Trigger level'}${num(p.trigger.level) ? ` ${price(p.trigger.level)}` : ''}${state.rules.confirm_on_close ? ' · rule met on a closed candle' : ''}` : 'No trigger level');
    put(c.rvol, num(p.rel_volume) ? `vol ${p.rel_volume.toFixed(1)}×` : 'vol —', q, 'Volume relative to its usual level at this time of day');
    const ak = ACK[str(p.ack && p.ack.state).toUpperCase()] || ACK.NONE;
    put(c.ack, ak[0], q, `${ak[2]}${p.ack && p.ack.at ? ` · ${clockHM(p.ack.at)} IST` : ''}${p.ack && p.ack.by ? ` · by ${p.ack.by}` : ''}`);
    setClass(c.ack, `pk-chip pk-ack ${ak[1]}`);
    put(c.stChip, sdef[0], q, sdef[2]);
    setClass(c.stChip, `pk-chip pk-status ${sdef[1]}`);
    put(c.score, num(p.score) ? `board points ${Math.round(p.score * 10) / 10}` : 'board points —', q, 'Rank points of the selection rules: uncalibrated, not a probability and not expected profit (UNPROVEN). The order is by points, not by expected profit. Expand the row to see its parts.');
    const miss = arr(p.score_missing).map(str).filter(Boolean);
    c.partial.hidden = !(p.score_is_partial === true || miss.length);
    put(c.partial, 'partial', true, `Partial score: no data for ${miss.join(', ') || 'some components'}; the rank was computed without them.`);
    const L = p.levels || {}, tg = arr(L.targets);
    put(c.entry, price(L.entry), q, 'Entry (trigger level)');
    put(c.sl, price(L.stop), q, 'Stop-loss');
    put(c.t1, price(tg[0]), q, 'Target 1'); put(c.t2, price(tg[1]), q, 'Target 2');
    put(c.rr, num(L.rr_t1) ? L.rr_t1.toFixed(1) : '—', q, 'Reward : risk to target 1');
    put(c.ltp, price(p.ltp), q);
    e.stale = num(p.tick_age_s) && p.tick_age_s > 60;
    c.ltp.title = e.stale ? `Last tick ${Math.round(p.tick_age_s)} s ago: price may be stale` : '';
    put(c.chg, signedPct(p.change_pct), q);
    setClass(c.chg, `pk-v pk-chg ${num(p.change_pct) ? (p.change_pct > 0 ? 'up' : p.change_pct < 0 ? 'down' : 'flat') : 'na'}`);
    let dtext;
    if (TRIGGERED_SET.has(st)) dtext = num(p.triggered_price) ? `trig ${price(p.triggered_price)}` : 'triggered';
    else if (!num(p.distance_pct) && !num(p.distance_atr)) dtext = '—';
    else dtext = `${num(p.distance_pct) ? `${Math.abs(p.distance_pct).toFixed(1)}%` : '—'} · ${num(p.distance_atr) ? `${Math.abs(p.distance_atr).toFixed(1)} ATR` : '— ATR'}`;
    put(c.dtext, dtext, q, `Distance from the trigger/entry level${TRIGGERED_SET.has(st) ? ' (already triggered: shows the trigger price)' : ''}. The bar fills as price approaches the entry.`);
    const prog = progress(p, st);
    const w = prog === null ? '0%' : `${Math.round(prog * 100)}%`;
    if (c.barFill.style.width !== w) c.barFill.style.width = w;
    c.bar.classList.toggle('is-unknown', prog === null);
    if (e.expanded) { buildDetail(e); patchDetail(e, p, q); }
    restyle(e);
    e.quiet = false;
  }
  function markChanged(e) {
    e.chg = true;
    clearTimeout(e.chgTimer);
    e.chgTimer = setTimeout(() => { e.chg = false; restyle(e); }, 1800);
  }

  // ── detail (built once when first expanded, then patched) ────────────────────────────────────────────────────────
  const FIGS = [['ltp', 'LTP'], ['chg', 'Change'], ['dist', 'To trigger'], ['rr', 'R:R (T1)'], ['rvol', 'Rel vol'], ['score', 'Score'], ['trig', 'Trigger'], ['t3', 'T3']];
  function buildDetail(e) {
    if (e.built) return;
    const d = {};
    const cellEl = el('div', 'pk-dcell');
    cellEl.setAttribute('role', 'cell');
    d.figs = el('div', 'pk-figs'); d.fig = {};
    FIGS.forEach(([k, label]) => { const f = el('span', 'pk-fig'); f.append(el('em', null, label)); d.fig[k] = el('strong', null, '—'); f.appendChild(d.fig[k]); d.figs.appendChild(f); });
    d.ladder = el('div', 'pk-ladder'); d.ladder.setAttribute('role', 'img');
    d.track = el('div', 'pk-track'); d.ladder.appendChild(d.track);
    d.marks = {};
    [['sl', 'SL', 'a'], ['entry', 'ENTRY', 'b'], ['t1', 'T1', 'c'], ['t2', 'T2', 'a'], ['t3', 'T3', 'b'], ['ltp', 'LTP', 'ltp']].forEach(([k, label, lane]) => {
      const m = el('span', `pk-mark mk-${k} lane-${lane}`); m.append(el('i'), el('b', null, label));
      d.marks[k] = m; d.ladder.appendChild(m);
    });
    d.cols = el('div', 'pk-dcols');
    d.partsBox = el('div', 'pk-parts');
    d.partsBox.appendChild(el('h5', null, 'Score parts'));
    d.part = {};
    PARTS.forEach(([k, label]) => {
      const r = el('div', 'pk-part'); const bar = el('span', 'pk-pbar'); const fill = el('i'); bar.appendChild(fill);
      const val = el('span', 'pk-pval', '—'); r.append(el('span', 'pk-plabel', label), bar, val); d.partsBox.appendChild(r); d.part[k] = {fill, val};
    });
    d.whyBox = el('div', 'pk-why'); d.whyBox.appendChild(el('h5', null, 'Why it is on the board'));
    d.why = el('ul'); d.whyBox.appendChild(d.why);
    d.blockBox = el('div', 'pk-blocked'); d.blockBox.appendChild(el('h5', null, 'Blocked by'));
    d.blocked = el('ul'); d.blockBox.appendChild(d.blocked);
    const right = el('div', 'pk-dright'); right.append(d.whyBox, d.blockBox);
    d.cols.append(d.partsBox, right);
    d.backtest = el('p', 'pk-line pk-backtest');
    d.contract = el('p', 'pk-line pk-contract');
    d.tags = el('p', 'pk-line pk-tags');
    d.times = el('p', 'pk-line pk-times');
    d.actions = el('p', 'pk-line pk-actions');
    d.chartBtn = el('button', 'btn btn-small', 'Show on chart');
    d.chartBtn.type = 'button';
    d.chartBtn.addEventListener('click', () => select(e));
    d.actions.appendChild(d.chartBtn);
    d.sig = {};
    cellEl.append(d.figs, d.ladder, d.cols, d.backtest, d.contract, d.tags, d.times, d.actions);
    e.detail.replaceChildren(cellEl);
    window.MIA_COACH && MIA_COACH.attach(cellEl, {kind: 'pick', item: () => e.data});   // T-340 (information only)
    e.built = d;
  }
  const fillList = (ul, items, empty, key, d) => {
    const sig = items.join('\u0001');
    if (d.sig[key] === sig) return;
    d.sig[key] = sig;
    if (!items.length) { ul.replaceChildren(el('li', 'pk-none', empty)); return; }
    ul.replaceChildren(...items.map(t => el('li', null, str(t))));
  };
  function contractText(c) {
    if (!c || typeof c !== 'object') return '';
    const name = c.tradingsymbol || c.symbol || c.name;
    const bits = [];
    const lot = Number(c.lot_size);   // the payload's own lot size (never assumed); unknown shows nothing
    if (Number.isFinite(lot) && lot > 0) bits.push(`Lot ${lot}`);
    for (const [k, v] of Object.entries(c)) {
      if (k === 'tradingsymbol' || k === 'symbol' || k === 'name' || k === 'lot_size') continue;
      if (typeof v === 'number' || typeof v === 'string') bits.push(`${words(k)} ${typeof v === 'number' ? price(v) : v}`);
      if (bits.length >= 6) break;
    }
    return `${name ? `${name} · ` : ''}${bits.join(' · ')}`.replace(/ · $/, '');
  }
  function patchDetail(e, p, quiet) {
    const d = e.built;
    if (!d || !p) return;
    const L = p.levels || {}, tg = arr(L.targets), st = str(p.status).toUpperCase();
    const f = d.fig;
    put(f.ltp, price(p.ltp), quiet); put(f.chg, signedPct(p.change_pct), quiet);
    put(f.dist, TRIGGERED_SET.has(st) ? (num(p.triggered_price) ? `trig ${price(p.triggered_price)}` : 'triggered')
      : `${num(p.distance_pct) ? `${Math.abs(p.distance_pct).toFixed(2)}%` : '—'} · ${num(p.distance_atr) ? `${Math.abs(p.distance_atr).toFixed(2)} ATR` : '—'}`, quiet);
    put(f.rr, num(L.rr_t1) ? L.rr_t1.toFixed(2) : '—', quiet);
    put(f.rvol, num(p.rel_volume) ? `${p.rel_volume.toFixed(2)}×` : '—', quiet);
    put(f.score, num(p.score) ? String(Math.round(p.score * 10) / 10) : '—', quiet);
    put(f.trig, p.trigger ? `${KIND_HELP[p.trigger.kind] || words(p.trigger.kind) || 'level'} ${price(p.trigger.level)}` : '—', quiet);
    put(f.t3, price(tg[2]), quiet);
    // ladder: SL ... entry ... targets on one price axis, LTP marker below; fixed lanes so labels never swap places
    const vals = {sl: L.stop, entry: L.entry, t1: tg[0], t2: tg[1], t3: tg[2]};
    const have = Object.values(vals).filter(num);
    const lo = have.length ? Math.min(...have) : 0, hi = have.length ? Math.max(...have) : 0, spanV = hi - lo;
    const pos = v => spanV > 0 ? Math.max(0, Math.min(100, (v - lo) / spanV * 100)) : 50;
    for (const [k, m] of Object.entries(d.marks)) {
      const v = k === 'ltp' ? p.ltp : vals[k];
      if (!num(v) || (!have.length)) { m.hidden = true; continue; }
      m.hidden = false;
      const left = `${Math.max(7, Math.min(93, pos(v))).toFixed(1)}%`;
      if (m.style.left !== left) m.style.left = left;
      const label = m.querySelector('b');
      put(label, `${k === 'ltp' ? 'LTP' : k === 'sl' ? 'SL' : k === 'entry' ? 'ENTRY' : k.toUpperCase()} ${price(v)}`, true);
    }
    d.ladder.setAttribute('aria-label', `Levels: SL ${price(L.stop)}, entry ${price(L.entry)}, T1 ${price(tg[0])}, T2 ${price(tg[1])}, T3 ${price(tg[2])}, LTP ${price(p.ltp)}`);
    d.ladder.classList.toggle('is-empty', !have.length);
    // parts
    const parts = p.score_parts && typeof p.score_parts === 'object' ? p.score_parts : {};
    const vs = Object.values(parts).filter(num);
    const scale100 = vs.some(v => v > 1.0001);   // a part is 0..1 or 0..100: scaled by what the server sends
    d.partsBox.hidden = !vs.length;
    for (const [k] of PARTS) {
      const v = parts[k];
      const w = num(v) ? `${Math.max(0, Math.min(100, scale100 ? v : v * 100)).toFixed(0)}%` : '0%';
      if (d.part[k].fill.style.width !== w) d.part[k].fill.style.width = w;
      put(d.part[k].val, num(v) ? String(Math.round(v * 100) / 100) : '—', quiet);
    }
    fillList(d.why, arr(p.why), 'No reasons supplied.', 'why', d);
    fillList(d.blocked, arr(p.blocked_by), 'No block rule applies to picks except a stale quote. This is not a risk check.', 'blk', d);
    d.blockBox.classList.toggle('has-blockers', arr(p.blocked_by).length > 0);
    const bt = p.backtest && typeof p.backtest === 'object' ? p.backtest : null;
    const btOk = Boolean(bt) && str(bt.status).toUpperCase() !== 'MISSING' && (str(bt.verdict) !== '' || num(bt.n));
    let btText;
    if (!bt || !btOk) btText = 'Backtest: no backtest evidence for this setup (UNPROVEN: do not treat the rank as validated).';
    else {
      const ci = arr(bt.hit_rate_ci);
      const hr = num(bt.hit_rate) ? `${(bt.hit_rate <= 1 ? bt.hit_rate * 100 : bt.hit_rate).toFixed(0)}%${num(ci[0]) && num(ci[1]) ? ` (${(ci[0] <= 1 ? ci[0] * 100 : ci[0]).toFixed(0)}–${(ci[1] <= 1 ? ci[1] * 100 : ci[1]).toFixed(0)}%)` : ''}` : '—';
      const mr = num(bt.mean_r_after_costs) ? `${bt.mean_r_after_costs > 0 ? '+' : bt.mean_r_after_costs < 0 ? '−' : ''}${Math.abs(bt.mean_r_after_costs).toFixed(2)}R` : '—';
      btText = `Backtest${num(bt.mean_r_after_costs) && bt.mean_r_after_costs < 0 ? ' (LOSES MONEY after costs)' : ''}: ${str(bt.verdict) || '—'} · n ${num(bt.n) ? bt.n : '—'} · hit rate ${hr} · mean ${mr} after costs · ${str(bt.window) || '—'} · ${str(bt.source) || '—'}${bt.status ? ` · ${str(bt.status)}` : ''}`;
    }
    put(d.backtest, btText, true);
    d.backtest.classList.toggle('is-missing', !bt || !btOk);
    const ct = contractText(p.contract_to_watch);
    put(d.contract, ct ? `Contract to watch: ${ct}` : '', true);
    d.contract.hidden = !ct;
    const tagSig = arr(p.tags).join('|');
    if (d.sig.tags !== tagSig) { d.sig.tags = tagSig; d.tags.replaceChildren(...arr(p.tags).map(t => el('span', 'pk-tag', words(t)))); }
    d.tags.hidden = !arr(p.tags).length;
    const t = [];
    if (p.added_at) t.push(`added ${clockHM(p.added_at)} IST`);
    if (p.triggered_at) t.push(`triggered ${clockHM(p.triggered_at)} IST${num(p.triggered_price) ? ` at ${price(p.triggered_price)}` : ''}`);
    if (p.outcome && typeof p.outcome === 'object') t.push(`outcome ${words(p.outcome.result)}${num(p.outcome.r) ? ` ${p.outcome.r > 0 ? '+' : p.outcome.r < 0 ? '−' : ''}${Math.abs(p.outcome.r).toFixed(1)}R` : ''}`);
    if (num(p.tick_age_s)) t.push(`last tick ${Math.round(p.tick_age_s)} s ago`);
    if (p.idea_id) t.push(`idea ${p.idea_id}`);
    put(d.times, t.join(' · '), true);
  }

  // ── reconcile ────────────────────────────────────────────────────────────────────────────────────────────────────
  for (let i = 1; i <= state.slots; i += 1) { const e = makeEntry(i, 'main'); mainEntries.push(e); mainBody.appendChild(e.node); patchRow(e, null, true); }
  function ensureSlots(n) {
    while (mainEntries.length < n) { const e = makeEntry(mainEntries.length + 1, 'main'); mainEntries.push(e); mainBody.appendChild(e.node); patchRow(e, null, true); }
    while (mainEntries.length > n && !mainEntries.at(-1).data) { mainEntries.pop().node.remove(); }
    state.slots = mainEntries.length;
  }
  const evKey = ev => `${ev.time}|${ev.symbol}|${ev.event}|${ev.price}`;
  function layoutOf(data) {
    const picks = arr(data.picks), n = Math.max(1, Math.min(10, num(data.rules?.max_picks) ? data.rules.max_picks : 5));
    const main = Array.from({length: n}, () => '');
    picks.forEach((p, i) => { const s = num(p.slot) && p.slot >= 1 && p.slot <= n ? p.slot : i + 1; if (s <= n && !main[s - 1]) main[s - 1] = p.symbol; });
    return {main, more: arr(data.more).map(p => p.symbol), ev: events(data).map(evKey).join('\u0001'), n};
  }
  function events(data) {
    const list = arr(data.events).filter(ev => ev && typeof ev === 'object');
    const times = list.map(ev => Date.parse(ev.time));
    const ordered = times.every(t => !Number.isNaN(t)) ? list.map((ev, i) => [times[i], i, ev]).sort((a, b) => b[0] - a[0] || b[1] - a[1]).map(x => x[2]) : list.slice().reverse();
    return ordered.slice(0, MAX_EVENTS);
  }
  function diffCount(a, b) {
    let n = 0;
    for (let i = 0; i < Math.max(a.main.length, b.main.length); i += 1) if ((a.main[i] || '') !== (b.main[i] || '')) n += 1;
    const A = new Set(a.more), B = new Set(b.more);
    n += [...A].filter(s => !B.has(s)).length + [...B].filter(s => !A.has(s)).length;
    if (!n && a.more.join() !== b.more.join()) n += 1;
    if (a.ev !== b.ev) n += 1;
    return n;
  }
  function bySymbolMap(data) {
    const m = new Map();
    [...arr(data.picks), ...arr(data.more)].forEach(p => { if (p && p.symbol && !m.has(p.symbol)) m.set(p.symbol, p); });
    return m;
  }
  // numbers only: every row that is already on screen keeps its place and takes the newest values
  function patchValues(data) {
    const m = bySymbolMap(data);
    mainEntries.forEach(e => { if (e.symbol && m.has(e.symbol)) patchRow(e, m.get(e.symbol)); });
    moreEntries.forEach((e, s) => { if (m.has(s)) patchRow(e, m.get(s)); });
  }
  function applyLayout(data, layout) {
    ensureSlots(layout.n);
    const bySlot = new Map();
    arr(data.picks).forEach((p, i) => { const s = num(p.slot) && p.slot >= 1 && p.slot <= layout.n ? p.slot : i + 1; if (s <= layout.n && !bySlot.has(s)) bySlot.set(s, p); });
    mainEntries.forEach((e, i) => patchRow(e, bySlot.get(i + 1) || null));
    // more candidates: keyed by symbol, order = server order
    const more = arr(data.more).filter(p => p && p.symbol);
    const want = new Set(more.map(p => p.symbol));
    for (const [s, e] of moreEntries) if (!want.has(s)) { e.node.remove(); moreEntries.delete(s); }
    more.forEach((p, i) => {
      let e = moreEntries.get(p.symbol);
      if (!e) { e = makeEntry(0, 'more'); moreEntries.set(p.symbol, e); }
      patchRow(e, p);
      if (moreBody.children[i] !== e.node) moreBody.insertBefore(e.node, moreBody.children[i] || null);
    });
    put(moreSum, `More candidates (${more.length})`, true);
    moreEmpty.hidden = more.length > 0;
    moreTable.hidden = more.length === 0;
    // events (newest first, last 10)
    const evs = events(data);
    evList.replaceChildren(...evs.map(ev => {
      const li = el('li', 'pk-ev');
      li.append(span('pk-ev-time', clockHM(ev.time)), span('pk-ev-sym', str(ev.symbol)), span('pk-ev-name', words(ev.event)),
        span('pk-ev-price', num(ev.price) ? price(ev.price) : ''), span('pk-ev-detail', str(ev.detail)));
      return li;
    }));
    put(evSum, `Events (${evs.length})`, true);
    evEmpty.hidden = evs.length > 0;
    evList.hidden = evs.length === 0;
    applied = layout;
    syncSelection(data);
  }

  function render(data) {
    state.data = data;
    state.rules = data.rules && typeof data.rules === 'object' ? data.rules : {};
    const layout = layoutOf(data);
    const diff = applied ? diffCount(applied, layout) : 1;
    if (applied && diff > 0 && hovering()) {
      pending = data;
      patchValues(data);
      pill.hidden = false;
      put(pill, `${diff} update${diff > 1 ? 's' : ''} ▲`, true);
    } else {
      pending = null;
      pill.hidden = true;
      if (diff > 0) applyLayout(data, layout);
      else patchValues(data);
    }
    renderStatus(data);
  }
  function thaw() {
    if (!pending) { pill.hidden = true; return; }
    const data = pending;
    pending = null;
    pill.hidden = true;
    applyNow = true;
    try { applyLayout(data, layoutOf(data)); renderStatus(data); } finally { applyNow = false; }
  }
  pill.addEventListener('click', thaw);
  root.addEventListener('mouseleave', () => { if (pending) thaw(); });

  // ── status line: always says why the board looks the way it does ─────────────────────────────────────────────────
  function nextRerank(rules) {
    const times = arr(rules.rescore_times_ist).filter(t => /^\d{1,2}:\d{2}$/.test(str(t))).map(t => (t.length === 4 ? `0${t}` : t)).sort();
    if (!times.length) return null;
    const now = istNow();
    const later = times.find(t => t > now);
    return later || `${times[0]} (next session)`;
  }
  function setBadge(text, cls, title) {
    put(engineBadge, text, true, title || '');
    setClass(engineBadge, `pk-badge pk-badge-${cls}`);
  }
  function renderStatus(data, error) {
    root.classList.toggle('pk-missing', state.missing);
    if (state.missing) {
      setBadge('NOT AVAILABLE', 'na', 'This build has no /api/orchestrator/picks endpoint.');
      put(countBadge, '', true);
      put(headText, 'Picks not available in this build.', true);
      put(reasonText, ' The board needs the picks endpoint of the Orchestrator; nothing is hidden or empty by mistake.', true);
      setClass(reasonText, 'pk-status-reason');
      simBanner.hidden = true;
      return;
    }
    if (!data) {
      setBadge('UNAVAILABLE', 'bad', error || '');
      put(countBadge, '', true);
      put(headText, 'Picks could not be loaded.', true);
      put(reasonText, ` ${error || 'No answer from the Orchestrator'}. The board will retry every ${POLL_MS / 1000} s while this tab is visible.`, true);
      setClass(reasonText, 'pk-status-reason is-bad');
      return;
    }
    const counts = data.counts || {}, rules = data.rules || {};
    const cap = num(counts.cap) ? counts.cap : (num(rules.max_triggered_per_day) ? rules.max_triggered_per_day : null);
    const engine = str(data.engine).toUpperCase() || 'UNKNOWN';
    const rerank = nextRerank(rules);
    put(headText, `Triggered today ${num(counts.triggered_today) ? counts.triggered_today : '—'} of ${cap === null ? '—' : cap} · engine ${engine} · next re-rank ${rerank || '—'}${rerank ? ' IST' : ''}`, true);
    put(countBadge, `${num(counts.triggered_today) ? counts.triggered_today : '—'} / ${cap === null ? '—' : cap} triggered`, true, 'Triggered picks today against the daily cap');
    setBadge(engine, engine === 'OK' ? 'good' : engine === 'STALE' ? 'warn' : engine === 'UNREACHABLE' ? 'bad' : 'na', 'Signal engine state');
    const reasons = [];
    let bad = false;
    const age = data.as_of && !Number.isNaN(Date.parse(data.as_of)) ? (Date.now() - Date.parse(data.as_of)) / 1000 : null;
    if (engine === 'UNREACHABLE') { reasons.push('The signal engine is not reachable: prices, distances and statuses below are the last known values and are NOT updating.'); bad = true; }
    else if (engine === 'STALE') reasons.push('The engine data is stale: values below may be out of date.');
    if (error) { reasons.push(`Could not refresh just now (${error}); showing the last values from ${clockHMS(data.as_of)} IST.`); bad = true; }
    else if (age !== null && age > STALE_AFTER_S && data.session_open && engine === 'OK') reasons.push(`Data is ${Math.round(age)} s old (as of ${clockHMS(data.as_of)} IST).`);
    if (data.session_open === false) reasons.push(`Market closed: the board shows the last session (as of ${clockHM(data.as_of)} IST); nothing is being ranked or triggered now.`);
    if (num(counts.triggered_today) && cap !== null && counts.triggered_today >= cap) reasons.push('Daily cap reached: no new triggers are taken today.');
    if (!arr(data.picks).length) reasons.push(data.session_open === false ? 'No picks were recorded for this session.' : `No stock qualifies yet; the board fills at the next re-rank${rerank ? ` (${rerank} IST)` : ''}.`);
    arr(data.notes).slice(0, 3).forEach(n => reasons.push(str(n)));
    put(reasonText, reasons.length ? ` ${reasons.join(' · ')}` : '', true);
    setClass(reasonText, `pk-status-reason${bad ? ' is-bad' : reasons.length ? ' is-warn' : ''}`);
    const sim = /demo|mock|simul|replay|test/i.test(str(data.mode));
    simBanner.hidden = !sim;
    root.classList.toggle('pk-sim-on', sim);
    root.classList.toggle('pk-stale-data', engine !== 'OK' || Boolean(error) || data.session_open === false);
  }

  // ── selection: chart dock with ENTRY / SL / T1-T3 lines ──────────────────────────────────────────────────────────
  function entryFor(symbol) {
    return mainEntries.find(e => e.symbol === symbol) || moreEntries.get(symbol) || null;
  }
  function dockSpec(p) {
    const L = p.levels || {}, tg = arr(L.targets);
    return {symbol: p.symbol, instrument_token: p.instrument_token, label: `${p.symbol} · pick`,
      sub: `Today's pick · ${str(p.side)} · ${(STATUS[str(p.status).toUpperCase()] || [words(p.status)])[0]} · decision support, not an order`,
      headline: 'Trade plan from the picks board: levels for your own decision, nothing is placed or approved here.',
      levels: {entry: L.entry, stop: L.stop, targets: tg.slice(0, 3)},
      figures: [['R:R (T1)', num(L.rr_t1) ? L.rr_t1.toFixed(2) : '—'], ['Trigger', p.trigger ? `${KIND_HELP[p.trigger.kind] || 'level'} ${price(p.trigger.level)}` : '—']],
      lines: arr(p.why).slice(0, 3)};
  }
  function select(e) {
    const p = e.data;
    if (!p) return;
    selected = p.symbol;
    selSig = JSON.stringify(dockSpec(p));
    mainEntries.forEach(restyle); moreEntries.forEach(restyle);
    if (window.MIA_DESK?.selectSymbol) window.MIA_DESK.selectSymbol(dockSpec(p));
  }
  // the dock's lines follow the pick's levels / status when the server changes them (never on every price tick)
  function syncSelection(data) {
    if (!selected) return;
    const p = bySymbolMap(data).get(selected);
    if (!p) return;
    const sig = JSON.stringify(dockSpec(p));
    if (sig !== selSig) { selSig = sig; if (window.MIA_DESK?.selectSymbol) window.MIA_DESK.selectSymbol(dockSpec(p)); }
  }
  window.addEventListener('desk-select', event => {
    // another desk row (or the scanner) took the dock: drop our highlight
    if (selected && event.detail?.key !== `ext:${selected}`) { selected = null; mainEntries.forEach(restyle); moreEntries.forEach(restyle); }
  });

  // ── polling: every 10 s, only while the tab is visible ───────────────────────────────────────────────────────────
  async function poll() {
    if (busy || state.missing) return;
    busy = true;
    const ctl = typeof AbortController === 'function' ? new AbortController() : null;
    const timer = ctl ? setTimeout(() => ctl.abort(), 8000) : null;
    try {
      const response = await fetch(API, {headers: {Accept: 'application/json'}, signal: ctl ? ctl.signal : undefined});
      if (response.status === 404) {
        let missingEndpoint = true;
        try { const j = await response.json(); if (j && j.detail && j.detail !== 'Not Found' && !/not found/i.test(String(j.detail))) missingEndpoint = false; } catch { /* no body: missing */ }
        if (missingEndpoint) { state.missing = true; renderStatus(null); return; }
        throw new Error('HTTP 404');
      }
      if (!(response.headers.get('content-type') || '').includes('application/json')) throw new Error(`HTTP ${response.status}, not JSON`);
      const data = await response.json();
      if (!response.ok) throw new Error(typeof data?.detail === 'string' ? data.detail : `HTTP ${response.status}`);
      if (!data || typeof data !== 'object' || !Array.isArray(data.picks)) throw new Error('unexpected payload');
      state.failure = null;
      render(data);
    } catch (error) {
      state.failure = error?.name === 'AbortError' ? 'timed out' : (error?.message || 'network error');
      renderStatus(state.data, state.failure);
    } finally { if (timer) clearTimeout(timer); busy = false; }
  }
  const visible = () => !document.hidden && root.getClientRects().length > 0;
  setInterval(() => { if (visible()) poll(); }, POLL_MS);
  document.addEventListener('visibilitychange', () => { if (!document.hidden) poll(); });
  window.MIA_PICKS = {poll, thaw};
  put(headText, 'Loading picks…', true);
  setBadge('LOADING', 'na');
  moreTable.hidden = true;
  evList.hidden = true;
  poll();
})();
