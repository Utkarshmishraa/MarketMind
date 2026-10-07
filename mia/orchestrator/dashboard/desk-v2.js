"use strict";
// T-389 desk v2 (docs/designs/T-389-orchestrator-desk-redesign.md; trader review docs/reviews/2026-10/ux-T-389-trader-review.md):
// one row per subject in five lanes, one seven-step case file, one status strip and one banner slot. Behind a switch:
// ?desk=v2 (or the remembered "New desk layout" choice, localStorage mia.desk); ?desk=v1 returns to the current layout,
// which stays the default and keeps working unchanged. Rows come from desk-model.js (pure); data from the EXISTING
// same-origin endpoints through the shared poller (desk-poll.js: one poll per source, paused in hidden tabs).
// Decision support only: no order is placed, modified or cancelled; Approve / Reject record a decision and are click-only;
// "Open Kite" only opens Kite, where YOU place the order. Charts are reference only: an overlay opened on demand (F).
(() => {
  const SWITCH_KEY = 'mia.desk';
  const wanted = typeof window.MIA_DESK_V2_ON === 'boolean' ? window.MIA_DESK_V2_ON : (() => {   // index.html decides first
    try {
      const q = new URLSearchParams(location.search).get('desk');
      if (q === 'v2' || q === 'v1') { try { localStorage.setItem(SWITCH_KEY, q); } catch { /* preference only */ } return q === 'v2'; }
      return localStorage.getItem(SWITCH_KEY) === 'v2';
    } catch { return false; }
  })();
  const setSwitch = v => {
    try { localStorage.setItem(SWITCH_KEY, v); } catch { /* preference only */ }
    const u = new URL(location.href); u.searchParams.set('desk', v);
    // 8 Oct: inside the Athena page (framed) desk v2 opens full-page in a new tab; the frame keeps the current layout.
    if (window.self !== window.top && v === 'v2') { window.open(u.toString(), '_blank', 'noopener'); return; }
    location.href = u.toString();
  };
  if (!wanted) {
    // the current layout stays the default; offer the new one as a small, explicit choice
    const offer = () => {
      const host = document.querySelector('.topbar-tools');
      if (!host || document.getElementById('dv-try')) return;
      const b = document.createElement('button');
      b.id = 'dv-try'; b.type = 'button'; b.className = 'btn btn-small'; b.textContent = 'New desk layout';
      b.title = 'Try the new desk (one row per trade or idea, one case file). The current layout stays the default; switch back from the ? menu.';
      b.addEventListener('click', () => setSwitch('v2'));
      host.appendChild(b);
    };
    offer(); setTimeout(offer, 1500);
    return;
  }
  const M = window.MIA_DESK_MODEL, F = window.MIA_FMT;
  if (!M || !F) return;
  const {SETTINGS} = M;
  const {num, money, price, signedMoney, hhmm, stamp, words, tsOf} = F;
  const API = '/api/orchestrator';
  const URLS = {
    monitor: `${API}/monitor?mode=live`, picks: `${API}/picks`, observed: `${API}/observed-signals`, plan: `${API}/premarket-plan`,
    session: `${API}/session/mode`, budget: `${API}/risk-budget`, ideas: `${API}/ideas?mode=live&limit=400&notified_only=true`,
    config: `${API}/ideas/config`, history: `${API}/inbox?mode=live&limit=200`, testMode: `${API}/test-mode`,
    testQueue: `${API}/inbox?mode=replay&view=queue&limit=500`, forwarding: `${API}/inbox?mode=live&view=queue&limit=1`, outcomes: `${API}/session-outcomes`,
  };
  const CADENCE = {monitor: 15000, picks: 10000, observed: 10000, plan: 60000, session: 30000, budget: 60000, ideas: 60000, config: 300000,
    history: 60000, testMode: 60000, testQueue: 15000, forwarding: 60000, outcomes: 60000};

  // ── poller: the shared desk-poll.js when present, else a small adapter with the same subscribe() shape ─────────────
  const POLL = window.MIA_DESK_POLL || (() => {
    const subs = new Map();
    const tick = async (url) => {
      const s = subs.get(url); if (!s || s.busy || document.hidden) return;
      s.busy = true;
      try { const r = await fetch(url, {cache: 'no-store', headers: {Accept: 'application/json'}}); if (!r.ok) throw new Error(`HTTP ${r.status}`); const d = await r.json(); s.fns.forEach(f => f.onData(d)); }
      catch (e) { s.fns.forEach(f => f.onError && f.onError(e)); } finally { s.busy = false; }
    };
    return {
      subscribe(url, ms, onData, onError) {
        let s = subs.get(url);
        if (!s) { s = {fns: new Set(), busy: false, timer: setInterval(() => tick(url), Math.max(1000, ms))}; subs.set(url, s); }
        const f = {onData, onError}; s.fns.add(f); tick(url);
        return () => { s.fns.delete(f); if (!s.fns.size) { clearInterval(s.timer); subs.delete(url); } };
      },
      refreshNow: url => tick(url), stats: () => ({}),
    };
  })();

  // ── state ────────────────────────────────────────────────────────────────────────────────────────────────────────
  const data = {monitor: null, monitorError: null, picks: null, observed: null, plan: null, session: null, budget: null, ideas: null,
    limits: null, history: null, testMode: null, testQueue: null, forwarding: null, outcomes: null};
  const ui = {selected: null, filter: 'all', segment: 'ALL', test: false, hover: false, phoneTab: 'mine', doneOpen: false, showAll: false,
    keysOn: false, gPending: false, caseSig: null, chart: null, lastMonitorVersion: null, firstRender: true};
  const stats = {renders: 0, lastRenderMs: 0, maxRenderMs: 0, writes: 0, chartInstances: 0, candleRequests: 0, deferred: 0};
  const LOOPBACK = /^(localhost|127\.0\.0\.1|\[::1\]|::1)$/;
  const isPhone = () => window.matchMedia ? window.matchMedia(`(max-width: ${SETTINGS.PHONE_MAX_WIDTH}px)`).matches : false;
  const readOnly = () => isPhone() || !LOOPBACK.test(location.hostname);
  const isAcked = g => Boolean(window.MIA_ALERT_ACKS?.isAckedGroup?.(g)) || localAcks.has(g.id);
  const isSnoozed = id => Boolean(window.MIA_ALERT_ACKS?.isSnoozed?.(id));
  const localAcks = new Set();
  const learnOn = () => { try { return Boolean(window.MIA_COACH?.learn?.()); } catch { return false; } };

  // ── DOM helpers (textContent only; server text is never parsed as HTML) ───────────────────────────────────────────
  const el = (tag, cls, text) => { const n = document.createElement(tag); if (cls) n.className = cls; if (text !== undefined) n.textContent = text; return n; };
  const setText = (n, t) => { t = t == null ? '' : String(t); if (n.textContent !== t) { n.textContent = t; stats.writes += 1; } };
  const cls = (n, c, on) => { if (n.classList.contains(c) !== Boolean(on)) n.classList.toggle(c, Boolean(on)); };
  const hide = (n, h) => { if (n.hidden !== Boolean(h)) n.hidden = Boolean(h); };
  const setAttr = (n, k, v) => { v = v == null ? '' : String(v); if (n.getAttribute(k) !== v) { n.setAttribute(k, v); stats.writes += 1; } };
  const btn = (text, cls, onClick, title) => { const b = el('button', `dv-btn ${cls || ''}`.trim(), text); b.type = 'button'; if (title) b.title = title; if (onClick) b.addEventListener('click', onClick); return b; };
  const tag = (text, tone) => el('span', `dv-tag t-${tone || 'mute'}`, text);
  const istTime = iso => (iso && !Number.isNaN(Date.parse(iso))) ? new Date(iso).toLocaleTimeString('en-IN', {timeZone: 'Asia/Kolkata', hour12: false}) : '—';
  // T-386: navigator.clipboard exists only on secure pages; the plain-HTTP LAN page (and the phone) use a hidden textarea.
  function copyText(text, done) {
    const legacy = () => {
      const area = document.createElement('textarea');
      area.value = text; area.setAttribute('readonly', ''); area.style.cssText = 'position:fixed;top:0;left:0;width:1px;height:1px;opacity:0;';
      document.body.appendChild(area); area.select();
      let ok = false; try { ok = document.execCommand('copy'); } catch { ok = false; }
      area.remove(); done(ok ? 'Copied' : 'Select + Ctrl+C');
    };
    try { if (navigator.clipboard?.writeText && window.isSecureContext) navigator.clipboard.writeText(text).then(() => done('Copied'), legacy); else legacy(); } catch { legacy(); }
  }
  function symbolBits(symbol, exchange) {
    if (!symbol) return [];
    const code = el('code', null, symbol);
    code.className = 'dv-sym';
    code.title = `Kite tradingsymbol · exchange ${exchange || 'NFO'}`;
    const b = btn('Copy', 'dv-btn-small', null, 'Copy the Kite symbol, then paste it into Kite search');
    b.setAttribute('aria-label', `Copy Kite symbol ${symbol}`);
    b.addEventListener('click', ev => { ev.stopPropagation(); copyText(symbol, t => { b.textContent = t; setTimeout(() => { b.textContent = 'Copy'; }, 1500); }); });
    return [code, b];
  }

  // ── page skeleton ────────────────────────────────────────────────────────────────────────────────────────────────
  document.body.classList.add('desk-v2-on');
  const css = document.createElement('link'); css.rel = 'stylesheet'; css.href = '/desk-v2.css'; document.head.appendChild(css);
  const oldHost = document.getElementById('triggered-ideas');
  if (oldHost) oldHost.hidden = true;   // the old desk skips its polls while its host is hidden
  const root = el('div'); root.id = 'desk-v2'; root.setAttribute('role', 'application'); root.setAttribute('aria-label', 'Orchestrator desk');
  // A strip
  const strip = el('header', 'dv-strip'); strip.setAttribute('aria-label', 'Session status');
  const phaseEl = el('span', 'dv-phase'), clockEl = el('small', 'num');
  phaseEl.append(el('span'), clockEl);
  const quote = (label, priceId, chgId) => { const q = el('span', 'dv-q'); q.append(el('b', null, label), el('span', 'num'), el('span', 'num')); q.dataset.src = `${priceId}|${chgId}`; return q; };
  const qNifty = quote('NIFTY', 'nifty-price', 'nifty-change'), qBank = quote('BANKNIFTY', 'bn-price', 'bn-change');
  const qVix = el('span', 'dv-q dv-wide'); qVix.append(el('b', null, 'VIX'), el('span', 'num', '—'));
  const pill = (cls) => { const p = el('span', `dv-pill ${cls || ''}`.trim()); p.append(el('span', 'dv-dot'), el('span')); return p; };
  const pRO = el('span', 'dv-pill', 'Read-only here · act on the desk PC'), pKite = pill(), pInsight = pill('dv-wide'), pMode = el('span', 'dv-pill'), pDay = el('span', 'dv-pill'), pRisk = el('span', 'dv-pill'), pLoad = pill('dv-wide');
  pMode.title = 'Trading mode (status, not a button). Nothing is ordered.';
  const liveSeg = el('span', 'dv-seg'); liveSeg.setAttribute('role', 'group'); liveSeg.setAttribute('aria-label', 'Live or TEST data');
  const bLive = el('button', null, 'Live'), bTest = el('button', null, 'TEST data');
  bLive.type = bTest.type = 'button';
  bTest.title = 'REPLAY / TEST DATA: recorded sessions only, never forwarded, never approvable. Not remembered across reloads.';
  bLive.addEventListener('click', () => setTest(false)); bTest.addEventListener('click', () => setTest(true));
  liveSeg.append(bLive, bTest);
  const refreshBtn = btn('↻', 'dv-btn-small', () => { POLL.refreshNow(URLS.monitor); }, 'Refresh now');
  refreshBtn.setAttribute('aria-label', 'Refresh now');
  const refreshed = el('span', 'dv-pill num', 'not refreshed yet');
  const helpBtn = btn('?', 'dv-btn-small', () => togglePop(), 'Help, shortcuts, display and alert settings');
  helpBtn.setAttribute('aria-haspopup', 'dialog');
  strip.append(phaseEl, qNifty, qBank, qVix, pRO, pKite, pInsight, pMode, pDay, pRisk, pLoad, el('span', 'dv-grow'), liveSeg, refreshBtn, refreshed, helpBtn);
  // B banners
  const banners = el('div', 'dv-banners'); banners.setAttribute('role', 'status');
  // C list
  const desk = el('main', 'dv-desk');
  const listCol = el('section', 'dv-listcol'); listCol.setAttribute('aria-label', 'Desk list');
  const listHead = el('div', 'dv-listhead');
  const filterChips = {};
  for (const [id, label] of [['all', 'All'], ['critical', 'Critical'], ['action', 'Action'], ['decide', 'Decide'], ['info', 'Info']]) {
    const c = el('button', 'dv-chip'); c.type = 'button'; c.dataset.filter = id;
    c.append(id === 'all' ? el('span', null, '') : el('span', `dv-g g-${id}`), el('span', null, label), el('span', 'num', '0'));
    c.addEventListener('click', () => { ui.filter = id; render(true); });
    filterChips[id] = c; listHead.appendChild(c);
  }
  const segSel = el('span', 'dv-seg'); segSel.setAttribute('role', 'group'); segSel.setAttribute('aria-label', 'Segment');
  const segBtns = {};
  for (const [id, label] of [['FNO', 'F&O'], ['STOCK', 'Stocks'], ['ALL', 'All']]) {
    const b = el('button', null, label); b.type = 'button'; b.addEventListener('click', () => { ui.segment = id; render(true); }); segBtns[id] = b; segSel.appendChild(b);
  }
  listHead.appendChild(segSel);
  const tabs = el('div', 'dv-tabs'); tabs.setAttribute('role', 'tablist');
  const phoneTabs = {};
  for (const [id, label] of [['mine', 'My trades'], ['ideas', 'Ideas'], ['watch', 'Watch']]) {
    const b = el('button', null, label); b.type = 'button'; b.addEventListener('click', () => { ui.phoneTab = id; render(true); }); phoneTabs[id] = b; tabs.appendChild(b);
  }
  const newPill = el('button', 'dv-newpill'); newPill.type = 'button'; newPill.hidden = true;
  newPill.addEventListener('click', () => { ui.hover = false; render(true); });
  const list = el('div', 'dv-list'); list.tabIndex = 0; list.setAttribute('role', 'listbox'); list.setAttribute('aria-label', 'Trades and ideas');
  const laneEls = new Map();
  for (const def of M.LANES) {
    const lane = el('section', 'dv-lane'); lane.dataset.lane = def.id;
    const head = el('div', 'dv-lanehead'); const ht = el('span', null, def.title), hn = el('span', 'num', '0'); head.append(ht, hn);
    const rows = el('div', 'dv-lanerows'); const empty = el('p', 'dv-lane-empty', def.empty); const more = el('button', 'dv-more'); more.type = 'button'; more.hidden = true;
    more.addEventListener('click', () => { if (def.id === 'done') ui.doneOpen = !ui.doneOpen; else ui.showAll = !ui.showAll; render(true); });
    lane.append(head, empty, rows, more); list.appendChild(lane);
    laneEls.set(def.id, {lane, head, hn, rows, empty, more, nodes: new Map(), virtual: false, data: []});
  }
  const listFoot = el('div', 'dv-listfoot');
  listFoot.append(...['j', 'k'].map(k => el('kbd', null, k)), document.createTextNode(' move · '), el('kbd', null, 'Enter'), document.createTextNode(' open · '),
    el('kbd', null, 'a'), document.createTextNode(' ack · '), el('kbd', null, 's'), document.createTextNode(' snooze · '), el('kbd', null, 'c'), document.createTextNode(' copy · '),
    el('kbd', null, 'f'), document.createTextNode(' chart · '), el('kbd', null, 't'), document.createTextNode(' filter · '), el('kbd', null, '?'), document.createTextNode(' keys · Approve is click-only'));
  listCol.append(listHead, tabs, newPill, list, listFoot);
  // D case file
  const caseCol = el('section', 'dv-case'); caseCol.setAttribute('aria-label', 'Case file'); caseCol.tabIndex = -1;
  desk.append(listCol, caseCol);
  // chart overlay (created on first open only)
  const overlay = el('div', 'dv-overlay'); overlay.hidden = true; overlay.setAttribute('role', 'dialog'); overlay.setAttribute('aria-label', 'Chart (reference only)');
  overlay.addEventListener('mousedown', ev => { if (ev.target === overlay) closeChart(); });
  // ? popover
  const pop = el('div', 'dv-pop'); pop.hidden = true; pop.setAttribute('role', 'dialog'); pop.setAttribute('aria-label', 'Help and settings');
  root.append(strip, banners, desk);
  document.body.append(root, overlay, pop);
  function glossary() {   // Teaching pattern 2: the full list lives here; each entry names its source
    const dl = el('dl', 'dv-gloss');
    M.GLOSSARY.forEach(([term, plain, product, source]) => { dl.append(el('dt', null, term), el('dd', null, `${plain} In MarketMind: ${product}`), el('dd', 'dv-src', `Source: ${source}`)); });
    return dl;
  }
  function buildPop() {
    const keys = el('div', 'dv-keys');
    [['j / ↓, k / ↑', 'next / previous row'], ['Enter', 'into the case file'], ['Esc', 'back to the list · clear the filter · close the chart'],
      ['a', 'acknowledge the selected row\'s alert'], ['Shift+A', 'acknowledge all ACTION alerts (never CRITICAL)'], ['s', 'snooze the selected ACTION alert 15 min (never CRITICAL)'],
      ['c', 'copy the Kite symbol'], ['f', 'open the chart (reference only)'], ['t', 'cycle the tier filter'], ['g then 1-5', 'jump to a lane'], ['?', 'this sheet']]
      .forEach(([k, v]) => keys.append(el('kbd', null, k), el('span', null, v)));
    const settings = el('div');
    const tools = document.querySelector('.topbar-tools'), fx = document.getElementById('fx-ctl');
    if (fx) settings.appendChild(fx);
    if (tools) settings.appendChild(tools);
    pop.replaceChildren(el('h3', null, 'Keys (no key approves or rejects)'), keys, el('h3', null, 'Sound, alerts/day, density, Learn'), settings,
      el('h3', null, 'Learn mode'), btn(learnOn() ? 'Learn mode: ON (switch off)' : 'Learn mode: OFF (switch on)', 'dv-btn-small', () => { window.MIA_COACH?.setLearn?.(!learnOn()); ui.caseSig = null; render(true); buildPop(); }, 'Adds one explanation line per case-file step; never opens anything by itself'),
      el('h3', null, 'Glossary'), glossary(),
      el('h3', null, 'Layout'), btn('Old layout', '', () => setSwitch('v1'), 'Back to the current desk layout (remembered)'),
      el('p', 'dv-note', 'Review (session outcomes, alert history, replay, diagnostics, operations) is in the old layout until T-389.12.'),
      btn('Close', 'dv-btn-small', () => togglePop(false)));
  }
  function togglePop(force, term) {
    const open = force === undefined ? pop.hidden : force; if (open) buildPop(); pop.hidden = !open;
    if (open && term) { const t = [...pop.querySelectorAll('dt')].find(d => d.textContent === term); if (t) { t.scrollIntoView({block: 'nearest'}); t.classList.add('is-hit'); } }
  }

  // ── data subscriptions ───────────────────────────────────────────────────────────────────────────────────────────
  const unsub = {};
  function sub(name, onData) {
    if (unsub[name]) return;
    unsub[name] = POLL.subscribe(URLS[name], CADENCE[name], d => { onData(d); schedule(); }, err => { if (name === 'monitor') { data.monitorError = err?.message || 'unavailable'; schedule(); } });
  }
  const drop = name => { if (unsub[name]) { unsub[name](); delete unsub[name]; } };
  sub('monitor', d => { data.monitor = d; data.monitorError = null; refreshedAt = Date.now(); });
  sub('picks', d => { data.picks = d; });
  sub('observed', d => { data.observed = d; });
  sub('plan', d => { data.plan = d; });
  sub('session', d => { data.session = d; });
  sub('budget', d => { data.budget = d; });
  sub('ideas', d => { data.ideas = d?.items || []; });
  sub('config', d => { data.limits = d?.risk_limits || {}; });
  sub('history', d => { const today = F.todayIst(); data.history = (d?.items || []).filter(i => i.status !== 'PENDING_APPROVAL' && !['PERSONAL_TRADE', 'TRADE'].includes(i.category) && F.istDay(i.decided_at || F.itemTimeIso(i)) === today && F.queueKind(i) === 'entry'); });
  sub('testMode', d => { data.testMode = d; if (!d?.enabled && ui.test) setTest(false); });
  sub('forwarding', d => { data.forwarding = typeof d?.forwarding_enabled === 'boolean' ? d.forwarding_enabled : null; });
  let refreshedAt = null;
  window.addEventListener('mia-alert-acks', () => schedule());
  function setTest(on) {
    ui.test = Boolean(on && data.testMode?.enabled);
    if (ui.test) sub('testQueue', d => { data.testQueue = filterTestQueue(d); }); else { drop('testQueue'); data.testQueue = null; }
    if (ui.selected && /^q:/.test(ui.selected)) ui.selected = null;
    schedule();
  }
  function filterTestQueue(d) {   // FT-07: replay rows of today only; earlier days are history, never approvable rows
    const today = F.todayIst(), items = [], watch = [];
    for (const i of d?.items || []) { const k = F.queueKind(i); if (k === 'lifecycle') continue; if (F.istDay(i.received_at || i.event_at) !== today) continue; (k === 'watch' ? watch : items).push({...i, test: true}); }
    return {items, watch, blocked: [], held: []};
  }

  // ── render ───────────────────────────────────────────────────────────────────────────────────────────────────────
  let raf = 0;
  function schedule() { if (!raf) raf = requestAnimationFrame(() => { raf = 0; render(false); }); }
  let deskModel = null;
  function srcBundle() {
    return {monitor: data.monitor, testQueue: data.testQueue, picks: data.picks, observed: data.observed, plan: data.plan, ideas: data.ideas,
      history: data.history, budget: data.budget, session: data.session, limits: data.limits || {}, outcomes: data.outcomes};
  }
  function render(force) {
    const t0 = performance.now();
    const now = Date.now();
    const phone = isPhone();
    cls(document.body, 'desk-v2-phone', phone);
    deskModel = M.buildDesk(srcBundle(), {now, filter: ui.filter, segment: ui.segment, test: ui.test, isAcked, isSnoozed, showAll: ui.showAll});
    if (!ui.selected || (!deskModel.byKey.has(ui.selected) && !lastRows.has(ui.selected))) {
      // the load-time choice waits for /monitor (or its failure), so a faster source never pre-empts the CRITICAL row
      if (!phone && (data.monitor || data.monitorError)) ui.selected = M.defaultSelection(deskModel);
    }
    const t1 = performance.now();
    renderStrip(now);
    renderBanners(now);
    const t2 = performance.now();
    renderList(phone, force);
    const t3 = performance.now();
    renderCase(now, force);
    stats.parts = {model: t1 - t0, strip: t2 - t1, list: t3 - t2, case: performance.now() - t3};
    if (deskModel.phase.id === 'closed') sub('outcomes', d => { data.outcomes = d; }); else drop('outcomes');
    const ms = performance.now() - t0;
    stats.renders += 1; stats.lastRenderMs = ms; stats.maxRenderMs = Math.max(stats.maxRenderMs, ms);
    ui.firstRender = false;
  }
  const lastRows = new Map();   // key -> last row model (a selected row that left keeps its case file, greyed)

  function mirror(q) {   // NIFTY / BANKNIFTY from the existing header (dashboard.js keeps polling it; no second poll)
    const [pid, cid] = q.dataset.src.split('|');
    const p = document.getElementById(pid), c = document.getElementById(cid);
    setText(q.children[1], p ? p.textContent : '—');
    setText(q.children[2], c ? c.textContent : '');
    const frozen = deskModel.phase.indexFrozen;
    setAttr(q, 'data-frozen', frozen ? '1' : '0');
    q.title = frozen ? `Index value frozen: closing auction from ${deskModel.phase.indexClose} (session schedule); F&O trades to ${deskModel.phase.foClose}.` : (p?.title || '');
  }
  function renderStrip(now) {
    const ph = deskModel.phase;
    if (pRO.hidden !== !readOnly()) pRO.hidden = !readOnly();
    pRO.title = 'This screen is read-only (phone or LAN): no acknowledge, snooze, approve or reject here; the server also refuses remote writes. It does not sound.';
    setText(phaseEl.firstChild, ph.label + (ph.verified ? '' : ' · calendar NOT verified'));
    setText(clockEl, `${new Date(now).toLocaleTimeString('en-IN', {timeZone: 'Asia/Kolkata', hour12: false})} IST`);
    mirror(qNifty); mirror(qBank);
    if (ph.indexFrozen) { setText(qNifty.children[2], 'frozen: closing auction'); setText(qBank.children[2], 'frozen'); }
    const vix = data.plan?.backdrop?.india_vix?.value;
    setText(qVix.children[1], num(vix) ? price(vix) : '—');
    const sf = M.stripFacts(srcBundle(), now);
    // Kite (position quotes via the Tracker) and Insight ages are shown separately (trader review 7)
    const staleLimit = sf.staleLimit;
    const kiteTone = data.monitorError ? 'bad' : sf.anyStale ? 'warn' : sf.openCount ? 'ok' : '';
    pKite.dataset.tone = kiteTone;
    setText(pKite.lastChild, data.monitorError ? 'Orchestrator not answering' : sf.openCount ? `Kite ${num(sf.kiteAge) ? `${Math.round(sf.kiteAge)} s` : 'age ?'}${sf.anyStale ? ' STALE' : ''}` : 'Kite: no open position');
    pKite.title = `Oldest position quote age (Tracker sync of Kite LTP). Stale above ${staleLimit ?? '?'} s (monitoring.quote_stale_seconds): stop/target alerts pause.`;
    const insDot = document.getElementById('dot-fyers'), insSt = document.getElementById('pstatus-fyers');
    const insTone = insDot ? (/dot-green/.test(insDot.className) ? 'ok' : /dot-red/.test(insDot.className) ? 'bad' : 'warn') : '';
    pInsight.dataset.tone = insTone;
    setText(pInsight.lastChild, `Insight ${insSt && insSt.textContent ? insSt.textContent : insTone === 'ok' ? 'OK' : 'unknown'}`);
    pInsight.title = document.getElementById('provider-fyers')?.title || 'Insight market-data status from the last decision cycle';
    const mode = (document.getElementById('mode-badge')?.textContent || 'SHADOW').trim();
    setText(pMode, `${mode} · forwarding ${data.forwarding === true ? 'ON' : data.forwarding === false ? 'OFF' : 'unknown'} · no orders`);
    pMode.dataset.tone = /DEMO|SIMULATED/.test(mode) ? 'warn' : '';
    setText(pDay, `Day P&L realised ${num(sf.realised) ? signedMoney(sf.realised) : '—'} · open ${num(sf.unrealised) ? signedMoney(sf.unrealised) : '—'} (${sf.basis === 'FILLS_FIFO_V1' ? 'fills, gross' : sf.basis ? 'gross' : 'basis unknown'})${num(sf.entriesToday) ? ` · ${sf.entriesToday} trades` : ''}`);
    pDay.title = data.monitor?.closed_today?.basis || 'Day P&L from your Kite fills (gross; charges not included)';
    // unknown is never shown as zero: all stops missing = UNKNOWN; some missing = "at least"
    setText(pRisk, sf.openRiskUnknown && sf.openRiskUnknown === sf.openCount ? `Open risk to stops UNKNOWN (no stop on ${sf.openCount})`
      : `Open risk to stops ${sf.openRiskUnknown ? 'at least ' : ''}${money(sf.openRisk)}${num(sf.openRiskR) ? ` = ${sf.openRiskR.toFixed(2)} R` : ''}${sf.openRiskUnknown ? ` · ${sf.openRiskUnknown} without stop: UNKNOWN` : ''}`);
    pRisk.title = `From each open trade's LTP to its current stop × quantity${sf.oneR ? `; R = ${money(sf.oneR)} (risk budget, advisory)` : '; 1R unknown'}. Information only (D-006).`;
    pRisk.dataset.tone = sf.openRiskUnknown ? 'warn' : '';
    const s = data.monitor?.alert_stats;
    pLoad.dataset.tone = s ? (s.level === 'green' ? 'ok' : s.level === 'amber' ? 'warn' : 'bad') : '';
    setText(pLoad.lastChild, s ? `Load ${String(s.level).toUpperCase()} ${s.current_window}/${s.window_minutes} min` : 'Load —');
    bTest.hidden = !data.testMode?.enabled;
    setAttr(bLive, 'aria-pressed', String(!ui.test)); setAttr(bTest, 'aria-pressed', String(ui.test));
    setText(refreshed, refreshedAt ? `↻ ${new Date(refreshedAt).toLocaleTimeString('en-IN', {timeZone: 'Asia/Kolkata', hour12: false})}` : 'not refreshed yet');
    const crit = deskModel.criticalRows.length;
    document.title = crit ? `(${crit}) Orchestrator desk` : 'Orchestrator desk';
  }

  // B banner slot: CRITICAL on a held trade (max 3, then "+N"), TEST data, data health. Show needs a click.
  const bannerNodes = new Map();
  function bannerLine(key, cls, build) {
    let n = bannerNodes.get(key);
    if (!n) { n = el('div', `dv-banner ${cls}`); bannerNodes.set(key, n); n.dataset.key = key; }
    n.className = `dv-banner ${cls}`;
    build(n);
    return n;
  }
  function renderBanners(now) {
    const want = [];
    const crit = deskModel.criticalRows;
    crit.slice(0, 3).forEach(row => {
      const g = row.alerts.find(x => x.tier === 'critical' && !isAcked(x));
      want.push(bannerLine(`crit:${g.id}`, 'is-crit', n => {
        if (n.dataset.sig === g.id) return;
        n.dataset.sig = g.id;
        const show = btn('Show', 'dv-btn-small', () => select(row.key, {focus: false, scroll: true}), 'Select this trade (the only way an alert changes the selection)');
        const parts = [el('strong', null, 'CRITICAL'), el('span', 'dv-grow', `${row.name} · ${words(g.latest.event_type).toLowerCase()} at ${stamp(g.latest.event_at)}${num(g.latest.price) ? ` · ${price(g.latest.price)}` : ''} · your decision; MarketMind places no orders`), show];
        if (!readOnly()) parts.push(btn('Acknowledge', 'dv-btn-small dv-btn-crit', () => doAck(g, row)));
        n.replaceChildren(...parts);
      }));
    });
    if (crit.length > 3) want.push(bannerLine('crit:more', 'is-crit', n => setText(n, `+${crit.length - 3} more CRITICAL: see My trades`)));
    if (ui.test) want.push(bannerLine('test', 'is-test', n => setText(n, `TEST DATA · ${data.testMode?.label || 'replay'} (${(data.testMode?.replay?.default_sessions || []).join(', ')}) · never forwarded, never approvable · your live trades stay on top · press Live to return`)));
    if (document.getElementById('demo-banner')?.classList.contains('visible')) want.push(bannerLine('demo', 'is-test', n => setText(n, 'SIMULATED DATA: demo snapshots, not live recommendations.')));
    if (data.monitorError) want.push(bannerLine('mon', 'is-bad', n => setText(n, `Orchestrator not answering (${data.monitorError}); retrying. Rows are the last known${data.monitor?.as_of ? ` (${hhmm(data.monitor.as_of)})` : ''}; nothing is inferred.`)));
    else if (deskModel.trackerDown) want.push(bannerLine('tracker', 'is-warn', n => setText(n, `Positions UNKNOWN since ${hhmm(data.monitor?.as_of)}: Trade Tracker unavailable (${data.monitor?.active_reason || 'no reason given'}).`)));
    const sf = M.stripFacts(srcBundle(), now);
    if (sf.anyStale && ['live', 'last', 'opening'].includes(deskModel.phase.id)) want.push(bannerLine('stale', 'is-warn', n => setText(n, `Prices ${Math.round(sf.kiteAge)} s old (limit ${sf.staleLimit ?? '?'} s): stops and targets are not watched; stop/target alerts are paused until quotes are fresh.`)));
    if (deskModel.phase.id === 'opening') want.push(bannerLine('quiet', 'is-info', n => setText(n, `${deskModel.phase.label}: new ideas are collected silently; CRITICAL on your trades still interrupts.`)));
    const keep = new Set(want);
    bannerNodes.forEach((n, k) => { if (!keep.has(n)) { n.remove(); bannerNodes.delete(k); } });
    want.forEach((n, i) => { if (banners.children[i] !== n) banners.insertBefore(n, banners.children[i] || null); });
  }

  // C list: lanes, fixed 52 px rows patched in place, hover freeze with an "N new" pill, virtualisation above 60 rows
  list.addEventListener('mouseenter', () => { ui.hover = true; });
  list.addEventListener('mouseleave', () => { ui.hover = false; schedule(); });
  list.addEventListener('scroll', () => { if ([...laneEls.values()].some(l => l.virtual)) schedule(); }, {passive: true});
  function rowNode(row) {
    const n = el('button', 'dv-row'); n.type = 'button'; n.setAttribute('role', 'option'); n.dataset.key = row.key; n.tabIndex = -1;
    const g = el('span', 'dv-g'), main = el('span', 'dv-rmain'), name = el('span', 'dv-rname'), subl = el('span', 'dv-rsub');
    const side = el('span', 'dv-rside'), metric = el('span', 'dv-rmetric'), chips = el('span', 'dv-tags');
    main.append(name, subl); side.append(metric, chips); n.append(g, main, side);
    n.addEventListener('click', () => select(row.key, {focus: false}));
    n.addEventListener('dblclick', () => select(row.key, {focus: true}));
    return {n, g, name, subl, metric, chips, sig: null};
  }
  function paintRow(entry, row) {
    const sig = JSON.stringify([row.name, row.sub, row.metric, row.metricTone, row.chip, row.tier, row.flags, row.dim, row.test, row.snoozed, ui.selected === row.key]);
    if (entry.sig === sig) return;
    entry.sig = sig;
    const glyph = row.tier === 'acked' ? 'acked' : row.tier || 'none';
    // every write is guarded: a changed age label rewrites that text only, nothing else in the row
    setAttr(entry.g, 'class', `dv-g g-${glyph}`);
    setAttr(entry.g, 'title', row.tier === 'acked' ? 'alert acknowledged' : row.tier ? `${row.tier} tier` : 'no alert');
    setText(entry.name, row.name); setAttr(entry.name, 'title', row.name);
    setText(entry.subl, row.sub);
    setText(entry.metric, row.metric); setAttr(entry.metric, 'data-tone', row.metricTone || '');
    const chips = [...(row.flags || []).map(f => [f, f === 'CHASE' || /EXIT|EXPIRES/.test(f) ? 'act' : 'info']), ...(row.chip ? [[row.chip.text, row.chip.tone]] : []),
      ...(row.snoozed ? [['SNOOZED', 'mute']] : [])].slice(0, 2);
    const chipSig = JSON.stringify(chips);
    if (entry.chipSig !== chipSig) { entry.chipSig = chipSig; entry.chips.replaceChildren(...chips.map(([t, tone]) => tag(t, tone))); }
    cls(entry.n, 'is-dim', row.dim);
    cls(entry.n, 'is-test', row.test);
    setAttr(entry.n, 'aria-selected', String(ui.selected === row.key));
    setAttr(entry.n, 'aria-label', `${row.name}. ${row.chip ? row.chip.text : ''}`);
  }
  const phoneLaneTab = id => (id === 'mine' ? 'mine' : id === 'waiting' || id === 'approve' ? 'ideas' : 'watch');
  function renderList(phone, force) {
    const counts = deskModel.counts;
    for (const [id, c] of Object.entries(filterChips)) { setText(c.lastChild, String(id === 'all' ? deskModel.rows.length : counts[id] || 0)); setAttr(c, 'aria-pressed', String(ui.filter === id)); }
    for (const [id, b] of Object.entries(segBtns)) setAttr(b, 'aria-pressed', String(ui.segment === id));
    const laneCount = {mine: 0, ideas: 0, watch: 0};
    let deferred = 0;
    const frozen = ui.hover && !force && !ui.firstRender;
    for (const lane of deskModel.lanes) {
      const L = laneEls.get(lane.id);
      laneCount[phoneLaneTab(lane.id)] += lane.total;
      setAttr(L.lane, 'data-phone-hidden', phone && phoneLaneTab(lane.id) !== ui.phoneTab ? '1' : '0');
      let rows = lane.rows;
      if (lane.id === 'done' && !ui.doneOpen && rows.length > SETTINGS.DONE_COLLAPSED_AFTER) rows = rows.slice(0, SETTINGS.DONE_COLLAPSED_AFTER);
      setText(L.hn, lane.hidden ? `${lane.rows.length} of ${lane.total}` : String(lane.total));
      hide(L.empty, lane.rows.length > 0);
      setText(L.empty, lane.hidden && !lane.rows.length ? `${lane.hidden} row(s) hidden by the filter.` : lane.empty);
      setAttr(L.empty, 'data-tone', lane.id === 'mine' && deskModel.trackerDown ? 'bad' : '');
      const moreText = lane.id === 'done' && lane.rows.length > SETTINGS.DONE_COLLAPSED_AFTER ? (ui.doneOpen ? 'Show fewer' : `Show all ${lane.rows.length}`)
        : lane.more ? `+${lane.more} more (older)` : lane.id === 'approve' && ui.showAll ? 'Show fewer' : '';
      hide(L.more, !moreText); setText(L.more, moreText);
      rows.forEach(r => lastRows.set(r.key, r));
      deferred += patchLane(L, rows, frozen);
    }
    for (const [id, b] of Object.entries(phoneTabs)) { setText(b, `${{mine: 'My trades', ideas: 'Ideas', watch: 'Watch'}[id]} ${laneCount[id]}`); setAttr(b, 'aria-pressed', String(ui.phoneTab === id)); }
    stats.deferred = deferred;
    hide(newPill, !deferred); if (deferred) setText(newPill, `${deferred} new ▲`);
  }
  function patchLane(L, rows, frozen) {
    let deferred = 0;
    const virtual = rows.length > SETTINGS.VIRTUALISE_ABOVE;
    L.virtual = virtual;
    cls(L.rows, 'is-virtual', virtual);
    const want = new Set(rows.map(r => r.key));
    // a row that left the lane: removed, except while the pointer is over the list (then greyed in place)
    L.nodes.forEach((entry, key) => {
      if (want.has(key)) { cls(entry.n, 'is-gone', false); return; }
      if (frozen) { cls(entry.n, 'is-gone', true); return; }
      entry.n.remove(); L.nodes.delete(key);
    });
    if (virtual) {
      const H = SETTINGS.ROW_HEIGHT_PX;
      L.rows.style.height = `${rows.length * H}px`;
      const top = list.scrollTop - L.rows.offsetTop, view = list.clientHeight || 600;
      const from = Math.max(0, Math.floor(top / H) - 10), to = Math.min(rows.length, Math.ceil((top + view) / H) + 10);
      const windowKeys = new Set(rows.slice(from, to).map(r => r.key));
      L.nodes.forEach((entry, key) => { if (!windowKeys.has(key)) { entry.n.remove(); L.nodes.delete(key); } });
      rows.slice(from, to).forEach((row, i) => {
        let entry = L.nodes.get(row.key);
        if (!entry) { entry = rowNode(row); L.nodes.set(row.key, entry); L.rows.appendChild(entry.n); }
        entry.n.style.top = `${(from + i) * H}px`;
        paintRow(entry, row);
      });
      return 0;
    }
    if (L.rows.style.height) L.rows.style.height = '';
    let anchor = null;
    for (const row of rows) {
      let entry = L.nodes.get(row.key);
      if (!entry) {
        if (frozen) { deferred += 1; continue; }   // a new row never lands under the pointer
        entry = rowNode(row); L.nodes.set(row.key, entry);
        if (!ui.firstRender && row.tier === 'decide' && !deskModel.phase.quiet) { entry.n.classList.add('is-new'); setTimeout(() => entry.n.classList.remove('is-new'), 2000); }
        if (!ui.firstRender && row.tier === 'critical') { entry.n.classList.add('is-pulse'); setTimeout(() => entry.n.classList.remove('is-pulse'), 5000); }
      }
      if (entry.n.style.top) entry.n.style.top = '';
      paintRow(entry, row);
      let next = anchor ? anchor.nextSibling : L.rows.firstChild;
      while (next && next.classList.contains('is-gone') && next !== entry.n) next = next.nextSibling;   // greyed rows keep their place
      if (next !== entry.n) L.rows.insertBefore(entry.n, next);
      anchor = entry.n;
    }
    return deferred;
  }

  // ── selection, case file ─────────────────────────────────────────────────────────────────────────────────────────
  function select(key, opts) {
    const o = opts || {};
    if (!key) return;
    const changed = ui.selected !== key;
    ui.selected = key;
    if (changed) { ui.caseSig = null; contextSpec = null; }
    if (isPhone()) document.body.classList.add('dv-case-open');
    render(true);
    if (o.scroll) laneNodeOf(key)?.n.scrollIntoView({block: 'nearest'});
    if (o.focus) caseCol.focus({preventScroll: false});
    if (ui.chart && !overlay.hidden && changed) openChart();   // the open chart follows the selection (setData, same instance)
  }
  const laneNodeOf = key => { for (const L of laneEls.values()) { const e = L.nodes.get(key); if (e) return e; } return null; };
  let contextSpec = null;
  function renderCase(now, force) {
    const row = ui.selected ? (deskModel.byKey.get(ui.selected) || lastRows.get(ui.selected)) : null;
    const gone = row && !deskModel.byKey.has(row.key);
    const typing = caseCol.contains(document.activeElement) && /^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement.tagName);
    if (!row) {
      if (ui.caseSig !== 'empty') { ui.caseSig = 'empty'; caseCol.replaceChildren(el('p', 'dv-case-empty', 'Select a row to open its case file. Selecting never reorders the list.')); }
      return;
    }
    const steps = M.caseSteps(row, srcBundle(), {now, isAcked, isSnoozed, readOnly: readOnly()});
    const sig = JSON.stringify([row.key, gone, steps, row.alerts.map(g => [g.id, g.count, isAcked(g)]), row.name, row.flags, readOnly(), data.forwarding]);
    if (!force && sig === ui.caseSig) return;
    if (typing && ui.caseSig && JSON.parse(ui.caseSig)[0] === row.key) return;   // never rebuild under a half-typed reason
    ui.caseSig = sig;
    const head = el('div', 'dv-casehead');
    if (isPhone()) head.appendChild(btn('‹ Back', 'dv-btn-small', () => { document.body.classList.remove('dv-case-open'); }));
    head.appendChild(el('h2', null, row.name));
    head.appendChild(el('span', 'dv-kind', `${{position: row.src.link ? 'My trade · linked to an MIA idea' : 'My trade · personal', waiting: 'Approved idea · waiting for your entry', idea: 'Idea to approve', pick: "Today's pick", observed: 'Observed signal', plan: "Today's plan", watch: 'Index watch', approaching: 'Paper idea (approaching)', closed: 'Closed today', decided: 'Decided today'}[row.kind] || row.kind}${gone ? ' · this row has left the list' : ''}`));
    const tags = el('span', 'dv-tags');
    const c = row.kind === 'idea' ? M.levelsOfItem(row.src, row.idea).c : row.kind === 'waiting' ? row.src.idea?.contract : null;
    if (row.kind === 'position' || row.kind === 'idea' || row.kind === 'waiting') tags.appendChild(tag('INTRADAY', 'info'));
    if (row.kind === 'idea') tags.appendChild(tag('RULE-MATCH UNPROVEN', 'act'));
    if (row.kind === 'position' && row.src.source === 'PERSONAL') tags.appendChild(tag('PERSONAL', 'mute'));
    const exp = row.expiry || (c?.expiry ? M.expiryFacts(c.expiry, deskModel.phase, now) : null);
    if (exp) tags.appendChild(tag(exp.text, exp.today ? 'act' : 'mute'));
    (row.flags || []).forEach(f => tags.appendChild(tag(f, 'act')));
    if (row.test) tags.appendChild(tag('TEST', 'test'));
    head.appendChild(tags);
    const acts = el('span', 'dv-acts');
    acts.append(...symbolBits(row.symbol, row.exchange));
    if (row.symbol && (row.kind === 'position' || row.kind === 'idea' || row.kind === 'waiting')) {
      const k = el('a', 'dv-btn dv-btn-small', 'Open Kite (you place the order)'); k.href = 'https://kite.zerodha.com/'; k.target = '_blank'; k.rel = 'noopener noreferrer';
      k.title = 'Opens Kite in a new tab. Nothing is pre-filled; MarketMind places no orders.';
      acts.appendChild(k);
    }
    if (chartSource(row)) acts.appendChild(btn('Open chart (F)', 'dv-btn-small', () => openChart(), 'Reference only: opens the chart over the case file; Esc closes it'));
    head.appendChild(acts);
    const why = M.whyLine(row);
    if (why.text) {   // Teaching pattern 1: one sentence from the rule behind the state, with its source key; opens on click
      const w = el('div', 'dv-why');
      const wb = el('button', 'dv-whybtn', 'why?'); wb.type = 'button'; wb.setAttribute('aria-expanded', 'false');
      const wt = el('p', 'dv-whytext'); wt.hidden = true;
      wt.append(document.createTextNode(`${why.text}${why.source ? ` Source: ${why.source}.` : ''} `));
      if (why.term) { const more = el('button', 'dv-link', `Glossary: ${why.term}`); more.type = 'button'; more.addEventListener('click', () => togglePop(true, why.term)); wt.appendChild(more); }
      wb.addEventListener('click', () => { wt.hidden = !wt.hidden; wb.setAttribute('aria-expanded', String(!wt.hidden)); });
      w.append(el('span', null, `Why am I seeing this: ${row.chip ? row.chip.text : words(row.kind)}`), wb);
      head.append(w, wt);
    }
    const body = el('div', 'dv-casebody');
    const flow = el('div', 'dv-flow');
    steps.forEach(st => flow.appendChild(stepNode(st, row)));
    const side = el('div', 'dv-side');
    side.append(eventsCard(row), contextCard(row));
    body.append(flow, side);
    caseCol.replaceChildren(head, body);
  }
  function stepNode(st, row) {
    const n = el('section', 'dv-step'); n.dataset.state = st.state; n.dataset.step = st.id; n.tabIndex = -1;
    const h = el('div', 'dv-sthead'); h.append(el('span', 'dv-stn', String(st.n)), el('h3', null, st.title), tag(st.chip.text, st.chip.tone));
    n.appendChild(h);
    if (st.lines.length) {
      const dl = el('dl', 'dv-kv');
      st.lines.forEach(l => { const d = el('div'); const dd = el('dd', null, l.v); dd.dataset.tone = l.tone || ''; d.append(el('dt', null, l.k), dd); dl.appendChild(d); });
      n.appendChild(dl);
    }
    st.notes.forEach(t => n.appendChild(el('p', 'dv-note', t)));
    if (learnOn() && M.STEP_LEARN[st.id] && !st.na) n.appendChild(el('p', 'dv-learn', M.STEP_LEARN[st.id]));   // Teaching pattern 4 (Learn mode)
    if (st.bar && num(st.bar.stop) && num(st.bar.ltp) && num(st.bar.t1) && st.bar.t1 !== st.bar.stop) {
      const span = st.bar.t1 - st.bar.stop, pct = v => `${Math.max(0, Math.min(100, (v - st.bar.stop) / span * 100))}%`;
      const bar = el('div', 'dv-bar'), track = el('div', 'dv-bartrack');
      if (num(st.bar.entry)) { const e = el('span', 'dv-barmark'); e.style.left = pct(st.bar.entry); e.title = `entry ${price(st.bar.entry)}`; track.appendChild(e); }
      const l = el('span', 'dv-barltp'); l.style.left = pct(st.bar.ltp); l.title = `LTP ${price(st.bar.ltp)}`; track.appendChild(l);
      const lbl = el('div', 'dv-barlbl'); lbl.append(el('span', null, `SL ${price(st.bar.stop)}`), el('span', null, `LTP ${price(st.bar.ltp)}`), el('span', null, `T1 ${price(st.bar.t1)}`));
      bar.append(track, lbl); n.appendChild(bar);
    }
    if (st.message) { const d = el('details'); d.append(el('summary', 'dv-note', 'Notification text (disclosure)'), el('pre', 'dv-note', st.message)); n.appendChild(d); }
    if (st.actions.length) {
      const a = el('div', 'dv-stacts'); const state = el('span', 'dv-state');
      for (const act of st.actions) a.appendChild(actionButton(act, row, a, state));
      a.appendChild(state); n.appendChild(a);
    }
    return n;
  }
  function actionButton(act, row, box, state) {
    if (act.id === 'ack') return btn(act.label, 'dv-btn-small', () => doAck(row.alerts.find(g => g.id === act.group), row, state));
    if (act.id === 'snooze') return btn(act.label, 'dv-btn-small', () => doSnooze(row.alerts.find(g => g.id === act.group), act.minutes, row, state));
    if (act.id === 'approve') return btn('Approve', 'dv-btn-pri', () => decide(act.item, 'approve', '', state), act.title);
    if (act.id === 'reject') return btn('Reject', 'dv-btn-neg', () => decide(act.item, 'reject', '', state));
    if (act.id === 'override') {
      const b = btn(act.label, 'dv-btn-pri', () => {
        if (box.querySelector('input')) return;
        const input = el('input'); input.type = 'text'; input.maxLength = 500; input.placeholder = `Why approve despite the risk gate? (at least ${act.minChars} characters)`;
        const go = btn('Confirm (recorded only)', 'dv-btn-pri', () => { if (input.value.trim().length >= act.minChars) decide(act.item, 'approve', input.value.trim(), state); });
        go.disabled = true;
        input.addEventListener('input', () => { go.disabled = input.value.trim().length < act.minChars; });
        box.insertBefore(input, state); box.insertBefore(go, state); input.focus();
      }, act.title);
      return b;
    }
    if (act.id === 'took') return btn(act.label, 'dv-btn-pri dv-btn-small', () => chooser(row, box, state), 'Link this approved idea to the position you bought in Kite (bookkeeping; nothing is ordered)');
    if (act.id === 'skip') return btn(act.label, 'dv-btn-small', () => { if (window.confirm(`Skip ${row.name}? It leaves the waiting list (kept in history).`)) postLink(act.link, 'skip', {note: ''}, state); });
    return el('span');
  }
  function chooser(row, box, state) {
    if (box.querySelector('select')) return;
    const open = (data.monitor?.active || []).filter(a => !a.closing && !a.link);
    if (!open.length) { setText(state, 'No unlinked open position. Buy in Kite first; an exact-symbol buy links automatically.'); return; }
    const sel = el('select');
    open.forEach(a => { const o = el('option', null, `${a.name} · ${a.side} ${a.quantity ?? ''} @ ${price(a.avg_price)}`); o.value = a.position_id; sel.appendChild(o); });
    const go = btn('Link position', 'dv-btn-pri dv-btn-small', () => postLink(row.src.link_id, 'enter', {position_id: sel.value, note: ''}, state));
    box.insertBefore(sel, state); box.insertBefore(go, state);
  }
  function eventsCard(row) {
    const card = el('section', 'dv-card'); card.appendChild(el('h3', null, "This row's events"));
    const items = [];
    row.alerts.forEach(g => items.push({at: g.latest.event_at, tier: isAcked(g) ? 'acked' : g.tier, text: `${words(g.latest.event_type).toLowerCase()}${g.count > 1 ? ` ×${g.count}` : ''}${num(g.latest.price) ? ` at ${price(g.latest.price)}` : ''}`}));
    if (row.kind === 'position') (row.src.alerts || []).forEach(a => { if (!items.some(i => i.at === a.at)) items.push({at: a.at, tier: 'info', text: `${words(a.type).toLowerCase()}${num(a.price) ? ` at ${price(a.price)}` : ''}`}); });
    if (row.idea?.events) row.idea.events.forEach(e => items.push({at: e.at, tier: 'info', text: `${words(e.type).toLowerCase()}${num(e.price) ? ` at ${price(e.price)}` : ''}`}));
    items.sort((a, b) => tsOf(b.at) - tsOf(a.at));
    if (!items.length) { card.appendChild(el('p', 'dv-empty', 'No events for this row yet.')); return card; }
    const ol = el('ol', 'dv-events');
    items.slice(0, 40).forEach(i => { const li = el('li'); li.append(el('span', 'tm', hhmm(i.at)), el('span', `dv-g g-${i.tier}`), el('span', null, i.text)); ol.appendChild(li); });
    card.appendChild(ol);
    return card;
  }
  function contextCard(row) {   // R-089 market context from Insight (context-panel.js reads it, memoised); loaded on selection
    const card = el('section', 'dv-card'); card.appendChild(el('h3', null, 'Market context (Insight)'));
    const c = row.kind === 'idea' ? M.levelsOfItem(row.src, row.idea).c : null;
    const symbol = c?.underlying || row.src.underlying || (row.kind === 'plan' || row.kind === 'watch' ? 'NIFTY' : row.kind === 'pick' ? row.symbol : null);
    const block = symbol && window.MIA_CONTEXT?.evidence ? window.MIA_CONTEXT.evidence({symbol, side: c?.option_type, strike: Number(c?.strike), action: 'BUY'}) : null;
    const none = el('p', 'dv-empty', symbol ? 'Market context unavailable right now (Insight); nothing is inferred.' : 'No market context for this row.');
    card.appendChild(block || none);
    if (block) setTimeout(() => { if (block.isConnected && !block.textContent.trim()) block.replaceWith(none); }, 2500);   // filled async; blank = unavailable
    return card;
  }

  // ── actions (existing endpoints only; every write is a click) ────────────────────────────────────────────────────
  async function post(url, body) {
    const r = await fetch(url, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body || {})});
    let d = {}; try { d = await r.json(); } catch { /* empty body */ }
    if (!r.ok) throw new Error(typeof d.detail === 'string' ? d.detail : `HTTP ${r.status}`);
    return d;
  }
  async function doAck(g, row, state) {
    if (!g || readOnly()) return;
    localAcks.add(g.id);
    try {
      if (window.MIA_ALERT_ACKS?.ack) await window.MIA_ALERT_ACKS.ack(g.id, {symbol: row.name, kind: g.latest.event_type, tier: g.tier});
      else await post(`${API}/alerts/ack`, {key: g.id, symbol: row.name, kind: g.latest.event_type, tier: g.tier, source: 'desk-v2'});
      if (state) setText(state, 'Acknowledged (the row stays; its glyph turns hollow).');
    } catch (e) { localAcks.delete(g.id); if (state) setText(state, `Acknowledge failed: ${e.message}`); }
    schedule();
  }
  async function doSnooze(g, minutes, row, state) {
    if (!g || g.tier === 'critical' || readOnly()) return;   // CRITICAL is never snoozed (the server refuses it too)
    try {
      await post(`${API}/alerts/snooze`, {key: g.id, minutes, symbol: row.name, kind: g.latest.event_type, tier: g.tier, source: 'desk-v2'});
      if (state) setText(state, `Snoozed ${minutes} min.`);
      await window.MIA_ALERT_ACKS?.refresh?.();
    } catch (e) { if (state) setText(state, `Snooze failed: ${e.message}`); }
    schedule();
  }
  async function decide(item, action, reason, state) {
    if (readOnly() || item.test) return;
    setText(state, '…');
    try {
      const d = await post(`${API}/inbox/${encodeURIComponent(item.event_id)}/${action}?mode=live`, {note: '', override_reason: reason || ''});
      setText(state, `✓ ${d.status || action.toUpperCase()} · recorded only, nothing is ordered${d.link ? ' · now in Approved · waiting' : ''}`);
      setTimeout(() => POLL.refreshNow(URLS.monitor), 800);
    } catch (e) { setText(state, `✗ ${e.message}`); }
  }
  async function postLink(linkId, action, body, state) {
    if (readOnly()) return;
    setText(state, '…');
    try { const d = await post(`${API}/links/${encodeURIComponent(linkId)}/${action}?mode=live`, body); setText(state, `✓ ${words(d.state || action)} · bookkeeping only, nothing ordered`); setTimeout(() => POLL.refreshNow(URLS.monitor), 800); }
    catch (e) { setText(state, `✗ ${e.message}`); }
  }

  // ── chart overlay: reference only, created on the first open, ONE instance, setData on selection ─────────────────
  const TFS = [['1m', '1m', null], ['5m', '5m', '5m'], ['15m', '15m', '15m'], ['1h', '60m', '60m'], ['1D', 'day', 'day']];
  function chartSource(row) {
    if (!row) return null;
    const token = Number(row.token);
    if (token > 0 && !row.test) return {kind: 'watch', token};
    if (row.ideaId) return {kind: 'idea', ideaId: row.ideaId, instrument: row.symbol && row.exchange === 'NFO' ? 'contract' : 'underlying'};
    return null;
  }
  function levelsOf(row) {
    const s = row.src || {};
    if (row.kind === 'position') return {entry: s.avg_price, stop: s.current_stop ?? s.stop, targets: s.targets || []};
    if (row.kind === 'idea') { const l = M.levelsOfItem(s, row.idea); return {entry: l.entry, stop: l.stop, targets: l.targets || []}; }
    if (row.kind === 'waiting') return {entry: s.idea?.entry, stop: s.idea?.stop, targets: s.idea?.targets || []};
    if (row.kind === 'pick') return {entry: s.levels?.entry, stop: s.levels?.stop, targets: s.levels?.targets || []};
    return {};
  }
  function ensureChart() {
    if (ui.chart) return ui.chart;
    const box = el('div', 'dv-chartbox');
    box.style.setProperty('--dv-chart-w', `${SETTINGS.CHART_OVERLAY.width}px`);
    box.style.setProperty('--dv-chart-h', `${SETTINGS.CHART_OVERLAY.height}px`);
    const head = el('div', 'dv-charthead'), title = el('strong'), tfs = el('span', 'dv-seg'), lv = el('span', 'dv-tags');
    const tfb = {};
    TFS.forEach(([label]) => { const b = el('button', null, label); b.type = 'button'; b.addEventListener('click', () => { ui.chart.tf = label; ui.chart.picked = true; loadChart(); }); tfb[label] = b; tfs.appendChild(b); });
    head.append(title, tfs, lv, el('span', 'dv-grow'), btn('✕ Close (Esc)', 'dv-btn-small', () => closeChart()));
    const area = el('div', 'dv-chartarea'), status = el('div', 'dv-chartstatus', 'Reference only · closed candles · Ctrl + scroll to zoom');
    box.append(head, area, status);
    overlay.appendChild(box);
    ui.chart = {box, title, tfb, lv, area, status, chart: null, series: null, lines: [], tf: '5m', picked: false, key: null, busy: false, timer: null};
    return ui.chart;
  }
  function openChart() {
    const row = ui.selected ? (deskModel.byKey.get(ui.selected) || lastRows.get(ui.selected)) : null;
    const srcSpec = chartSource(row);
    if (!srcSpec) return;
    const ch = ensureChart();
    overlay.hidden = false;
    if (ch.key !== row.key && !ch.picked) ch.tf = srcSpec.kind === 'watch' && row.exchange === 'NSE' ? '15m' : '5m';
    ch.key = row.key; ch.row = row; ch.spec = srcSpec;
    ch.title.textContent = `${row.name} · chart (reference only)`;
    ch.lv.replaceChildren(...Object.entries(levelsOf(row)).flatMap(([k, v]) => (k === 'targets' ? (v || []).slice(0, 3).map((t, i) => [`T${i + 1}`, t]) : [[k === 'entry' ? 'Entry' : 'SL', v]]))
      .filter(([, v]) => num(v)).map(([k, v]) => tag(`${k} ${price(v)}`, k === 'SL' ? 'crit' : k === 'Entry' ? 'info' : 'dec')));
    loadChart();
    clearInterval(ch.timer);
    ch.timer = setInterval(() => { if (!document.hidden && !overlay.hidden) loadChart(); }, 30000);
  }
  function closeChart() { overlay.hidden = true; if (ui.chart) clearInterval(ui.chart.timer); }
  async function loadChart() {
    const ch = ui.chart; if (!ch || overlay.hidden || ch.busy) return;
    Object.entries(ch.tfb).forEach(([k, b]) => b.setAttribute('aria-pressed', String(k === ch.tf)));
    const spec = TFS.find(t => t[0] === ch.tf) || TFS[1];
    let url, note = '';
    if (ch.spec.kind === 'watch') url = `${API}/watch/chart?instrument_token=${ch.spec.token}&timeframe=${spec[1]}`;
    else { let tf = spec[2]; if (!tf) { tf = '5m'; note = ' · 1m is not stored for this idea, showing 5m'; } url = `${API}/ideas/${encodeURIComponent(ch.spec.ideaId)}/chart?mode=${ui.test ? 'replay' : 'live'}&instrument=${ch.spec.instrument}&timeframe=${tf}`; }
    const want = `${ch.key}|${ch.tf}`;
    ch.busy = true; stats.candleRequests += 1;
    try {
      const r = await fetch(url);
      const d = await window.readMarketJson(r);
      if (!r.ok) throw new Error(typeof d.detail === 'string' ? d.detail : 'unavailable');
      if (`${ch.key}|${ch.tf}` !== want) return;
      if (!window.LightweightCharts) throw new Error('chart library unavailable');
      if (!ch.chart) {
        ch.chart = window.MIA_CHART.create(ch.area, {autoSize: true, layout: {background: {color: '#13131e'}, textColor: '#dce6f2'},
          grid: {vertLines: {color: '#263044'}, horzLines: {color: '#263044'}},
          timeScale: {timeVisible: true, secondsVisible: false, tickMarkFormatter: window.MIA_IST?.tick},
          localization: {locale: 'en-IN', timeFormatter: t => new Date(Number(t) * 1000).toLocaleString('en-IN', {timeZone: 'Asia/Kolkata', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit', hour12: false})}});
        ch.series = ch.chart.addCandlestickSeries();
        stats.chartInstances += 1;
      }
      const candles = d.candles || [];
      ch.series.setData(candles);
      ch.lines.forEach(l => { try { ch.series.removePriceLine(l); } catch { /* gone */ } });
      ch.lines = [];
      const lv = levelsOf(ch.row);
      const add = (label, p, color, style) => { if (num(p) && p > 0) ch.lines.push(ch.series.createPriceLine({price: p, color, lineWidth: 2, lineStyle: style || 0, title: `${label} ${price(p)}`, axisLabelVisible: true})); };
      add('Entry', lv.entry, '#38bdf8', 2); add('SL', lv.stop, '#ef4444'); (lv.targets || []).slice(0, 3).forEach((t, i) => add(`T${i + 1}`, t, '#22c55e', 2));
      if (ch.loadedKey !== want) { ch.chart.timeScale().fitContent(); ch.loadedKey = want; }
      const last = candles.at(-1)?.time;
      ch.status.textContent = `Reference only · ${ch.tf} closed candles${last ? ` · last ${hhmm(new Date(last * 1000).toISOString())} IST` : ' · none yet'}${ch.row.stale ? ' · LTP stale' : ''}${ch.row.test ? ' · TEST DATA' : ''}${note}`;
    } catch (e) { ch.status.textContent = `Chart unavailable: ${e.message}`; }
    finally { ch.busy = false; }
  }

  // ── keyboard (spec 9 + trader review: filter on t, chart on f/F; no key approves) ───────────────────────────────
  const typingIn = t => t && (/^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName) || t.isContentEditable);
  document.addEventListener('keydown', ev => {
    if (ev.defaultPrevented || ev.ctrlKey || ev.metaKey || ev.altKey || typingIn(ev.target)) return;
    const k = ev.key;
    if (k === 'Escape') {
      if (!overlay.hidden) { closeChart(); ev.preventDefault(); return; }
      if (!pop.hidden) { togglePop(false); return; }
      if (document.body.classList.contains('dv-case-open')) { document.body.classList.remove('dv-case-open'); return; }
      if (caseCol.contains(document.activeElement)) { list.focus(); return; }
      if (ui.filter !== 'all') { ui.filter = 'all'; render(true); }
      return;
    }
    if (!overlay.hidden) return;   // while the chart is open, only Esc acts
    if (ui.gPending && /^[1-5]$/.test(k)) {
      ui.gPending = false;
      const lane = deskModel.lanes[Number(k) - 1]; if (lane?.rows[0]) select(lane.rows[0].key, {scroll: true});
      ev.preventDefault(); return;
    }
    ui.gPending = false;
    const row = ui.selected ? deskModel.byKey.get(ui.selected) : null;
    const handled = () => ev.preventDefault();
    if (k === 'j' || k === 'ArrowDown') { if (document.activeElement === list || !caseCol.contains(document.activeElement)) { select(M.neighbour(deskModel, ui.selected, 1), {scroll: true}); handled(); } }
    else if (k === 'k' || k === 'ArrowUp') { if (document.activeElement === list || !caseCol.contains(document.activeElement)) { select(M.neighbour(deskModel, ui.selected, -1), {scroll: true}); handled(); } }
    else if (k === 'Enter' && (document.activeElement === list || document.activeElement === document.body)) { caseCol.querySelector('.dv-step')?.focus(); handled(); }
    else if (k === 'a' && row) { const g = row.alerts.find(x => !isAcked(x) && (x.tier === 'critical' || x.tier === 'action')); if (g) doAck(g, row); handled(); }
    else if (k === 'A') { deskModel.rows.forEach(r => r.alerts.filter(g => g.tier === 'action' && !isAcked(g)).forEach(g => doAck(g, r))); handled(); }   // never CRITICAL
    else if (k === 's' && row) { const g = row.alerts.find(x => !isAcked(x) && x.tier === 'action'); if (g) doSnooze(g, 15, row); handled(); }
    else if (k === 'c' && row?.symbol) { copyText(row.symbol, () => {}); handled(); }
    else if ((k === 'f' || k === 'F') && row) { openChart(); handled(); }
    else if (k === 't') { const i = M.FILTERS.indexOf(ui.filter); ui.filter = M.FILTERS[(i + 1) % M.FILTERS.length]; render(true); handled(); }
    else if (k === 'g') { ui.gPending = true; setTimeout(() => { ui.gPending = false; }, 1500); }
    else if (k === '?') { togglePop(); handled(); }
  });

  // age labels and the clock: text only, once a second
  setInterval(() => { if (!document.hidden && deskModel) { renderStrip(Date.now()); } }, 1000);
  window.addEventListener('resize', () => schedule());
  window.MIA_DESK_V2 = {stats, state: ui, select, openChart, closeChart, render: (force = true) => render(force), model: () => deskModel, poller: () => POLL.stats()};
  render(true);
})();
