"use strict";
// T-389 desk v2 (docs/designs/T-389-orchestrator-desk-redesign.md; trader review docs/reviews/2026-10/ux-T-389-trader-review.md):
// one row per subject in the list sections, one case file, the KPI strip and one line of states. The only Desk layout
// (owner 21 Oct cleanup: the ?desk=v1 layout and its switch are removed). Rows come from desk-model.js (pure); data from
// the EXISTING same-origin endpoints through the shared poller (desk-poll.js: one poll per source, paused in hidden tabs).
// Decision support only: no order is placed, modified or cancelled; Approve / Reject record a decision and are click-only;
// "Open Kite" only opens Kite, where YOU place the order. Charts are reference only: an overlay opened on demand (F).
(() => {
  const M = window.MIA_DESK_MODEL, F = window.MIA_FMT;
  if (!M || !F) return;
  // T-886: the pure view helpers (ticket fields, fact cards, formats); without them the case file keeps the step boxes
  const V = window.MIA_DESK_VIEW || null;
  const {SETTINGS} = M;
  const {num, money, price, signedMoney, hhmm, stamp, words, tsOf} = F;
  const API = '/api/orchestrator';
  const URLS = {
    // T-602: view=desk leaves each entry card's evidence out (DESK_DETAIL_KEYS); the case file reads it from
    // GET /inbox/{event_id} when the card opens (withDetail). alerts-fx.js and desk-live-prices.js poll this SAME url.
    monitor: `${API}/monitor?mode=live&view=desk`, picks: `${API}/picks`, observed: `${API}/observed-signals`, plan: `${API}/premarket-plan`,
    session: `${API}/session/mode`, budget: `${API}/risk-budget`, riskDay: `${API}/risk-day`, ideas: `${API}/ideas?mode=live&limit=400&notified_only=true`,
    config: `${API}/ideas/config`, history: `${API}/inbox?mode=live&limit=200`, testMode: `${API}/test-mode`,
    testQueue: `${API}/inbox?mode=replay&view=queue&limit=500`, outcomes: `${API}/session-outcomes`,
    // the SAME source key alert-acks.js polls (60 s): joining it costs no extra request; its loader adds today's IST date
    alertHistory: `${API}/alerts/history`,
    // 8 Oct 2026: the SAME source key alerts-fx.js polls (new-idea sound policy, ranked shortlist, NSE calendar for carried ideas)
    dayPolicy: `${API}/desk/day-policy`,
    // T-409 / U1: the NIFTY market-context card (read-only)
    niftyCtx: `${API}/nifty-context`,
    // T-870 / T-872: each idea family's rule basis and latest measured edge (read-only; changes nightly at most)
    familyEvidence: `${API}/family-evidence`,
    // T-1401: the NIFTY side KPI (the SAME source key desk-watch.js polls: no extra request)
    watch: `${API}/desk/watch`,
  };
  const CADENCE = {monitor: 15000, picks: 10000, observed: 10000, plan: 60000, session: 30000, budget: 60000, ideas: 60000, config: 300000,
    history: 60000, testMode: 60000, testQueue: 15000, outcomes: 60000, alertHistory: 60000, riskDay: 30000, dayPolicy: 300000,
    niftyCtx: 30000, familyEvidence: 600000, watch: 15000};
  // T-1564: through the poller's conditional GET (If-None-Match with the last ETag; a 304 reuses the last body)
  const LOADERS = {alertHistory: () => POLL.getJson(`${API}/alerts/history?date=${encodeURIComponent(F.todayIst())}`)};

  // ── poller: the shared desk-poll.js when present, else a small adapter with the same subscribe() shape ─────────────
  const POLL = window.MIA_DESK_POLL || (() => {
    const subs = new Map(), tags = new Map();
    // T-1564: the same conditional GET as desk-poll.js (last ETag + body per url; a 304 reuses the body)
    const getJson = async (url) => {
      const memo = tags.get(url), headers = {Accept: 'application/json'};
      if (memo) headers['If-None-Match'] = memo.etag;
      const r = await fetch(url, {cache: 'no-store', headers});
      if (r.status === 304 && memo) return memo.data;
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      const d = await r.json(), etag = r.headers.get('ETag');
      if (etag) tags.set(url, {etag, data: d}); else tags.delete(url);
      return d;
    };
    const tick = async (url) => {
      const s = subs.get(url); if (!s || s.busy || document.hidden) return;
      s.busy = true;
      try { const d = await getJson(url); s.fns.forEach(f => f.onData(d)); }
      catch (e) { s.fns.forEach(f => f.onError && f.onError(e)); } finally { s.busy = false; }
    };
    return {
      getJson,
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
  const data = {monitor: null, monitorError: null, picks: null, observed: null, plan: null, session: null, budget: null, ideas: null, riskDay: null,
    limits: null, history: null, testMode: null, testQueue: null, outcomes: null, alertHistory: null, dayPolicy: null,
    niftyCtx: undefined, niftyCtxError: null, niftyCtxAt: null, watch: undefined, at: {}, err: {}};
  // The last /monitor row of each position this page saw while it was open (memory only, never stored): the after-close
  // review reads its stop, link and early-exit evidence, which the closed-trade rows do not carry.
  const seen = new Map();
  // T-1348 / T-1580: the footer section Expired folds on every layout (Take with care never folds); the choice is remembered
  // on this browser only ({lane id: true when folded}); without storage it renders folded (M.FOLDED_BY_DEFAULT)
  const FOLD_PREF = 'mia-dv-folds';
  const savedFolds = (() => { try { const v = JSON.parse(localStorage.getItem(FOLD_PREF) || '{}'); return v && typeof v === 'object' && !Array.isArray(v) ? v : {}; } catch { return {}; } })();
  const ui = {folds: Object.fromEntries(M.FOLDABLE_LANES.map(id => [id, typeof savedFolds[id] === 'boolean' ? savedFolds[id] : M.FOLDED_BY_DEFAULT.includes(id)])), selected: null, test: false,
    hover: false, phoneTab: 'active', showAll: false, entryAll: false, moreCards: false, openCards: new Set(),
    keysOn: false, gPending: false, caseSig: null, chart: null, lastMonitorVersion: null, firstRender: true, view: 'desk', capOpen: false,
    ctxOpen: false, ctxSig: null};
  const alertCap = () => { const v = window.MIA_ALERT_CAP?.value; return Number.isInteger(v) && v > 0 ? v : null; };
  const stats = {renders: 0, lastRenderMs: 0, maxRenderMs: 0, writes: 0, chartInstances: 0, candleRequests: 0, deferred: 0};
  const LOOPBACK = /^(localhost|127\.0\.0\.1|\[::1\]|::1)$/;
  const isPhone = () => window.matchMedia ? window.matchMedia(`(max-width: ${SETTINGS.PHONE_MAX_WIDTH}px)`).matches : false;
  const readOnly = () => isPhone() || !LOOPBACK.test(location.hostname);
  const localAcks = new Set(), localSnoozes = new Map(), actionFeedback = new Map(), pendingSafeActions = new Set();
  const actionFeedbackKey = act => act?.id === 'ack' || act?.id === 'snooze' ? `${act.id}:${act.group}`
    : act?.link && ['skip', 'took'].includes(act.id) ? `link:${act.id}:${act.link}`
      : act?.id === 'adopt' ? `adopt:${act.positionId}:${act.ideaId}` : null;
  const isAcked = g => Boolean(window.MIA_ALERT_ACKS?.isAckedGroup?.(g)) || localAcks.has(g.id);
  const isSnoozed = id => {
    const until = localSnoozes.get(String(id));
    if (until && until > Date.now()) return true;
    if (until) localSnoozes.delete(String(id));
    return Boolean(window.MIA_ALERT_ACKS?.isSnoozed?.(id));
  };
  const learnOn = () => { try { return Boolean(window.MIA_COACH?.learn?.()); } catch { return false; } };

  // ── DOM helpers (textContent only; server text is never parsed as HTML) ───────────────────────────────────────────
  const el = (tag, cls, text) => { const n = document.createElement(tag); if (cls) n.className = cls; if (text !== undefined) n.textContent = text; return n; };
  const setText = (n, t) => { t = t == null ? '' : String(t); if (n.textContent !== t) { n.textContent = t; stats.writes += 1; } };
  const cls = (n, c, on) => { if (n.classList.contains(c) !== Boolean(on)) n.classList.toggle(c, Boolean(on)); };
  const hide = (n, h) => { if (n.hidden !== Boolean(h)) n.hidden = Boolean(h); };
  const setAttr = (n, k, v) => { v = v == null ? '' : String(v); if (n.getAttribute(k) !== v) { n.setAttribute(k, v); stats.writes += 1; } };
  const btn = (text, cls, onClick, title) => { const b = el('button', `dv-btn ${cls || ''}`.trim(), text); b.type = 'button'; if (title) b.title = title; if (onClick) b.addEventListener('click', onClick); return b; };
  const tag = (text, tone) => el('span', `dv-tag t-${tone || 'mute'}`, text);
  // T-1512: a fact value in words through the one card-detail formatter (/ui-core/fact-format.js as MIA_FACTS)
  const factText = s => { const X = window.MIA_FACTS; return X && typeof s === 'string' ? X.factValue(s) : s; };
  // T-1348: a layout size from desk-v2.css (the one place sizes live), in px; the fallback only before the sheet loads
  const cssPx = (n, name, fallback) => { const v = parseFloat(getComputedStyle(n).getPropertyValue(name)); return Number.isFinite(v) && v > 0 ? v : fallback; };
  const istTime = iso => F.hhmm(iso);
  // T-386 follow-up: one copy helper for both desks (desk-format.js copyPlainText: navigator.clipboard on a secure page,
  // off-screen textarea + execCommand('copy') on the plain-HTTP LAN page) and the exact symbol (kiteSymbolText: no
  // "NFO:" prefix, no hidden, formatting or non-breaking characters). When both paths fail the code is selected.
  // Keyboard 'c' and the test hook: copy the exact symbol; done(label) gets 'Copied' or the manual-copy label.
  function copyText(text, done) {
    const value = F.kiteSymbolText(text) || String(text ?? '');
    F.copyPlainText(value, ok => done(ok ? F.COPY_LABEL.done : F.COPY_LABEL.failed));
  }
  function symbolBits(raw, exchange) {
    const symbol = F.kiteSymbolText(raw);
    if (!symbol) return [];
    const code = el('code', null, symbol);
    code.className = 'dv-sym';
    code.title = `Kite tradingsymbol · exchange ${exchange || 'NFO'}`;
    const b = btn(F.COPY_LABEL.idle, 'dv-btn-small', null, 'Copy the Kite symbol, then paste it into Kite search');
    b.setAttribute('aria-label', `Copy Kite symbol ${symbol}`);
    let timer = null;
    const settle = (text, ms) => { b.textContent = text; clearTimeout(timer); timer = setTimeout(() => { b.textContent = F.COPY_LABEL.idle; }, ms); };
    b.addEventListener('click', ev => {
      ev.stopPropagation();
      F.copyPlainText(symbol, ok => {
        if (ok) { settle(F.COPY_LABEL.done, F.COPY_MS.done); return; }
        try { const r = document.createRange(); r.selectNodeContents(code); const s = window.getSelection(); s.removeAllRanges(); s.addRange(r); } catch { /* label says what to do */ }
        settle(F.COPY_LABEL.failed, F.COPY_MS.failed);
      });
    });
    return [code, b];
  }

  // ── page skeleton ────────────────────────────────────────────────────────────────────────────────────────────────
  document.body.classList.add('desk-v2-on');
  // The desk is shown only once every stylesheet it is drawn with has loaded (or failed: then it shows, marked
  // data-css-load="failed"). T-883: that was desk-v2.css alone; the alert bar's alerts-fx.css (trade-alarm.js) and the
  // watch cards' desk-watch.css (desk-watch.js, via holdForCss) arrive separately, and when one landed after the desk was
  // shown it restyled the visible desk and moved it (release gate under load: CLS 0.18 at 1366 with desk-watch.css late,
  // 0.013-0.027 at 1920 with alerts-fx.css late). A sheet already done (data-css-done, or its sheet object) is not waited for.
  const cssPending = new Set();
  function holdForCss(link) {
    if (!link || link.dataset.cssDone || link.sheet || cssPending.has(link)) return;
    cssPending.add(link);
    root.style.visibility = 'hidden';
    const done = ok => {
      link.dataset.cssDone = ok ? 'ok' : 'failed';
      if (!ok) root.dataset.cssLoad = 'failed';
      cssPending.delete(link);
      if (!cssPending.size) root.style.removeProperty('visibility');
    };
    link.addEventListener('load', () => done(true), {once: true});
    link.addEventListener('error', () => done(false), {once: true});
  }
  const css = document.createElement('link'); css.rel = 'stylesheet'; css.href = '/desk-v2.css';
  document.head.appendChild(css);
  const root = el('div'); root.id = 'desk-v2'; root.setAttribute('role', 'application'); root.setAttribute('aria-label', 'Orchestrator desk');
  holdForCss(css);
  holdForCss(document.getElementById('alerts-fx-css'));
  // T-937 (T-452 audit, framed phone boot CLS 0.109; 0.25-0.47 with the fixture's rows): on the phone everything stacks in
  // one column, so each first answer that lands moved what was already drawn: the strip pills re-wrapped as their texts
  // arrived (Kite, mode, risk, the TEST button), the banners and the NIFTY bias chip / watchlist panel appeared above the
  // lists, lanes grew as picks / plan / observed rows came in. On the phone the desk is therefore drawn hidden under a
  // fixed loading mask (.dv-bootmask: "Loading desk…" and skeleton rows, out of flow) until every source the desk
  // subscribed at load and the ones its neighbours draw from (acks, alert cap, desk/watch) answered once (data or error),
  // then shown in one frame at its settled geometry: data-boot hold -> ready. BOOT_HOLD_MAX_MS bounds a source that never
  // answers (data-boot="timeout": shown as it is). Wider screens never hold (data-boot="off"): their rows are fixed-height
  // and their late regions have reserved boxes (T-546 / T-612.5 / T-886).
  const BOOT_HOLD_MAX_MS = 8000;
  root.dataset.boot = 'hold';
  const bootWait = new Set(), bootSeen = new Set(), bootUnsub = [];
  let bootRaf = 0;
  const bootTimer = setTimeout(() => bootDone('timeout'), BOOT_HOLD_MAX_MS);
  function bootMark(name) { if (root.dataset.boot === 'hold' && !bootSeen.has(name)) { bootSeen.add(name); schedule(); } }
  function bootDone(state) {
    if (root.dataset.boot !== 'hold') return;
    clearTimeout(bootTimer); cancelAnimationFrame(bootRaf);
    root.dataset.boot = state;
    bootMask.remove();
    bootUnsub.splice(0).forEach(u => u());
  }
  function bootCheck(phone) {   // end of render(): settled -> shown on the next frame (after the neighbours' paints of the same answers)
    if (root.dataset.boot !== 'hold') return;
    if (!phone) { bootDone('off'); return; }
    if (!bootRaf && [...bootWait].every(n => bootSeen.has(n))) bootRaf = requestAnimationFrame(() => { bootRaf = 0; if ([...bootWait].every(n => bootSeen.has(n))) bootDone('ready'); });
  }
  // T-1401 (T-1394 sections 3 and 6.2; owner 23 Oct: "no standalone application opening"): the Desk lives only inside the
  // web app's shell, whose header (pages, clock, Refresh, ? menu) and right rail (Market & status panel, Alert box) show the
  // session, the index prices, Kite, SHADOW, the data age, the open risk and every alert once. The Desk itself is the
  // template's KPI strip over its content: the list column (My trades, Decide now, Waiting for entry, folded Done today /
  // Hard to exit / Held by backtest) and the case card over the card grid. Its own controls (Desk | Review, Live | TEST,
  // the Desk ? sheet) sit on one tools line at the top of the list column.
  const kpiHost = el('div', 'dv-kpis'); kpiHost.dataset.testid = 'desk-kpis';
  const pLoad = el('span', 'dv-pill dv-load'); pLoad.dataset.testid = 'alert-load';
  // READ-ONLY on a phone or a LAN screen (no acknowledge, snooze, approve or reject there); the Insight market-data check
  // only when it is not OK (the Market panel's "Data" age is the web shell's)
  const pRO = el('span', 'dv-pill', 'READ-ONLY'); pRO.dataset.testid = 'read-only'; pRO.hidden = true;
  pRO.title = 'This screen is read-only (phone or LAN): no acknowledge, snooze, approve or reject here; the server also refuses remote writes. It does not sound.';
  const pInsight = el('span', 'dv-pill'); pInsight.dataset.testid = 'insight-check'; pInsight.hidden = true;
  const pDisc = el('span', 'dv-pill'); pDisc.dataset.testid = 'day-discipline';
  // T-978: shown only when the night backtest results are not current (GET /desk/day-policy backtest_results)
  const pBt = el('span', 'dv-pill dv-btfresh'); pBt.hidden = true; pBt.dataset.testid = 'backtest-freshness';
  const liveSeg = el('span', 'dv-seg'); liveSeg.setAttribute('role', 'group'); liveSeg.setAttribute('aria-label', 'Live or TEST data');
  const bLive = el('button', null, 'Live'), bTest = el('button', null, 'TEST data');
  bLive.type = bTest.type = 'button';
  bTest.title = 'REPLAY / TEST DATA: recorded sessions only, never forwarded, never approvable. Not remembered across reloads.';
  bLive.addEventListener('click', () => setTest(false)); bTest.addEventListener('click', () => setTest(true));
  liveSeg.append(bLive, bTest);
  const helpBtn = btn('?', 'dv-btn-small', () => togglePop(), 'Desk keys, the glossary, the tour, Learn mode and the alert settings');
  helpBtn.setAttribute('aria-haspopup', 'dialog'); helpBtn.setAttribute('aria-label', 'Desk help: keys, glossary, tour, alert settings');
  helpBtn.classList.add('dv-help');
  // T-389.12: Desk | Review. Review holds outcomes, alert history, replay, TEST runs, diagnostics and operations
  // (desk-review.js, built on first open; its sources poll only while it is shown). A reload always opens the Desk.
  const viewSeg = el('span', 'dv-seg dv-viewseg'); viewSeg.setAttribute('role', 'group'); viewSeg.setAttribute('aria-label', 'Desk or Review');
  const bDesk = el('button', null, 'Desk'), bReview = el('button', null, 'Review');
  bDesk.type = bReview.type = 'button';
  bReview.title = 'Review: session outcomes, your closed trades (what to learn), alert history + CSV, day replay, TEST runs, paper ideas, scanner, markets, diagnostics, operations';
  bDesk.addEventListener('click', () => showView('desk')); bReview.addEventListener('click', () => showView('review'));
  viewSeg.append(bDesk, bReview);
  const tourSlot = el('span', 'dv-tourslot');   // desk-tour.js: "Tour after the close" chip while the session runs
  const tools = el('div', 'dv-tools'); tools.setAttribute('aria-label', 'Desk view and tools');
  // T-1445 (owner 23 Oct: no ticking timers on cards): the ONE freshness note of the Desk, whole minutes, redrawn when the
  // minute changes (never a seconds counter): when the Desk last read /monitor
  const pUpd = el('span', 'dv-updated num', ''); pUpd.dataset.testid = 'desk-updated'; pUpd.hidden = true;
  tools.append(viewSeg, liveSeg, pRO, pLoad, pInsight, pBt, pDisc, el('span', 'dv-grow'), pUpd, tourSlot, helpBtn);
  // the drawer of the Desk (ui-drawer.js, one at a time, Esc closes): the KPIs' basis, the NIFTY side, the waiting list
  let drawer = null, UI = null;
  // T-409 / U1 (user 8 Oct 2026): the NIFTY market-context card, READ-ONLY. T-1401: it is the "NIFTY side" KPI (the bias
  // from GET /desk/watch); its drawer holds the context line with its age, the details below and desk-watch.js's bias
  // chip (rule's contract, truth checks). Context, not a signal: the staged NIFTY ideas are the alert source.
  const ctxLine = el('div', 'dv-ctxline'); ctxLine.setAttribute('aria-label', 'NIFTY market context (read-only)');
  const ctxText = el('span', 'dv-ctxtext', 'NIFTY context: loading…');
  const ctxAge = el('span', 'dv-ctxage num', '');
  ctxLine.append(ctxText, ctxAge);
  // 9 Oct 2026 (user): the mount point for desk-watch.js (the stable NIFTY bias chip and its details)
  const watchSlot = el('span', 'dw-slot'); watchSlot.id = 'dv-watchslot';
  const ctxWhy = el('p', 'dv-ctxwhytext');
  const ctxPanel = el('section', 'dv-ctxpanel'); ctxPanel.id = 'dv-ctxpanel';
  ctxPanel.setAttribute('aria-label', 'NIFTY market context details');
  // T-1448: the day's NIFTY plan (GET /premarket-plan session_plan, the shared 60 s poll): bias, set time, status, levels,
  // contracts and the last sessions. The 09:30 plan row lapses at its window close and leaves the watch lane; this stays.
  const planBox = el('section', 'dv-ctxsec dv-planbox'); planBox.dataset.testid = 'desk-nifty-plan';
  planBox.setAttribute('aria-label', "Today's NIFTY plan");
  const ctxBox = el('div', 'dv-ctxbox'); ctxBox.append(ctxLine, watchSlot, planBox, ctxPanel, ctxWhy);
  // its home while the drawer shows something else: in the document (desk-watch.js finds its slot by id), never shown
  const ctxStore = el('div', 'dv-ctxstore'); ctxStore.hidden = true; ctxStore.appendChild(ctxBox);
  // The one-line states over the case card (template rule: an unavailable or stale state is one line, reason in words):
  // TEST data, Orchestrator down, positions unknown, option quotes unavailable, prices stale, the quiet opening window and
  // the alerts on no row. CRITICAL and URGENT alerts are the web shell's Alert box (T-1361 R1 "one alert place").
  const banners = el('div', 'dv-banners'); banners.setAttribute('role', 'status'); banners.dataset.testid = 'desk-notes';
  const looseBtn = el('button', 'dv-banner dv-loosebtn'); looseBtn.type = 'button'; looseBtn.hidden = true; looseBtn.dataset.testid = 'loose-alerts';
  looseBtn.addEventListener('click', () => openLooseDrawer());
  const alertWindowMs = () => (Number(data.monitor?.alerts_policy?.group_window_seconds || data.monitor?.config?.dedupe_seconds) || 300) * 1000;
  // the desk's unacknowledged CRITICAL groups as event identities for alerts-fx's one-line merge (T-888)
  const deskCriticalLines = () => (deskModel && Array.isArray(deskModel.critical) ? deskModel.critical : []).map(c => {
    const a = c.group.latest || {};
    return {id: String(c.group.id), ids: (c.group.ids || []).map(String), type: a.event_type, positionId: a.position_id ? String(a.position_id) : (c.row?.src?.position_id ? String(c.row.src.position_id) : ''),
      ideaId: a.idea_id ? String(a.idea_id) : '', at: Date.parse(a.event_at)};
  });
  // the alerts-fx lines merged into this CRITICAL group (same event): its Acknowledge acknowledges them too
  const mergedFx = g => {
    const FX = window.MIA_ALERT_FX;
    if (!FX || typeof FX.bannerLines !== 'function' || typeof FX.mergeAlertLines !== 'function') return [];
    const line = deskCriticalLines().filter(d => d.id === String(g.id));
    return FX.bannerLines().filter(f => (FX.mergeAlertLines([f], line, alertWindowMs()).byDesk.get(String(g.id)) || []).length);
  };
  // C list
  const desk = el('main', 'dv-desk');
  const listCol = el('section', 'dv-listcol'); listCol.setAttribute('aria-label', 'Desk list');
  const tabs = el('div', 'dv-tabs'); tabs.setAttribute('role', 'tablist');
  const phoneTabs = {};
  // T-1348: two phone tabs: your trades, and every idea section (To decide, waiting, Hard to exit, Held, Ended)
  for (const [id, label] of [['active', 'Trades'], ['ideas', 'Ideas']]) {
    const b = el('button', null, label); b.type = 'button'; b.addEventListener('click', () => { ui.phoneTab = id; render(true); }); phoneTabs[id] = b; tabs.appendChild(b);
  }
  const newPill = el('button', 'dv-newpill'); newPill.type = 'button'; newPill.hidden = true;
  newPill.addEventListener('click', () => { ui.hover = false; render(true); });
  const list = el('div', 'dv-list'); list.id = 'dv-list'; list.tabIndex = 0; list.setAttribute('role', 'listbox'); list.setAttribute('aria-label', 'Trades and ideas');
  const laneEls = new Map();
  for (const def of M.LANES) {
    const lane = el('section', 'dv-lane'); lane.dataset.lane = def.id;
    const head = el('div', 'dv-lanehead'); const ht = el('span', 'dv-lanetitle', def.title), hn = el('span', 'num', '0'); head.append(ht, hn);
    let fold = null;
    if (M.FOLDABLE_LANES.includes(def.id)) {   // T-606 / T-1348: a fold toggle (native button: click, Enter, Space) on every layout
      fold = el('button', 'dv-lanefold', '▾'); fold.type = 'button';
      fold.addEventListener('click', () => toggleFold(def.id));
      head.insertBefore(fold, ht);
    }
    const rows = el('div', 'dv-lanerows'); const empty = el('p', 'dv-lane-empty', def.empty); const more = el('button', 'dv-more'); more.type = 'button'; more.hidden = true;
    more.addEventListener('click', () => { ui.showAll = !ui.showAll; render(true); });
    // R-101 daily cap line (To decide only): "+N more today (cap reached)"; a click shows the capped rows, nothing else moves
    const capLine = el('button', 'dv-capline'); capLine.type = 'button'; capLine.hidden = true;
    capLine.addEventListener('click', () => { ui.capOpen = !ui.capOpen; render(true); });
    rows.id = `dv-lanerows-${def.id}`; if (fold) fold.setAttribute('aria-controls', rows.id);
    // owner 19 Oct: Ended's counts are a results line under the head (the head stays one line and never covers a row)
    const sumLine = def.id === 'done' ? el('p', 'dv-lanesum') : null;   // the ended ideas counted by how they ended
    // T-1401 (T-1394 section 3.4): Waiting for entry shows its head with the nearest idea and "all"; at 1366 that head is
    // the whole section (the rows open in place or from its KPI's drawer), wider screens show the nearest few
    if (def.id === 'entry') {
      const near = el('button', 'dv-lanenear'); near.type = 'button'; near.dataset.testid = 'waiting-nearest';
      near.addEventListener('click', () => { ui.entryAll = !ui.entryAll; render(true); });
      head.appendChild(near);
    }
    if (sumLine) { sumLine.hidden = true; sumLine.dataset.testid = 'ended-summary'; }
    lane.append(head, ...(sumLine ? [sumLine] : []), empty, rows, more, capLine); list.appendChild(lane);
    laneEls.set(def.id, {lane, head, ht, hn, fold, rows, empty, more, capLine, sumLine, nodes: new Map(), virtual: false, data: []});
  }
  // Flood mode (alert_stats.flood) and alerts that belong to no row: their list opens in the drawer from the one-line state
  const alertLine = el('div', 'dv-alertline'); alertLine.setAttribute('role', 'status');
  const listFoot = el('div', 'dv-listfoot');
  listFoot.append(...['j', 'k'].map(k => el('kbd', null, k)), document.createTextNode(' move · '), el('kbd', null, 'Enter'), document.createTextNode(' open · '),
    el('kbd', null, 'a'), document.createTextNode(' ack · '), el('kbd', null, 's'), document.createTextNode(' snooze · '), el('kbd', null, 'c'), document.createTextNode(' copy · '),
    el('kbd', null, 'f'), document.createTextNode(' chart · '), el('kbd', null, '?'), document.createTextNode(' keys · Approve is click-only'));
  // T-886 step 12 (spec 5): before the first /monitor answer the list shows five fixed skeleton rows (CLS 0)
  const skeleton = el('div', 'dv-skeleton'); skeleton.setAttribute('aria-label', 'Loading desk'); skeleton.setAttribute('role', 'status');
  for (let i = 0; i < 5; i += 1) skeleton.appendChild(el('div', 'dv-skeleton-row'));
  // T-1261 (owner 22 Oct): "No active alerts" when the shell's Alerts button opened the Desk and nothing is waiting
  const focusNote = el('p', 'dv-focusnote', 'No active alerts'); focusNote.hidden = true; focusNote.setAttribute('role', 'status'); focusNote.dataset.testid = 'focus-note';
  // T-1348 / T-1401 / T-1580: Expired (the ideas that ended today) sits in a footer under the list, folded by default; it
  // expands in place (the footer then scrolls inside, capped height)
  const listFooter = el('div', 'dv-listfooter'); listFooter.setAttribute('aria-label', 'Ideas that ended today');
  listCol.append(tabs, focusNote, newPill, skeleton, list, listFooter, listFoot);
  // T-1348 (owner 22 Oct 15:13: "we can increase the width of left section"): a drag handle on the list's right edge sets
  // the width (wide desk only; arrows step 20 px, double-click resets to the layout's list width); remembered per viewer
  const LISTW_PREF = 'mia-dv-listw';
  const grip = el('button', 'dv-listgrip'); grip.type = 'button'; grip.setAttribute('aria-label', 'Resize the list (drag, or arrow keys; double-click resets)'); grip.title = 'Drag to widen or narrow the list';
  const clampListW = w => { const lo = cssPx(root, '--dv-listw-min', 340); return Math.round(Math.max(lo, Math.min(w, Math.max(lo, window.innerWidth - cssPx(root, '--dv-case-min-w', 640))))); };
  function setListW(w, save) {
    if (w == null) root.style.removeProperty('--dv-listw'); else root.style.setProperty('--dv-listw', `${clampListW(w)}px`);
    if (save) { try { if (w == null) localStorage.removeItem(LISTW_PREF); else localStorage.setItem(LISTW_PREF, String(clampListW(w))); } catch { /* preference only */ } }
  }
  (() => { let v = null; try { v = Number(localStorage.getItem(LISTW_PREF)); } catch { v = null; } if (Number.isFinite(v) && v > 0) setListW(v, false); })();
  grip.addEventListener('pointerdown', ev => {
    ev.preventDefault(); grip.setPointerCapture(ev.pointerId);
    const left = listCol.getBoundingClientRect().left;
    const move = e => setListW(e.clientX - left, false);
    const up = e => { grip.removeEventListener('pointermove', move); grip.removeEventListener('pointerup', up); setListW(e.clientX - left, true); schedule(); };
    grip.addEventListener('pointermove', move); grip.addEventListener('pointerup', up);
  });
  grip.addEventListener('keydown', ev => {
    if (ev.key !== 'ArrowLeft' && ev.key !== 'ArrowRight') return;
    ev.preventDefault(); ev.stopPropagation();
    setListW(listCol.getBoundingClientRect().width + (ev.key === 'ArrowRight' ? 20 : -20), true); schedule();
  });
  grip.addEventListener('dblclick', () => { setListW(null, true); schedule(); });
  listCol.appendChild(grip);
  // D the case: the one-line states (first child, kept by renderCase), the case card and the card grid
  const caseCol = el('section', 'dv-case'); caseCol.setAttribute('aria-label', 'Case file'); caseCol.tabIndex = -1;
  // the case column's top line: the one-line states on the left, the Desk's tools on the right
  const caseTop = el('div', 'dv-casetop'); caseTop.append(banners, tools);
  caseCol.append(caseTop);
  desk.append(listCol, caseCol);
  // chart overlay (created on first open only)
  const overlay = el('div', 'dv-overlay'); overlay.hidden = true; overlay.setAttribute('role', 'dialog'); overlay.setAttribute('aria-label', 'Chart (reference only)');
  overlay.addEventListener('mousedown', ev => { if (ev.target === overlay) closeChart(); });
  // ? popover
  const pop = el('div', 'dv-pop'); pop.hidden = true; pop.setAttribute('role', 'dialog'); pop.setAttribute('aria-label', 'Help and settings');
  const reviewHost = el('section', 'dv-review'); reviewHost.hidden = true; reviewHost.setAttribute('aria-label', 'Review');
  const bootMask = el('div', 'dv-bootmask'); bootMask.setAttribute('role', 'status'); bootMask.setAttribute('aria-label', 'Loading desk');   // T-937
  bootMask.appendChild(el('p', 'dv-bootmask-text', 'Loading desk…'));
  for (let i = 0; i < 6; i += 1) bootMask.appendChild(el('div', 'dv-skeleton-row'));
  root.append(kpiHost, desk, reviewHost, bootMask, ctxStore);
  document.body.append(root, overlay, pop);
  // T-1401: the layout numbers of the one config (mia/config/ui/layout.json via /ui-layout.js), the KPI strip and the
  // drawer components. The breakpoint is the SCREEN's (the web shell's window), never the frame's own width.
  const screenW = () => { try { if (window.top !== window && window.top.innerWidth > 0) return window.top.innerWidth; } catch { /* another origin */ } return window.innerWidth; };
  Promise.all([import('/ui-layout.js'), import('/ui-kpi.js'), import('/ui-drawer.js'), import('/ui-core/breakpoint.js'), import('/ui-core/card-scroll.js')]).then(([lay, kpi, dr, bp, cs]) => {
    UI = {LAYOUT: lay.LAYOUT, h: dr.h, breakpointFor: bp.breakpointFor, gridCols: bp.gridCols, clipCard: cs.clipCard, isListCard: cs.isListCard, strip: null};
    drawer = dr.createDrawer(root);
    UI.strip = kpi.renderKpiStrip(kpiHost, [], {now: Date.now(), drawer, label: 'Desk key figures'});
    kpiHost.classList.add('dv-kpis');
    render(true);
  }).catch(e => { kpiHost.textContent = `Key figures not available: ${e && e.message ? e.message : 'the layout components did not load'}`; kpiHost.dataset.state = 'na'; });
  // T-1280 (live 22 Oct): a drawer never stays over the Desk once the trader works elsewhere: a click outside it closes it
  // (Esc and "Close · Esc" too); the controls that open a drawer toggle it themselves
  document.addEventListener('mousedown', ev => {
    if (drawer && drawer.openId && !drawer.element.contains(ev.target) && !(ev.target.closest && ev.target.closest('.ui-kpi, .dv-loosebtn'))) drawer.close();
  });
  // the shell's header Refresh (web /orchestrator page): re-read every source now (the shell shows when it was done)
  window.addEventListener('message', ev => {
    if (ev.origin !== location.origin || !ev.data || ev.data.mm !== 'shell-refresh') return;
    if (typeof POLL.refreshAll === 'function') POLL.refreshAll(); else POLL.refreshNow(URLS.monitor);
  });
  function showView(v) {
    ui.view = v === 'review' ? 'review' : 'desk';
    desk.hidden = ui.view === 'review';
    kpiHost.hidden = ui.view === 'review';
    if (drawer) drawer.close();
    layout(isPhone());
    reviewHost.hidden = ui.view !== 'review';
    setAttr(bDesk, 'aria-pressed', String(ui.view === 'desk')); setAttr(bReview, 'aria-pressed', String(ui.view === 'review'));
    // the tools line (Desk | Review first) stays on screen in Review, over the Review sections
    if (ui.view === 'review') { document.body.classList.remove('dv-case-open'); root.insertBefore(tools, reviewHost); window.MIA_DESK_REVIEW?.show?.(reviewHost, deskApi); }
    else { window.MIA_DESK_REVIEW?.hide?.(); render(true); }
    if (!pop.hidden) togglePop(false);
  }
  function layout(phone) {   // T-1401: the template on every screen wider than a phone; the breakpoint is the screen's
    const wide = !phone && ui.view !== 'review';
    cls(root, 'dv-3col', wide);
    if (UI) {
      const key = UI.breakpointFor(screenW(), UI.LAYOUT), b = UI.LAYOUT.bp[key] || {};
      setAttr(root, 'data-bp', key);
      if (b.list) root.style.setProperty('--list-w', `${b.list}px`);
      if (b.kpis) kpiHost.style.setProperty('--kpis', String(b.kpis));
    }
    listFoot.hidden = wide;
    // the Desk's tools: on the case column's top line; on a phone (the case opens over the list) at the top of the list
    if (ui.view !== 'desk') { /* Review: the tools line sits over the Review sections (showView) */ }
    else if (phone && tools.parentNode !== listCol) listCol.prepend(tools);
    else if (!phone && tools.parentNode !== caseTop && ui.view === 'desk') caseTop.appendChild(tools);
    placeLanes();
  }
  // T-1348: ONE list in LANES order on every layout; the folds work everywhere. Nodes move only when their place changes.
  function placeLanes() {
    const main = M.LANES.filter(l => !l.footer).map(l => l.id), foot = M.LANES.filter(l => l.footer).map(l => l.id);
    for (const [host, ids] of [[list, main], [listFooter, foot]]) {
      ids.forEach((id, i) => { const n = laneEls.get(id).lane; if (host.children[i] !== n) host.insertBefore(n, host.children[i] || null); });
    }
    for (const id of M.FOLDABLE_LANES) {
      const L = laneEls.get(id), folded = Boolean(ui.folds[id]);
      setAttr(L.lane, 'data-folded', folded ? '1' : '0');
      setAttr(L.fold, 'aria-expanded', String(!folded));
      setText(L.fold, folded ? '▸' : '▾');
      setAttr(L.fold, 'aria-label', `${folded ? 'Expand' : 'Collapse'} ${M.LANES.find(l => l.id === id).title}`);
      setAttr(L.fold, 'title', `${folded ? 'Show' : 'Hide'} this section (remembered on this browser)`);
    }
  }
  // the section display order for j / k and "g then 1-4" (desk-model.js laneOrder)
  const navOrder = () => M.laneOrder();
  function toggleFold(id, open) {
    ui.folds[id] = open === undefined ? !ui.folds[id] : !open;
    try { localStorage.setItem(FOLD_PREF, JSON.stringify(ui.folds)); } catch { /* preference only */ }
    render(true);
  }
  function glossary() {   // Teaching pattern 2: the full list lives here; each entry names its source
    const dl = el('dl', 'dv-gloss');
    M.GLOSSARY.forEach(([term, plain, product, source]) => { dl.append(el('dt', null, term), el('dd', null, `${plain} In MarketMind: ${product}`), el('dd', 'dv-src', `Source: ${source}`)); });
    return dl;
  }
  function buildPop() {
    const keys = el('div', 'dv-keys');
    [['j / ↓, k / ↑', 'next / previous row'], ['Enter', 'into the case file'], ['1 … 7', "bring that step's card into view (flash)"], ['Esc', 'clear the flash · back to the list · close the chart or a popover'],
      ['a', 'acknowledge the selected row\'s alert'], ['Shift+A', 'acknowledge all ACTION alerts (never CRITICAL)'], ['s', 'snooze the selected ACTION alert 15 min (never CRITICAL)'],
      ['c', 'copy the Kite symbol'], ['f', 'open the chart (reference only)'], ['g then 1-6', 'jump to a section: 1 My trades, 2 Ready to take, 3 Take with care, 4 Waiting for entry price, 5 Watch only, 6 Expired'], ['?', 'this sheet']]
      .forEach(([k, v]) => keys.append(el('kbd', null, k), el('span', null, v)));
    const settings = el('div');
    const oldTools = document.querySelector('.topbar-tools');   // alerts/day, density and Learn from the hidden #app
    settings.appendChild(el('p', 'dv-note', "Sound: one on / off button in the app's header (loudness = your system volume)."));
    if (oldTools) settings.appendChild(oldTools);
    pop.replaceChildren(el('h3', null, 'Keys (no key approves or rejects)'), keys, el('h3', null, 'Sound, alerts/day, density, Learn'), settings,
      el('h3', null, 'Learn mode'), btn(learnOn() ? 'Learn mode: ON (switch off)' : 'Learn mode: OFF (switch on)', 'dv-btn-small', () => { window.MIA_COACH?.setLearn?.(!learnOn()); ui.caseSig = null; render(true); buildPop(); }, 'Adds one explanation line per case-file step; never opens anything by itself'),
      el('h3', null, 'Tour'), btn('Take the tour (5 steps, non-modal)', 'dv-btn-small', () => { togglePop(false); window.MIA_DESK_TOUR?.start?.(); }, 'Replays the first-run tour. Skip ends it at any step; it never blocks a click.'),
      el('h3', null, 'Glossary'), glossary(),
      el('h3', null, 'Layout'), btn('Review', 'dv-btn-small', () => showView('review'), 'Session outcomes, closed-trade review, alert history + CSV, replay, TEST runs, paper ideas, scanner, markets, diagnostics, operations'),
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
    if (root.dataset.boot === 'hold') bootWait.add(name);   // T-937: a source subscribed at load is waited for once
    unsub[name] = POLL.subscribe(URLS[name], CADENCE[name], d => { data.at[name] = Date.now(); delete data.err[name]; onData(d); bootMark(name); schedule(); }, err => {
      bootMark(name);
      data.err[name] = err?.message || 'unavailable';
      if (name === 'monitor') { data.monitorError = err?.message || 'unavailable'; schedule(); }
      if (name === 'riskDay') { data.riskDay = null; schedule(); }
      if (name === 'watch') schedule();   // unknown is never the last good figure
      if (name === 'niftyCtx') { data.niftyCtxError = err || new Error('unavailable'); schedule(); }   // "context unavailable", never blank
      if (name === 'familyEvidence') { data.familyEvidence = {error: err?.message || 'unavailable'}; schedule(); }   // "Measured: unavailable", never the last good verdict
      if (name === 'testQueue' && !data.testQueue) { data.testQueueError = err?.message || 'unavailable'; schedule(); }   // not "loading" forever
    },LOADERS[name] ? {load: LOADERS[name]} : undefined);
  }
  const drop = name => { if (unsub[name]) { unsub[name](); delete unsub[name]; } };
  // owner 23 Oct: the data refresh counter and the sticky Hard-to-exit verdict per card (desk-model stickyVerdict)
  let monitorSeq = 0; const thinState = new Map();
  sub('monitor', d => { data.monitor = d; data.monitorError = null; tellShell(); monitorSeq += 1; (d?.active || []).forEach(r => { if (r && r.key != null && !r.closing) seen.set(String(r.key), r); }); });
  sub('riskDay', d => { data.riskDay = d; });
  sub('watch', d => { data.watch = d && typeof d === 'object' ? d : null; });
  sub('niftyCtx', d => { data.niftyCtx = d && typeof d === 'object' ? d : {}; data.niftyCtxError = null; data.niftyCtxAt = Date.now(); });
  sub('alertHistory', d => { data.alertHistory = Array.isArray(d?.items) ? d.items : []; });
  sub('familyEvidence', d => { data.familyEvidence = d && typeof d === 'object' ? d : {error: 'empty answer'}; });   // T-870 (10 min poll)
  sub('dayPolicy', d => { data.dayPolicy = d && typeof d === 'object' ? d : data.dayPolicy; });
  window.addEventListener('mia-day-policy', () => schedule());
  window.addEventListener('mia-alert-cap', () => schedule());
  sub('picks', d => { data.picks = d; });
  sub('observed', d => { data.observed = d; });
  sub('plan', d => { data.plan = d; });
  sub('session', d => { data.session = d; });
  sub('budget', d => { data.budget = d; });
  sub('ideas', d => { data.ideas = d?.items || []; });
  sub('config', d => { data.limits = {...(d?.risk_limits || {}), backtest_gate: d?.backtest_gate || null, staged: d?.parameters?.staged || null}; });   // T-1357: allow_override for held cards; T-1348: the staged entry window
  sub('history', d => { data.history = M.decidedEntriesToday(d?.items); });   // T-1510: the one rule, shared with the Charts list
  sub('testMode', d => { data.testMode = d; if (!F.testGate(d).available && ui.test) setTest(false); });   // 8 Oct: off in market hours
  // T-1401: the web shell's header shows when the Desk's data was read (its one Refresh control re-reads it)
  const tellShell = () => { try { if (window.parent !== window) window.parent.postMessage({mm: 'desk-refreshed', v: 1, at: Date.now()}, location.origin); } catch { /* the shell is another origin */ } };
  window.addEventListener('mia-alert-acks', () => schedule());
  window.addEventListener('mia-live-prices', () => schedule());   // 8 Oct: live position prices (desk-live-prices.js)
  // T-937: on the phone the boot hold also waits for the first answer of the sources the desk's neighbours draw into it
  // (alert-acks.js: acks and the alert cap, which decide the banner lines; desk-watch.js: the NIFTY bias chip). Same source keys, so the shared poller makes no extra request; the hour-long period never shortens
  // theirs (a source runs at its subscribers' shortest period) and these observers leave when the hold ends.
  if (isPhone()) {
    for (const [name, url] of [['acks', `${API}/alerts/acks`], ['alertCap', `${API}/ui-prefs/alert-cap`], ['watch', `${API}/desk/watch`]]) {
      bootWait.add(name);
      bootUnsub.push(POLL.subscribe(url, 3600000, () => bootMark(name), () => bootMark(name)));
    }
  }
  // T-586: push instead of waiting for the next poll. The page's ONE Orchestrator event stream (desk-poll.js events, shared
  // with trade-alarm.js) says WHAT changed; the affected sources re-read at once through the same polls (refreshNow: no
  // second fetch engine, no overlapping request), a burst coalesced into one re-read per source. 'resync' re-reads every
  // source once. The polls keep their cadence whatever the stream does, so a closed or failing stream only loses the speed-up.
  const PUSH_COALESCE_MS = 250;
  const pushStats = {changes: 0, resyncs: 0, refreshes: 0};
  if (POLL.events && typeof POLL.coalescer === 'function') {
    const extraUrls = {acks: `${API}/alerts/acks`};   // alert-acks.js's source (same key, so its poll is the one refreshed)
    const stale = POLL.coalescer(names => {
      for (const name of names) { const url = URLS[name] || extraUrls[name]; if (url) { pushStats.refreshes += 1; POLL.refreshNow(url, {unlessPaused: true}); } }
    }, PUSH_COALESCE_MS);
    POLL.events.on('change', e => { pushStats.changes += 1; stale.add(M.changeSources(e && e.data)); });
    POLL.events.on('resync', () => { pushStats.resyncs += 1; stale.cancel(); pushStats.refreshes += 1; POLL.refreshAll(); });
  }
  function setTest(on) {
    ui.test = Boolean(on && F.testGate(data.testMode).available);   // 8 Oct: never during the live session
    data.testQueueError = null;
    if (ui.test) sub('testQueue', d => { data.testQueue = filterTestQueue(d); data.testQueueError = null; }); else { drop('testQueue'); data.testQueue = null; }
    if (ui.selected && /^q:/.test(ui.selected)) ui.selected = null;
    schedule();
  }
  // FT-07: today's replay rows; with none today, the latest replay day with its date (rehearsal 9 Oct, desk-format.js)
  function filterTestQueue(d) { return F.testQueueRows(d, F.todayIst()); }

  // ── render ───────────────────────────────────────────────────────────────────────────────────────────────────────
  let raf = 0;
  function schedule() { if (!raf) raf = requestAnimationFrame(() => { raf = 0; render(false); }); }
  let deskModel = null;
  function srcBundle() {
    return {monitor: data.monitor, testQueue: data.testQueue, picks: data.picks, observed: data.observed, plan: data.plan, ideas: data.ideas,
      history: data.history, budget: data.budget, session: data.session, limits: data.limits || {}, outcomes: data.outcomes,
      riskDay: data.riskDay, seen, alertHistory: data.alertHistory, dayPolicy: data.dayPolicy, familyEvidence: data.familyEvidence,
      // 8 Oct 2026 (user decision): why a new idea did or did not chime (alerts-fx.js; '' before it loads)
      soundNote: item => { try { return window.MIA_ALERT_FX?.ideaSoundNote?.(item) || ''; } catch { return ''; } }};
  }
  function render(force) {
    const t0 = performance.now();
    const now = Date.now();
    const phone = isPhone();
    cls(document.body, 'desk-v2-phone', phone);
    layout(phone);
    deskModel = M.buildDesk(srcBundle(), {now, test: ui.test, isAcked, isSnoozed, showAll: ui.showAll,
      thinShown: (key, raw) => M.stickyVerdict(thinState, key, raw, monitorSeq),   // owner 23 Oct: sticky Hard to exit

      alertCap: alertCap(), capOpen: ui.capOpen, loading: !data.monitor && !data.monitorError,
      testLoading: Boolean(ui.test && !data.testQueue && !data.testQueueError), testError: ui.test ? data.testQueueError || null : null});
    if (!ui.selected || (!deskModel.byKey.has(ui.selected) && !lastRows.has(ui.selected))) {
      // the load-time choice waits for /monitor (or its failure), so a faster source never pre-empts the CRITICAL row
      if (!phone && (data.monitor || data.monitorError)) ui.selected = M.defaultSelection(deskModel);
    }
    const t1 = performance.now();
    renderTools();
    renderKpis(now);
    renderAlerts(now);
    renderContext(now);
    const t2 = performance.now();
    renderList(phone, force);
    const t3 = performance.now();
    renderCase(now, force);
    stats.parts = {model: t1 - t0, strip: t2 - t1, list: t3 - t2, case: performance.now() - t3};
    // session outcomes: after the close, or on demand while a closed trade is selected (its linked idea's excursion)
    const selKind = ui.selected ? rowOf(ui.selected)?.kind : null;
    if (deskModel.phase.id === 'closed' || selKind === 'closed') sub('outcomes', d => { data.outcomes = d; }); else drop('outcomes');
    reportDisplay();
    applyFocus();
    const ms = performance.now() - t0;
    stats.renders += 1; stats.lastRenderMs = ms; stats.maxRenderMs = Math.max(stats.maxRenderMs, ms);
    ui.firstRender = false;
    bootCheck(phone);   // T-937
  }
  const lastRows = new Map();   // key -> last row model (a selected row that left keeps its case file, greyed)
  const rowOf = key => (key ? deskModel.byKey.get(key) || lastRows.get(key) || null : null);

  // T-1401: the Desk's own tools line (Desk | Review, Live | TEST, the alert load, the backtest freshness, the advisory
  // entry count) and the tab title. Session, clock, indices, Kite, SHADOW, data age and open risk are the web shell's.
  function renderTools() {
    const monAt = data.at && data.at.monitor;
    pUpd.hidden = !monAt;
    if (monAt) { setText(pUpd, `Updated ${F.hhmm(monAt)}`); pUpd.title = `The Desk last read the monitor at ${F.hhmm(monAt)} IST`; }
    const sf = M.stripFacts(srcBundle(), Date.now(), deskModel.phase);
    // user 8 Oct 2026 (second risk opinion): entries vs the advisory limit, a plain fact from the Tracker day block (D-006:
    // nothing blocked); shown only when the advisory entry count is reached
    const disc = sf.discipline;
    setText(pDisc, disc.entries.text);
    pDisc.title = disc.entries.title;
    pDisc.dataset.tone = disc.entries.reached ? 'warn' : '';
    pDisc.hidden = !disc.entries.reached;
    // the alert load of the last window (alert_stats); green says nothing, amber / red name the load
    const s = data.monitor?.alert_stats;
    pLoad.dataset.tone = s ? (s.level === 'green' ? 'ok' : s.level === 'amber' ? 'warn' : 'bad') : '';
    setText(pLoad, s ? `Alerts ${String(s.level).toUpperCase()} ${s.current_window}/${s.window_minutes}m` : 'Alerts —');
    pLoad.title = s ? `Alert load: ${s.current_window} alerts in the last ${s.window_minutes} minutes (${s.level}); flood mode groups ACTION alerts by type above ${s.flood_threshold ?? '?'}` : 'Alert load not known yet';
    pLoad.hidden = !s || s.level === 'green';
    hide(pRO, !readOnly());
    const insDot = document.getElementById('dot-fyers'), insSt = document.getElementById('pstatus-fyers');
    const insTone = insDot ? (/dot-green/.test(insDot.className) ? 'ok' : /dot-red/.test(insDot.className) ? 'bad' : 'warn') : '';
    const ins = M.insightPill(insSt ? insSt.textContent : '', insTone, deskModel.phase);   // T-589: amber after the close reads 'market closed'
    pInsight.dataset.tone = ins.tone;
    setText(pInsight, ins.text);
    pInsight.title = ins.title || document.getElementById('provider-fyers')?.title || 'Insight market-data status from the last decision cycle';
    hide(pInsight, !insDot || ins.tone === 'ok' || ins.tone === '' || /NO DATA YET/i.test(ins.text));
    // T-978: the night backtest run did not finish (laptop asleep / failed): old results are never shown as current
    const bt = data.dayPolicy?.backtest_results;
    const btOld = Boolean(bt && bt.stale);
    pBt.hidden = !btOld;
    if (btOld) {
      const from = /^\d{4}-\d{2}-\d{2}$/.test(bt.covered_through || '') ? new Date(`${bt.covered_through}T00:00:00Z`).toLocaleDateString('en-IN', {timeZone: 'UTC', day: 'numeric', month: 'short'}) : null;
      setText(pBt, from ? `⚠ Backtest results from ${from} · not current` : '⚠ Backtest results unavailable');
      pBt.title = bt.message || pBt.textContent;
      setAttr(pBt, 'aria-label', pBt.title);
      pBt.dataset.tone = 'warn';
    }
    bTest.hidden = !data.testMode?.enabled;
    { const g = F.testGate(data.testMode); bTest.disabled = !g.available; bTest.title = g.available ? F.TEST_TITLE : g.reason; }
    setAttr(bLive, 'aria-pressed', String(!ui.test)); setAttr(bTest, 'aria-pressed', String(ui.test));
    setAttr(bDesk, 'aria-pressed', String(ui.view === 'desk')); setAttr(bReview, 'aria-pressed', String(ui.view === 'review'));
    // alerts-fx owns the "(!)" flash while a CRITICAL event flashes in a hidden tab; then only its base title is updated
    const t = M.composeTitle(deskModel.critical.length, window.MIA_ALERT_FX);   // T-612.3: every unacknowledged CRITICAL, any lane or none
    if (t.write && document.title !== t.title) document.title = t.title;
  }

  // T-1401 (T-1394 section 6.2): the KPI strip, six facts in priority order (the sixth one click away in the fifth's
  // drawer at 1366). Each comes from one field the Desk already reads, carries the age of that read and opens its basis,
  // and the list behind it, in the drawer. Open risk, index prices, session and Kite are the shell's Market panel.
  const lane = id => (deskModel && deskModel.lanes ? deskModel.lanes.find(l => l.id === id) : null) || {rows: [], total: 0};
  const readAt = name => data.at[name] || null;
  const rowButtons = (rows, empty, extra) => {
    if (!rows.length) return el('p', 'dv-note', empty);
    const ul = el('ul', 'dv-drawlist');
    rows.forEach(r => {
      const b = btn(`${r.name}${extra ? ` · ${extra(r)}` : r.chip ? ` · ${r.chip.text}` : ''}`, 'dv-btn-small dv-drawrow', () => { if (drawer) drawer.close(); select(r.key, {scroll: true}); }, 'Select this row');
      b.dataset.key = r.key;
      const li = el('li'); li.appendChild(b); ul.appendChild(li);
    });
    return ul;
  };
  const pct = v => (num(v) ? `${Math.abs(v) < 1 ? v.toFixed(2) : v.toFixed(1)}%` : '');
  function deskKpis(now) {
    const mon = !data.monitorError && data.monitor ? readAt('monitor') : null;
    const monReason = data.monitorError ? `Orchestrator not answering (${data.monitorError})` : '';
    const loading = !data.monitor && !data.monitorError;
    const act = lane('active'), dec = lane('decide'), ent = lane('entry'), done = lane('done');
    const atStop = act.rows.filter(r => r.chip?.text === 'STOP REACHED' || r.pastSl).length;
    const near = act.rows.filter(r => r.chip?.text === 'STOP NEAR').length;
    const newest = Math.max(0, ...dec.rows.map(r => r.sortAt || 0));
    const nearest = ent.rows[0] || null;
    const k = [];
    k.push({id: 'open', label: 'Open trades', loading, value: deskModel.trackerDown ? null : String(act.total), reason: deskModel.trackerDown ? 'Trade Tracker unavailable: positions UNKNOWN' : monReason,
      change: atStop ? `${atStop} at its stop` : near ? `${near} near stop` : '', state: atStop ? 'crit' : near ? 'act' : 'info',
      asOf: mon, staleAfterS: 60, source: 'GET /monitor active (Tracker positions)', help: 'Your open trades; red when one is at its stop',
      get detail() { return rowButtons(act.rows, 'No open trades.'); }});
    k.push({id: 'decide', label: 'Ready to take', loading, value: String(dec.total), unit: dec.total === 1 ? 'idea' : 'ideas', reason: monReason,
      change: newest ? `newest ${hhmm(new Date(newest).toISOString())}` : '', state: dec.total ? 'dec' : 'info',
      asOf: mon, staleAfterS: 60, source: 'GET /monitor queue: entry reached, tracked ideas waiting for your buy', help: 'Ideas whose entry is reached and the ideas you track that wait for your buy',
      get detail() { return dayDetail(dec.rows); }});
    k.push({id: 'waiting', label: 'Waiting for entry price', loading, value: String(ent.total), reason: monReason,
      change: nearest && num(nearest.distPct) ? `nearest ${pct(nearest.distPct)}` : '', state: 'info',
      asOf: mon, staleAfterS: 60, source: 'GET /monitor watch: ideas waiting for their entry, nearest first', help: 'Ideas still waiting for their trigger or entry price',
      get detail() { return rowButtons(ent.rows, 'No idea is waiting for its entry.', r => r.dist || r.chip?.text || ''); }});
    const pat = data.riskDay?.pattern || null, streak = (Array.isArray(pat?.checks) ? pat.checks : []).find(c => c && c.name === 'loss_streak') || null;
    const loss = M.lossPatternBanner(pat, now);
    const lossN = num(pat?.facts?.losses_in_a_row) ? pat.facts.losses_in_a_row : num(streak?.value) ? streak.value : null;
    k.push({id: 'losses', label: 'Losses in a row', loading: !readAt('riskDay') && !data.err.riskDay, value: lossN === null ? null : String(lossN),
      reason: !data.riskDay ? 'risk-day not readable' : pat?.status === 'UNKNOWN' ? 'your trades today could not be read' : pat?.enabled === false ? 'loss warnings are off' : 'not in the risk-day answer',
      change: num(streak?.limit) ? `warns at ${streak.limit}` : '', state: loss && loss.state === 'WARN' ? 'act' : 'info',
      asOf: readAt('riskDay'), staleAfterS: 120, source: 'GET /risk-day pattern.facts.losses_in_a_row (your preference, advisory)', help: 'Losing trades in a row today; advisory only, nothing is blocked',
      get detail() { return lossDetail(loss); }});
    const b = data.watch?.bias || null;
    const side = b && b.state !== 'UNAVAILABLE' && b.side ? ({CALLS: 'Calls', PUTS: 'Puts', NONE: 'None'}[b.side] || words(b.side)) : null;
    const watchAt = readAt('watch');
    k.push({id: 'nifty', label: 'NIFTY side', loading: !readAt('watch') && !data.err.watch, value: side, reason: b ? (b.reason || 'NIFTY bias unavailable') : 'GET /desk/watch not readable',
      change: b && b.since_ist ? `since ${b.since_ist}` : '', state: b && b.state === 'STALE' ? 'act' : 'info',
      asOf: watchAt && b && num(b.age_seconds) ? watchAt - b.age_seconds * 1000 : watchAt, staleAfterS: 600,
      source: 'GET /desk/watch bias (NIFTY context, closed 5-minute bars): context, not a price and not a signal', help: 'Which side the NIFTY context favours; context only',
      get detail() { ui.ctxOpen = true; ui.ctxSig = null; renderContext(Date.now(), true); return ctxBox; }});
    const closed = deskModel.closedRows ? deskModel.closedRows.length : 0;
    k.push({id: 'done', label: 'Expired', loading, value: String(closed + done.total), reason: monReason,
      change: `${closed} exit${closed === 1 ? '' : 's'} · ${done.total} ended`, state: 'info',
      asOf: mon, staleAfterS: 120, source: 'closed trades today (Tracker) + ideas that ended today', help: 'Your exits today and the ideas that ended',
      get detail() { return doneDetail(done); }});
    return k;
  }
  let kpiSig = '';
  function renderKpis(now) {
    if (!UI || !UI.strip || ui.view !== 'desk') return;
    const list = deskKpis(now);
    // the strip is redrawn only when a text or an age changes; a focused KPI keeps the focus
    const sig = JSON.stringify(list.map(x => [x.id, x.value, x.unit, x.change, x.state, x.reason, x.loading, x.asOf ? Math.floor((now - x.asOf) / 60000) : null]));
    if (sig === kpiSig) return;
    kpiSig = sig;
    const focused = document.activeElement && kpiHost.contains(document.activeElement) ? document.activeElement.dataset.kpi : null;
    UI.strip.update(list, now);
    if (focused) kpiHost.querySelector(`[data-kpi="${focused}"]`)?.focus({preventScroll: true});
  }
  // the Decide now drawer: the ideas, then what reached you today (alerted, failed a gate, duplicates, held back), the
  // entries kept for review and the INFO alerts (desk-model.js dayLine; GET /monitor `silenced`)
  function dayDetail(rows) {
    const d = M.dayLine(deskModel, data.monitor);
    const box = el('div', 'dv-daydetail');
    const s = data.monitor?.alert_stats;
    box.append(rowButtons(rows, 'Nothing to decide now.'), el('h3', null, 'Today'), el('p', 'dv-notice', d.text));
    if (s) box.appendChild(el('p', 'dv-notice', `Alert load: ${s.current_window} alerts in the last ${s.window_minutes} min (${String(s.level).toUpperCase()})`));
    d.details.forEach(l => box.appendChild(el('p', 'dv-notice', l.text)));
    if (d.details.length) box.appendChild(el('p', 'dv-notice-why', d.details[0].why));
    if (d.kept.rows.length) {
      const kept = el('div', 'dv-kept');
      kept.appendChild(el('div', 'dv-kept-head', `Kept for review (not sent to you): ${d.kept.rows.length}${d.kept.more ? ` newest of ${d.kept.rows.length + d.kept.more}` : ''}`));
      d.kept.rows.forEach(r => kept.appendChild(el('div', 'dv-kept-row', r.text)));
      box.appendChild(kept);
    }
    const info = el('p', 'dv-notice', d.info ? `${d.info} ` : 'No info alerts today. ');
    info.appendChild(btn('Alert history', 'dv-btn-small', () => { if (drawer) drawer.close(); showView('review'); window.MIA_DESK_REVIEW?.open?.('alerts'); }, 'Review → Alert history: every alert today'));
    box.append(info, el('p', 'dv-notice', "Today's plan, picks and observed signals: Review › Watching. Earlier days: Review › Results by day."));
    return box;
  }
  // T-1320 / T-1321 (owner 22 Oct 2026): the advisory loss warning from the risk-day read; it never blocks (D-006)
  function lossDetail(loss) {
    const box = el('div', 'dv-lossdetail'); box.dataset.testid = 'loss-warning';
    if (!loss) { box.append(el('p', 'dv-notice', 'No loss warning today.'), el('p', 'dv-advisory', M.ADVISORY_TEXT)); return box; }
    box.dataset.state = loss.state;
    box.append(el('p', 'dv-notice', `⚠ ${loss.head || (loss.state === 'WARN' ? 'Loss warning' : 'Loss check unknown')}: ${loss.text}`), el('p', 'dv-advisory', loss.advisory));
    box.title = loss.tip;
    return box;
  }
  function doneDetail(done) {
    const box = el('div', 'dv-donedetail');
    box.append(el('p', 'dv-notice', done.summary || 'No idea has ended today.'), rowButtons(done.rows, 'No idea has ended today.'),
      btn('Your closed trades (Review)', 'dv-btn-small', () => { if (drawer) drawer.close(); showView('review'); window.MIA_DESK_REVIEW?.open?.('closed'); }, 'Review › Your closed trades: what happened and what to learn'));
    return box;
  }
  function openLooseDrawer() {
    if (!drawer) return;
    renderAlertLine();
    drawer.open({id: 'loose', title: looseBtn.textContent, body: alertLine});
  }

  // T-409 / U1: the NIFTY market-context line and its details (built only while the NIFTY side drawer is open, and only
  // when the content changed). Labels are shown as the server sends them; nothing here approves or sounds.
  function renderContext(now, opening) {
    const card = M.niftyContextCard(data.niftyCtx, {now, receivedAt: data.niftyCtxAt, error: data.niftyCtxError, phase: deskModel.phase});
    ui.ctxCard = card;
    if (!opening && ctxBox.parentNode !== ctxStore && !(drawer && drawer.element.contains(ctxBox))) ctxStore.appendChild(ctxBox);   // the drawer closed
    if (ui.ctxOpen && !opening && ctxBox.parentNode === ctxStore) { ui.ctxOpen = false; ui.ctxSig = null; }
    setText(ctxText, card.line);
    setAttr(ctxLine, 'title', `${card.line}${card.detail ? ` · ${card.detail}` : ''} (read-only; context, not a signal)`);
    setAttr(ctxLine, 'data-state', card.state);
    setAttr(ctxLine, 'data-tone', card.notice ? 'warn' : card.tone);
    setText(ctxAge, card.age ? (card.age.closed ? card.age.text : `${card.age.text} old${card.age.stale ? ' · STALE' : ''}`) : '');   // T-589: 'closed · last 15:29'
    setAttr(ctxAge, 'data-tone', card.age && card.age.stale ? 'warn' : '');
    setText(ctxWhy, card.why);
    if (!ui.ctxOpen) return;
    renderSessionPlan(now);
    const sig = JSON.stringify([card.state, card.detail, card.notice, card.sections]);
    if (sig === ui.ctxSig) return;
    ui.ctxSig = sig;
    const parts = [];
    if (card.notice) parts.push(el('p', 'dv-ctxnotice', card.notice.text));
    if (card.detail) parts.push(el('p', 'dv-ctxdetail', card.detail));
    const grid = el('div', 'dv-ctxgrid');
    for (const s of card.sections) {
      const box = el('div', 'dv-ctxsec'); box.dataset.section = s.id;
      const h = el('h4', null, s.title); if (s.tone) h.dataset.tone = s.tone;
      const dl = el('dl', 'dv-ctxkv');
      for (const [k, v, tone, labelTag] of s.rows) {
        const dd = el('dd'); if (tone) dd.dataset.tone = tone;
        if (labelTag) { dd.append(tag(labelTag, labelTag === 'AGREES' ? 'info' : labelTag === 'DISAGREES' ? 'act' : 'mute'), document.createTextNode(` ${v.slice(labelTag.length).replace(/^:\s*/, '')}`)); }
        else dd.textContent = v;
        dl.append(el('dt', null, k), dd);
      }
      box.append(h, dl, ...(s.notes || []).map(n => el('p', 'dv-ctxnote', n)));
      grid.appendChild(box);
    }
    parts.push(grid, el('p', 'dv-ctxnote', 'Read-only context from GET /api/orchestrator/nifty-context. Single live source: Kite. Nothing here places an order, raises an alert or changes an idea.'));
    ctxPanel.replaceChildren(...parts);
  }

  // T-1448: the session plan in the NIFTY side drawer. Words only from the service (status, close time); the bias age is
  // shown in minute steps and only when the service marks the bias stale (T-1445: no ticking timer).
  function sessionPlanRows(sp, now) {
    const lv = n => (num(n) ? Number(n).toLocaleString('en-IN', {maximumFractionDigits: 2}) : null);
    const b = sp && sp.bias || null;
    const mins = b && b.stale && b.as_of && Number.isFinite(Date.parse(b.as_of)) ? Math.max(0, Math.floor((now - Date.parse(b.as_of)) / 60000)) : null;
    const staleText = b && b.stale ? (mins === null ? 'STALE' : `STALE · ${mins < 60 ? `${mins} min` : `${Math.floor(mins / 60)} h`}`) : '';
    const rows = [['Bias', b ? `${b.value || 'UNAVAILABLE'}${b.as_of ? ` · as of ${hhmm(b.as_of)}` : ''}${staleText ? ` · ${staleText}` : ''}` : 'UNAVAILABLE', b && b.stale ? 'warn' : '']];
    const t = sp && sp.today;
    if (!t) return {rows: [...rows, ['Plan', `UNAVAILABLE (${(sp && sp.reason) || 'the premarket plan has no session plan'})`, 'mute']], status: 'UNAVAILABLE'};
    const status = t.status === 'LAPSED' ? `window closed ${t.window_closes_ist || t.lapsed_at_ist || 'UNAVAILABLE'}`
      : t.status === 'PENDING' ? (t.window_closes_ist ? `window open until ${t.window_closes_ist}` : 'window open') : words(String(t.status || ''));
    const l = t.levels || {};
    rows.push(['Set', t.set_at_ist ? `${t.set_at_ist} IST` : 'UNAVAILABLE (set time not recorded)', ''],
      ['Status', status, t.status === 'LAPSED' ? 'mute' : 'info'],
      ['Bullish above', `${lv(l.bullish_above) || 'UNAVAILABLE'}${(l.upside || []).length ? ` → ${l.upside.map(lv).join(' → ')}` : ''}`, ''],
      ['Bearish below', `${lv(l.bearish_below) || 'UNAVAILABLE'}${(l.downside || []).length ? ` → ${l.downside.map(lv).join(' → ')}` : ''}`, '']);
    for (const side of ['CE', 'PE']) {
      const c = t.contracts && t.contracts[side], why = t.contract_reasons && t.contract_reasons[side];
      if (c || why) rows.push([`${side} to watch`, c ? `${c.label}${c.lot_size ? ` (lot ${c.lot_size})` : ''}` : why, c ? '' : 'mute']);
    }
    return {rows, status};
  }
  function renderSessionPlan(now) {
    const sp = data.plan && data.plan.session_plan || null;
    const view = sessionPlanRows(sp, now);
    const hist = (sp && sp.history) || [];
    const sig = JSON.stringify([view.rows, hist.map(h => [h.session, h.status, h.levels])]);
    if (sig === ui.planSig) return;
    ui.planSig = sig;
    const dl = el('dl', 'dv-ctxkv');
    for (const [k, v, tone] of view.rows) {
      const dd = el('dd', null, v); if (tone) dd.dataset.tone = tone;
      if (k === 'Status') dd.dataset.testid = 'desk-nifty-plan-status';
      if (k === 'Set') dd.dataset.testid = 'desk-nifty-plan-set';
      dl.append(el('dt', null, k), dd);
    }
    const parts = [el('h4', null, "Today's NIFTY plan"), dl];
    const list = el('ul', 'dv-ctxnote dv-planhist'); list.dataset.testid = 'desk-nifty-plan-history';
    for (const h of hist) {
      const l = h.levels || {};
      list.appendChild(el('li', null, `${h.session} · set ${h.set_at_ist || '?'} · above ${num(l.bullish_above) ? Number(l.bullish_above).toLocaleString('en-IN', {maximumFractionDigits: 2}) : 'UNAVAILABLE'}`
        + ` · below ${num(l.bearish_below) ? Number(l.bearish_below).toLocaleString('en-IN', {maximumFractionDigits: 2}) : 'UNAVAILABLE'}`
        + ` · ${h.status === 'LAPSED' ? `closed ${h.window_closes_ist || h.lapsed_at_ist || ''}`.trim() : words(String(h.status || ''))}`));
    }
    parts.push(el('h4', null, 'Last sessions'), hist.length ? list : el('p', 'dv-ctxnote', 'No earlier NIFTY plans recorded.'),
      el('p', 'dv-ctxnote', 'The 09:30 plan from the opening range; context, not a signal. Nothing here places an order.'));
    planBox.replaceChildren(...parts);
  }

  // B state lines: TEST data, data health, the quiet opening window (one line each, the full sentence as the title)
  const bannerNodes = new Map();
  function bannerLine(key, cls, build) {
    let n = bannerNodes.get(key);
    if (!n) { n = el('div', `dv-banner ${cls}`); bannerNodes.set(key, n); n.dataset.key = key; }
    n.className = `dv-banner ${cls}`;
    build(n);
    return n;
  }
  // T-1401: the Desk's own state lines (TEST data, data health) and the alerts on no row; CRITICAL, URGENT and the entry
  // alarm are the web shell's Alert box (T-1361 R1 "one alert place"); the loss warning is the Losses in a row KPI.
  function renderAlerts(now) {
    renderBanners(now);
    renderAlertLine();
  }
  function renderBanners(now) {
    const want = [];
    if (ui.test) want.push(bannerLine('test', 'is-test', n => setText(n, `TEST DATA · ${data.testMode?.label || 'replay'} (${(data.testMode?.replay?.default_sessions || []).join(', ')}) · never forwarded, never approvable · your live trades stay on top · press Live to return`)));
    // T-886 spec 3: "Orchestrator DOWN · rows as of 11:29 · retrying"; the full sentence (with the reason) is the title
    if (data.monitorError) want.push(bannerLine('mon', 'is-bad', n => { setText(n, `Orchestrator DOWN · rows as of ${data.monitor?.as_of ? hhmm(data.monitor.as_of) : 'UNKNOWN'} · retrying`); n.title = `Orchestrator not answering (${data.monitorError}); retrying. Rows are the last known${data.monitor?.as_of ? ` (${hhmm(data.monitor.as_of)})` : ''}; nothing is inferred.`; }));
    else if (deskModel.trackerDown) want.push(bannerLine('tracker', 'is-warn', n => setText(n, `Positions UNKNOWN since ${hhmm(data.monitor?.as_of)}: Trade Tracker unavailable (${data.monitor?.active_reason || 'no reason given'}).`)));
    // T-826: one banner for the shared cause instead of a BLOCKED chip on every option idea
    const qf = data.monitor?.quote_feed;
    if (!data.monitorError && qf && qf.state === 'UNAVAILABLE') want.push(bannerLine('quotes', 'is-bad', n => setText(n, `Option quotes unavailable: ${qf.detail}. Option ideas cannot pass the liquidity checks (shown NO QUOTE) until Kite answers again; nothing is approved or ordered.`)));
    const sf = M.stripFacts(srcBundle(), now);
    // T-886 spec 3: "⏸ Prices STALE 47 min (limit 2 min) · stop/target alerts paused"; the full sentence is the title
    const ageTxt = s => (num(s) ? (V ? V.fmtAge(s) : `${Math.round(s)}s`) : '?');
    if (sf.anyStale && ['live', 'last', 'opening'].includes(deskModel.phase.id)) want.push(bannerLine('stale', 'is-warn', n => { setText(n, `⏸ Prices STALE ${ageTxt(sf.kiteAge)} (limit ${ageTxt(sf.staleLimit)}) · stop/target alerts paused`); n.title = `Prices ${Math.round(sf.kiteAge)} s old (limit ${sf.staleLimit ?? '?'} s): stops and targets are not watched; stop/target alerts are paused until quotes are fresh.`; }));
    if (deskModel.phase.id === 'opening') want.push(bannerLine('quiet', 'is-info', n => setText(n, `${deskModel.phase.label}: new ideas are collected silently; CRITICAL on your trades still interrupts.`)));
    const keep = new Set(want);
    bannerNodes.forEach((n, k) => { if (!keep.has(n)) { n.remove(); bannerNodes.delete(k); } });
    want.push(looseBtn);
    want.forEach((n, i) => { if (banners.children[i] !== n) banners.insertBefore(n, banners.children[i] || null); });
  }

  // C list: lanes, fixed 64 px rows (T-531: name, sub, levels) patched in place, hover freeze with an "N new" pill, virtualisation above 60 rows
  list.addEventListener('mouseenter', () => { ui.hover = true; });
  list.addEventListener('mouseleave', () => { ui.hover = false; schedule(); });
  list.addEventListener('scroll', () => { if ([...laneEls.values()].some(l => l.virtual)) schedule(); else { for (const id of ['decide', 'care', 'entry', 'watch', 'done']) { const L = laneEls.get(id); if (L && L.below) belowLine(L, L.data || []); } } }, {passive: true});
  // T-1359: the one glossary (day-policy `glossary`, else desk-model's local copy) and its '?' mark: the one-line meaning as
  // the title, and a click shows it in place (no new floating box)
  const plainGlossary = () => (data.dayPolicy && typeof data.dayPolicy.glossary === 'object' ? data.dayPolicy.glossary : null);
  function qmark(term) {
    const text = M.glossaryText(term, plainGlossary());
    if (!text) return null;
    const b = el('button', 'dv-qmark', '?'); b.type = 'button'; b.title = text; b.setAttribute('aria-label', `What is ${term}? ${text}`); b.dataset.term = term;
    b.addEventListener('click', ev => { ev.stopPropagation(); const open = b.dataset.open === '1'; b.dataset.open = open ? '' : '1'; b.textContent = open ? '?' : `? ${text}`; });
    return b;
  }
  // T-1348 (owner 22 Oct ~15:00: "keep only relevant details"): ONE card format in every section, four lines in a fixed-height
  // card (owner 15:13: "cards of enough size to show the details properly"; fixed height, so polls never move it). Line 1:
  // the contract (full width). Line 2: the live price with its age and source (the underlying spot on a watch row) and
  // the distance to the entry or trigger. Line 3: E / SL / T1 with R:R on the right (SL = MIA's stop; the owner's GTT as "your GTT", T-1311); a
  // held card shows its backtest numbers there (T-1357). Line 4: the side (BUY PE · bearish) and the chips.
  function rowNode(row) {
    const n = el('button', 'dv-row'); n.type = 'button'; n.setAttribute('role', 'option'); n.dataset.key = row.key; n.tabIndex = -1;
    if (row.kind === 'position' && row.positionId) n.dataset.pos = row.positionId;   // audit 9 Oct: alerts-fx flashes held-position rows
    const g = el('span', 'dv-g'), main = el('span', 'dv-rmain'), name = el('span', 'dv-rname'), sideL = el('span', 'dv-rsidel'), subl = el('span', 'dv-rsub');
    const dist = el('span', 'dv-rdist num'); dist.dataset.testid = 'row-dist';
    const lvl = el('span', 'dv-rlvl num'), metric = el('span', 'dv-rmetric'), chips = el('span', 'dv-tags');
    // T-1322: when the entry failed reward:risk, the red weak-entry chip ("Weak R:R 1.40") leads the chip line
    const subLine = el('span', 'dv-rsubline'), chipRow = el('span', 'dv-rchips'), weak = el('span', 'dv-tag t-crit dv-weakchip'); weak.hidden = true; weak.dataset.testid = 'weak-entry';
    subLine.append(subl, dist);
    // T-1359: the four plain answers as coloured dots (green fine, amber careful, red against you, grey unknown)
    const dots = el('span', 'dv-pdots'); dots.hidden = true; dots.dataset.testid = 'plain-dots';
    chipRow.append(dots, sideL, weak, chips);
    main.append(name, subLine); n.append(g, main, metric, lvl, chipRow);
    n.addEventListener('click', () => select(row.key, {focus: false}));
    n.addEventListener('dblclick', () => select(row.key, {focus: true}));
    return {n, g, name, sideL, subl, dist, lvl, metric, chips, weak, dots, sig: null};
  }
  const CHIP_TONE = f => (f === M.PAST_SL ? 'crit' : f === 'CHASE' || /EXIT|EXPIRES/.test(f) ? 'act' : 'info');
  function paintRow(entry, row) {
    const weak = row.kind === 'idea' || row.kind === 'position' ? M.weakEntryOf(row.src) : null;
    // T-1580: a held card sits in Take with care among the cards you can take, so it shows its levels like them; the chip
    // says the backtest loses, its figures are the tooltip and the case file's Backtest gate line
    const line2 = row.line2 || row.sub, line3 = row.lvl || row.holdLine || '';
    const plain = row.kind === 'idea' ? M.plainOf(row.src, plainGlossary()) : null;
    const sig = JSON.stringify([row.name, row.side, line2, row.sub, row.dist, line3, row.metric, row.metricTone, row.chip, row.tier, row.flags, row.dim, row.test, row.snoozed, row.capped, ui.selected === row.key, weak && weak.text, plain && plain.answers.map(a => [a.colour, a.text])]);
    if (entry.sig === sig) return;
    entry.sig = sig;
    hide(entry.weak, !weak);
    setText(entry.weak, weak ? weak.short : ''); setAttr(entry.weak, 'title', weak ? weak.tip : '');   // the row is narrow: the short form, full text in the title
    const glyph = row.tier === 'acked' ? 'acked' : row.tier || 'none';
    // every write is guarded: a changed age label rewrites that text only, nothing else in the row
    setAttr(entry.g, 'class', `dv-g g-${glyph}`);
    setAttr(entry.g, 'title', row.tier === 'acked' ? 'alert acknowledged' : row.tier ? `${row.tier} tier` : 'no alert');
    setText(entry.name, row.name); setAttr(entry.name, 'title', row.name);
    setText(entry.sideL, row.side || ''); hide(entry.sideL, !row.side);
    hide(entry.dots, !plain || !plain.answers.length);
    if (plain) {
      entry.dots.replaceChildren(...plain.answers.map(a => { const d = el('i', 'dv-pdot'); d.dataset.tone = a.tone; d.dataset.q = a.id; return d; }));
      entry.dots.title = plain.answers.map(a => `${a.question} ${a.text}`).join('\n');
      entry.dots.setAttribute('aria-label', plain.answers.map(a => `${a.question} ${a.colour.toLowerCase()}: ${a.text}`).join('. '));
    }
    setText(entry.subl, line2); setAttr(entry.subl, 'title', row.sub || line2);
    setText(entry.dist, row.dist || ''); hide(entry.dist, !row.dist);
    setAttr(entry.dist, 'data-tone', row.pastSl ? 'crit' : typeof row.distPct === 'number' && row.distPct <= 0.5 ? 'near' : '');
    setText(entry.lvl, line3); setAttr(entry.lvl, 'title', row.holdLine ? `Backtest: ${row.holdLine}${row.lvl ? ` · ${row.lvl} (${M.unitOf(row)})` : ''}` : row.lvl ? `${row.lvl} (${M.unitOf(row)})` : '');   // T-603: the unit is named
    setText(entry.metric, row.metric); setAttr(entry.metric, 'data-tone', row.metricTone || '');
    const chips = [...(row.flags || []).map(f => [f, CHIP_TONE(f)]), ...(row.chip ? [[row.chip.text, row.chip.tone]] : []),
      ...(row.snoozed ? [['SNOOZED', 'mute']] : []), ...(row.capped ? [['CAPPED', 'mute']] : [])].slice(0, 2);
    // audit 9 Oct: two flags (e.g. CHASE + EXPIRES TODAY) used to cut the row's own status chip (BLOCKED / HELD / DECIDE)
    if (row.chip && !chips.some(([t]) => t === row.chip.text)) chips[chips.length - 1] = [row.chip.text, row.chip.tone];
    const chipSig = JSON.stringify(chips);
    if (entry.chipSig !== chipSig) { entry.chipSig = chipSig; entry.chips.replaceChildren(...chips.map(([t, tone]) => tag(t, tone))); }
    cls(entry.n, 'is-dim', row.dim);
    cls(entry.n, 'is-test', row.test);
    cls(entry.n, 'is-capped', row.capped);
    cls(entry.n, 'is-pastsl', Boolean(row.pastSl));
    setAttr(entry.n, 'aria-selected', String(ui.selected === row.key));
    setAttr(entry.n, 'aria-label', `${row.name}${row.side ? ` · ${row.side}` : ''}. ${row.chip ? row.chip.text : ''}${row.pastSl ? `. ${M.PAST_SL}` : ''}${weak ? `. ${weak.text}` : ''}`);
  }
  const phoneLaneTab = id => (id === 'active' ? 'active' : 'ideas');
  function renderList(phone, force) {
    hide(skeleton, Boolean(data.monitor || data.monitorError));
    cls(root, 'is-down', Boolean(data.monitorError));   // T-886 spec 5: Orchestrator down: rows greyed (the alert bar says why)
    const laneCount = {active: 0, ideas: 0};
    let deferred = 0;
    const frozen = ui.hover && !force && !ui.firstRender;
    for (const lane of deskModel.lanes) {
      const L = laneEls.get(lane.id);
      laneCount[phoneLaneTab(lane.id)] += lane.total;
      setAttr(L.lane, 'data-phone-hidden', phone && phoneLaneTab(lane.id) !== ui.phoneTab ? '1' : '0');
      hide(L.lane, Boolean(lane.hideLane));   // T-1348: "Tracked · waiting for your buy" only while it has rows
      let rows = lane.rows;
      if (lane.id === 'entry') {   // T-1401: the head names the nearest; at 1366 the rows open on "all", wider the nearest few show
        const shown = phone || ui.entryAll ? rows.length : Math.min(rows.length, root.dataset.bp === '1366' || !root.dataset.bp ? 0 : 3);
        const first = rows[0];
        const nearBtn = L.head.querySelector('.dv-lanenear');
        setText(nearBtn, !rows.length ? '' : `${first && first.dist ? `nearest ${first.name.split(' ')[0]} ${first.dist}` : ''}${shown < rows.length ? ` · all (${rows.length}) ▸` : ui.entryAll ? ' · fewer ▴' : ''}`);
        hide(nearBtn, !rows.length || (phone && !first?.dist));
        setAttr(nearBtn, 'aria-expanded', String(shown === rows.length));
        rows = rows.slice(0, shown);
      }
      // T-1401: a folded footer section is one short word group on the footer line; its full title (newest time) is the tooltip
      const short = lane.footer && L.lane.dataset.folded === '1' ? {done: 'Expired'}[lane.id] : null;
      setText(L.ht, short || lane.title || '');   // TEST: the replay day shown (rehearsal 9 Oct)
      setAttr(L.ht, 'title', lane.title || '');
      if (L.sumLine) { setText(L.sumLine, lane.summary || ''); hide(L.sumLine, !lane.summary); }
      // T-606: a folded right-column section still says how many of its rows carry an open CRITICAL / ACTION alert
      const foldedAlerts = L.lane.dataset.folded === '1' ? lane.rows.filter(r => (r.alerts || []).some(g => !isAcked(g) && (g.tier === 'critical' || g.tier === 'action'))).length : 0;
      setText(L.hn, String(lane.total) + (lane.historyCapped ? ' · newest 200 shown' : '')   // T-459
        + (foldedAlerts ? ` · ${foldedAlerts} alert${foldedAlerts === 1 ? '' : 's'}` : ''));
      hide(L.empty, lane.rows.length > 0);
      setText(L.empty, lane.empty);
      setAttr(L.empty, 'data-tone', lane.id === 'active' && deskModel.trackerDown ? 'bad' : '');
      const moreText = lane.more ? `+${lane.more} more (older)` : lane.id === 'decide' && ui.showAll ? 'Show fewer' : '';
      hide(L.more, !moreText); setText(L.more, moreText);
      const capText = lane.capped ? (ui.capOpen ? `Hide the ${lane.capped} capped idea${lane.capped === 1 ? '' : 's'} (cap ${alertCap()} reached)` : `+${lane.capped} more today (cap reached)`) : '';
      hide(L.capLine, !capText); setText(L.capLine, capText);
      if (capText) L.capLine.title = `Your daily cap of ${alertCap()} new-idea alerts (Alerts/day in the ? menu, saved for every device) is reached: later ideas fold here and stay in Review → Alert history. Alerts about your own trades are never capped.`;
      rows.forEach(r => lastRows.set(r.key, r));
      deferred += patchLane(L, rows, frozen);
      if (['decide', 'care', 'entry', 'watch', 'done'].includes(lane.id)) belowLine(L, rows);   // owner 23 Oct: "Showing N of M · K more below"
    }
    for (const [id, b] of Object.entries(phoneTabs)) { setText(b, `${{active: 'Trades', ideas: 'Ideas'}[id]} ${laneCount[id]}`); setAttr(b, 'aria-pressed', String(ui.phoneTab === id)); }
    stats.deferred = deferred;
    hide(newPill, !deferred); if (deferred) setText(newPill, `${deferred} new ▲`);
  }
  // Flood mode: ACTION alerts grouped by type across the desk (a group click selects its first row; nothing moves by
  // itself). Alerts tied to no row (for example a daily-budget notice) are listed here too, so none is invisible.
  // T-1270: an alert on no row. A service kind (SIGNAL_INVALIDATED, MONITORING_FAILED) gets its own label, its plain line
  // and the colour of its severity; every other kind keeps the event-type words it had.
  function looseAlertTag(g) {
    const a = g.latest, kind = M.alertKindOf(a), def = M.SERVICE_ALERT_KINDS[kind], line = M.serviceAlertText(a);
    const tail = `${hhmm(a.event_at)}${g.count > 1 ? ` ×${g.count}` : ''}`;
    if (!def || !line) return el('span', `dv-tag t-${g.tier === 'critical' ? 'crit' : 'act'}`, `${words(a.event_type).toLowerCase()} ${tail}`);
    const tag = el('span', `dv-tag ${M.severityTone(g.tier)} ${def.css}`);
    tag.dataset.kind = kind;
    tag.append(el('b', 'dv-kindlabel', def.label), document.createTextNode(` ${line} ${tail}`));
    return tag;
  }
  function renderAlertLine() {
    const fl = deskModel.flood, lo = deskModel.looseOpen || [];
    const sig = JSON.stringify([fl && [fl.threshold, fl.windowMinutes, fl.groups], lo.map(g => [g.id, g.count, g.tier])]);
    if (alertLine.dataset.sig === sig) return;
    alertLine.dataset.sig = sig;
    const kids = [];
    if (fl) {
      kids.push(el('strong', null, 'Flood mode'), document.createTextNode(` more than ${fl.threshold ?? '?'} alerts in ${fl.windowMinutes ?? '?'} min: ACTION grouped by type, CRITICAL unchanged, nothing dropped. `));
      fl.groups.forEach(g => {
        const b = btn(`${words(g.type).toLowerCase()} ×${g.events}${g.rows ? ` on ${g.rows} row${g.rows === 1 ? '' : 's'}` : ''}`, 'dv-btn-small', g.firstKey ? () => select(g.firstKey, {scroll: true}) : null, g.firstKey ? 'Select the first row with this alert' : 'Not tied to a row: see Review → Alert history');
        kids.push(b);
      });
    }
    if (lo.length) {
      kids.push(el('strong', null, `${lo.length} alert${lo.length === 1 ? '' : 's'} not on a row:`));
      lo.slice(0, 4).forEach(g => kids.push(looseAlertTag(g)));
      if (lo.length > 4) kids.push(document.createTextNode(` +${lo.length - 4} more (Review → Alert history)`));
      // T-1348 audit: the ACTION alerts on no row can be acknowledged here (or Shift+A); CRITICAL ones keep their dialog
      if (lo.some(g => g.tier === 'action')) kids.push(btn('Acknowledge', 'dv-btn-small dv-looseack', () => ackLoose(), 'Acknowledge the ACTION alerts not on a row (Shift+A); CRITICAL alerts one by one'));
    }
    alertLine.replaceChildren(...kids);
    alertLine.title = alertLine.textContent;   // T-854
    alertLine.hidden = !kids.length;
    // T-1401: one state line over the case card says how many; its click opens this list in the drawer
    hide(looseBtn, !kids.length);
    setText(looseBtn, fl ? `Flood mode · ${fl.groups.reduce((n, g) => n + g.events, 0)} alerts grouped · show` : `${lo.length} alert${lo.length === 1 ? '' : 's'} not on a row · show`);
    // T-1348 audit (lead 22 Oct): an unacknowledged ACTION alert not on a row turns the line amber until it is acknowledged
    setAttr(looseBtn, 'data-tone', lo.some(g => g.tier === 'action') ? 'action' : '');
    if (!kids.length && drawer && drawer.openId === 'loose') drawer.close();
  }
  // R-101: tell the alert history which alerts were shown, grouped (flood) or capped (alert-acks.js records the marks)
  let displaySig = '';
  function reportDisplay() {
    if (ui.test) return;
    const shown = [], collapsed = [], capped = [];
    for (const lane of deskModel.lanes) {
      if (lane.id === 'decide') { capped.push(...lane.cappedEvents); lane.rows.filter(r => r.kind === 'idea' && !r.capped && r.src?.event_id).forEach(r => shown.push(String(r.src.event_id))); }
    }
    for (const r of deskModel.rows) r.alerts.forEach(g => { if (g.tier === 'critical' || (g.tier === 'action' && !deskModel.flood)) shown.push(...g.ids.map(String)); else if (g.tier === 'action') collapsed.push(...g.ids.map(String)); });
    const sig = [shown.join(), collapsed.join(), capped.join()].join('|');
    if (sig === displaySig) return;
    displaySig = sig;
    try { window.dispatchEvent(new CustomEvent('mia-alert-display', {detail: {shown, collapsed, capped: capped.map(String)}})); } catch { /* the history is a study aid */ }
  }
  // owner 23 Oct ("cards are disappearing"): the list draws only what is in view above 60 cards; one line under the lane
  // says how many are shown and how many wait below, so a card scrolled out of view is never mistaken for a lost one
  function belowLine(L, rows) {
    L.data = rows;
    if (!L.below) { L.below = el('p', 'dv-below'); L.below.dataset.testid = 'list-below'; L.rows.after(L.below); }
    const scroller = listFooter.contains(L.lane) ? listFooter : list;
    const bottom = scroller.getBoundingClientRect().bottom;
    let below = 0;
    if (L.virtual) {
      const H = cssPx(root, '--dv-row', 92);
      const inView = Math.min(rows.length, Math.max(0, Math.ceil((bottom - L.rows.getBoundingClientRect().top) / H)));
      below = rows.length - inView;
    } else {
      L.nodes.forEach(entry => { if (entry.n.getBoundingClientRect().top >= bottom) below += 1; });
    }
    const shown = Math.max(0, rows.length - below);
    hide(L.below, !below);
    if (below) setText(L.below, `Showing ${shown} of ${rows.length} · ${below} more below ↓`);   // writes only on a change (T-883)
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
      const H = cssPx(root, '--dv-row', 92);   // T-1348: the card pitch lives in desk-v2.css (one place)
      L.rows.style.height = `${rows.length * H}px`;
      // T-606: the lane's own scroll container (the left list, or the right column on the three-column desk)
      const scroller = listFooter.contains(L.lane) ? listFooter : list;
      const top = scroller.getBoundingClientRect().top - L.rows.getBoundingClientRect().top, view = scroller.clientHeight || 600;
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
        if (!ui.firstRender && row.tier === 'decide' && !deskModel.phase.quiet && !deskModel.flood) { entry.n.classList.add('is-new'); setTimeout(() => entry.n.classList.remove('is-new'), 2000); }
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
    // T-606 / T-1348: a row inside a folded section (banner Show, flood group, j / k) unfolds that section
    const target = deskModel && deskModel.byKey.get(key);
    const lane = target && M.sectionOf(target);   // T-1580: the section follows the row's approval
    if (lane && ui.folds[lane]) toggleFold(lane, true);
    const changed = ui.selected !== key;
    ui.selected = key;
    if (changed) { ui.caseSig = null; contextSpec = null; }
    if (isPhone()) document.body.classList.add('dv-case-open');
    render(true);
    if (o.scroll) laneNodeOf(key)?.n.scrollIntoView({block: 'nearest'});
    if (o.focus) caseCol.focus({preventScroll: false});
    if (ui.chart && !overlay.hidden && changed && ui.view === 'desk') openChart();   // the open chart follows the selection (setData, same instance)
  }
  const laneNodeOf = key => { for (const L of laneEls.values()) { const e = L.nodes.get(key); if (e) return e; } return null; };
  // T-1261 (owner 22 Oct: "when i click alerts i goto desk but nothing shows -- card should flash which has alert"): the
  // shell's Alerts button opens the Desk with ?focus=<alert id> ('latest' = the newest unacknowledged), or posts
  // {mm: 'shell-focus', v: 1, id} when the Desk is already open. The Desk selects that card (select() switches the tab,
  // unfolds a folded lane), scrolls it into view and flashes it (data-focus stays, data-flash for 3 s); with no
  // unacknowledged alert it says "No active alerts" near the top. Applied once the first /monitor answer is in.
  let focusReq = null, focusTimer = 0;
  const atOf = g => Date.parse(g?.latest?.event_at || '') || 0;
  function focusTarget(model, id) {
    const hit = g => g && !isAcked(g) && (String(g.id) === id || (g.ids || []).map(String).includes(id));
    const crit = [...(model.critical || [])].sort((x, y) => atOf(y.group) - atOf(x.group));
    const byId = id !== 'latest' && crit.find(c => hit(c.group));
    if (byId) return byId;
    const open = model.rows.filter(r => r.lane !== 'ended').flatMap(r => (r.alerts || []).filter(g => !isAcked(g) && (g.tier === 'critical' || g.tier === 'action')).map(g => ({key: r.key, row: r, group: g})));
    return (id !== 'latest' && open.find(o => hit(o.group))) || crit[0] || open.sort((x, y) => atOf(y.group) - atOf(x.group))[0] || null;
  }
  function focusAlert(id) { focusReq = {id: String(id || 'latest')}; if (deskModel) applyFocus(); }
  function applyFocus() {
    if (!focusReq || !deskModel || !(data.monitor || data.monitorError)) return;
    const {id} = focusReq; focusReq = null;
    const t = focusTarget(deskModel, id);
    clearTimeout(focusTimer);
    document.querySelectorAll('#desk-v2 [data-focus]').forEach(n => { delete n.dataset.focus; delete n.dataset.flash; });
    focusNote.hidden = Boolean(t);
    if (!t) { focusTimer = setTimeout(() => { focusNote.hidden = true; }, 8000); return; }
    let node = null;
    if (t.row) {
      select(t.row.key);
      node = laneNodeOf(t.row.key)?.n || null;
      if (!node && !ui.showAll) { ui.showAll = true; render(true); node = laneNodeOf(t.row.key)?.n || null; }   // behind "+N more"
    }
    node = node || bannerNodes.get(`crit:${t.group.id}`) || null;   // a CRITICAL on no row: its banner line
    if (!node) return;
    node.dataset.focus = 'alert'; node.dataset.flash = '1';
    node.scrollIntoView({block: 'center'});
    focusTimer = setTimeout(() => { delete node.dataset.flash; }, 3000);
  }
  try { const q = new URLSearchParams(window.location.search).get('focus'); if (q) focusReq = {id: q}; } catch { /* no query: nothing to focus */ }
  window.addEventListener('message', ev => {   // believed only from the same-origin parent (the app shell), as shell-gesture
    if (window.parent !== window && ev.source === window.parent && ev.origin === window.location.origin && ev.data && ev.data.mm === 'shell-focus' && ev.data.v === 1) focusAlert(ev.data.id);
  });
  let contextSpec = null;
  const CONTEXT_WAIT_MS = 6000;   // Insight usually answers in < 1 s; after this the card says unavailable
  // T-602: the open idea card's evidence (server ideas/router.py DESK_DETAIL_KEYS) from GET /inbox/{event_id}, read
  // only while its case file is open and refreshed every DETAIL_REFRESH_MS (the server caches it and drops the cache
  // on a change hint). Only these keys are merged: list fields (status, gate verdict, liquidity, approval) stay the
  // /monitor row's, which is the fresher poll. Until it answers the card says "loading"; a failed read says so.
  const DETAIL_KEYS = ['sizing', 'risk_day', 'time_facts', 'stop_check', 'exposure', 'guardrails', 'message', 'history', 'backtest'];
  const DETAIL_REFRESH_MS = 15000;
  const detail = new Map();   // event_id -> {state: 'loading' | 'ok' | 'error', body, reason, at}
  async function fetchDetail(id) {
    const had = detail.get(id);
    detail.set(id, {...(had || {}), state: had?.body ? 'ok' : 'loading', busy: true, at: Date.now()});
    try {
      const r = await fetch(`${API}/inbox/${encodeURIComponent(id)}?mode=live`, {cache: 'no-store', headers: {Accept: 'application/json'}});
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      const response = await r.json();
      // The endpoint wraps the row in {item, mode, view, ...}; merge its item, not the envelope, into /monitor.
      const body = response?.item && typeof response.item === 'object' ? response.item : response;
      detail.set(id, {state: 'ok', body, at: Date.now()});
    } catch (e) {
      detail.set(id, {state: had?.body ? 'ok' : 'error', body: had?.body, reason: e?.message || 'network', at: Date.now()});
    }
    if (detail.size > 60) for (const k of [...detail.keys()].slice(0, detail.size - 60)) detail.delete(k);
    if (rowOf(ui.selected)?.src?.event_id === id) render(true);
  }
  function withDetail(row) {
    const s = row && row.kind === 'idea' ? row.src : null;
    if (!s || !s.event_id || data.monitor?.view !== 'desk' || DETAIL_KEYS.some(k => k in s)) return row;   // full rows (replay) need nothing
    const d = detail.get(s.event_id);
    if (!d || (!d.busy && Date.now() - d.at > DETAIL_REFRESH_MS) || (d.state === 'error' && !d.busy && Date.now() - d.at > 5000)) fetchDetail(s.event_id);
    const now = detail.get(s.event_id);
    if (now?.body) {
      const merged = {...s, _detail: 'ok'};
      for (const k of DETAIL_KEYS) if (k in now.body) merged[k] = now.body[k];
      // T-1563: a held card's full backtest records (the list carries only the fields the cards read) come with the detail
      const dp = now.body.payload;
      if (s.payload && typeof s.payload.backtest_family === 'string' && dp && typeof dp === 'object') {
        merged.payload = {...s.payload};
        for (const k of ['backtest_gate', 'backtest_hold']) if (dp[k] && typeof dp[k] === 'object') merged.payload[k] = dp[k];
      }
      return {...row, src: merged};
    }
    return {...row, src: {...s, _detail: now?.state || 'loading', _detail_reason: now?.reason || null}};
  }
  function renderCase(now, force) {
    const row = withDetail(rowOf(ui.selected));
    // T-952: what the shown case file still waits for, on the case column itself: data-case = the row drawn, data-pending =
    // 'detail' while its GET /inbox/{event_id} evidence is loading (the fact cards then hold "loading…" lines only),
    // 'measured' while the family evidence is loading; '' once the case is drawn from every answer. The model's rows never
    // carry _detail (withDetail adds it here only), so a caller that must measure the drawn case waits on this attribute.
    setAttr(caseCol, 'data-case', row ? row.key : '');
    setAttr(caseCol, 'data-pending', [row?.src?._detail === 'loading' ? 'detail' : '', row?.familyEvidence?.state === 'loading' ? 'measured' : ''].filter(Boolean).join(' '));
    const gone = row && !deskModel.byKey.has(row.key);
    const typing = caseCol.contains(document.activeElement) && /^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement.tagName);
    if (!row) {
      // T-886 spec 3 / 5: "Loading desk…" before the first /monitor answer, then "Select a row" with the j / k hint
      const loading = !data.monitor && !data.monitorError;
      if (ui.caseSig !== (loading ? 'loading' : 'empty')) {
        ui.caseSig = loading ? 'loading' : 'empty';
        const p = el('p', 'dv-case-empty', loading ? 'Loading desk…' : 'Select a row');
        if (!loading) { p.title = 'Select a row to open its case file. Selecting never reorders the list.'; p.append(document.createTextNode(' · '), el('kbd', null, 'j'), document.createTextNode(' / '), el('kbd', null, 'k')); }
        caseCol.replaceChildren(caseTop, p);
      }
      return;
    }
    const steps = M.caseSteps(row, srcBundle(), {now, isAcked, isSnoozed, readOnly: readOnly()});
    // T-886 step 8: the ticket (spec 2.5) on the desk; the phone keeps its layout (spec 2.2)
    const T = V && !isPhone() ? V.ticketOf(row, steps, srcBundle(), now) : null;
    // T-1480: the phone has no ticket; its header still carries the act-now facts (stop, loss at the stop, distance)
    const act = T ? T.act : V && isPhone() ? V.ticketOf(row, steps, srcBundle(), now).act : null;
    const sig = JSON.stringify([act, row.key, gone, steps, row.alerts.map(g => [g.id, g.count, isAcked(g)]), row.name, row.flags, readOnly(), Boolean(data.dayPolicy?.calendar), F.istDay(new Date(now).toISOString()), T, row.familyEvidence?.text || null, M.weakEntryOf(row.src)?.text || null, M.guardWarnings(row.src), M.chaseOf(row.src)?.text || null]);   // T-870: the measured chip; T-1322 the warnings; T-1337 the chase
    if (!force && sig === ui.caseSig) return;
    if (typing && ui.caseSig && JSON.parse(ui.caseSig)[0] === row.key) return;   // never rebuild under a half-typed reason
    ui.caseSig = sig;
    // T-611.4: the case header in two lines. Line 1: name, kind, tags. Line 2: symbol + Copy, Kite, chart, why? and, at
    // the right, Approve / Reject (they CLICK the step-5 buttons: one handler, one in-flight guard, T-520).
    const head = el('div', 'dv-casehead');
    const l1 = el('div', 'dv-chl1'), l2 = el('div', 'dv-chl2');
    if (isPhone()) l1.appendChild(btn('‹ Back', 'dv-btn-small', () => { document.body.classList.remove('dv-case-open'); }));
    const h2 = el('h2', null, row.name); if (T) h2.dataset.field = 'instrument';
    l1.appendChild(h2);
    // T-1321 / T-1322 (owner 22 Oct 2026): the advisory warnings next to the contract name: weak entry (red), flip / losing
    // streak / cool-down (amber); one amber note under the header says what each found. Display only, never a gate (D-006).
    const weak = row.kind === 'idea' || row.kind === 'position' ? M.weakEntryOf(row.src) : null;
    const guards = row.kind === 'idea' ? M.guardWarnings(row.src) : [];
    if (weak) { const w = tag(weak.text, 'crit'); w.classList.add('dv-weakchip'); w.dataset.testid = 'weak-entry'; w.title = weak.tip; l1.appendChild(w); }
    for (const g of guards) { const w = tag(g.chip, 'act'); w.classList.add('dv-guardchip'); w.dataset.testid = `guard-${g.name}`; w.title = `${g.text}. ${M.ADVISORY_TEXT}.`; l1.appendChild(w); }
    // T-1337: how far the price (entry card) or your fill (own trade) is past MIA's entry; a label, never a gate (D-006)
    const chase = row.kind === 'idea' || row.kind === 'position' ? M.chaseOf(row.src) : null;
    if (chase) { const w = tag(chase.short, chase.tone); w.classList.add('dv-guardchip'); w.dataset.testid = 'chase-warning'; w.dataset.state = chase.state; w.title = chase.tip; l1.appendChild(w); }
    const tags = el('span', 'dv-tags');
    const c = row.kind === 'idea' ? M.levelsOfItem(row.src, row.idea).c : row.kind === 'waiting' ? row.src.idea?.contract : null;
    // T-652: an idea's kind names its traded side first ("BUY PE · bearish idea"), never SELL for a long put; inside the kind
    // text, not as one more tag, so line 1 of the header keeps its width at 1366 (T-611 header height)
    const sd = row.kind === 'idea' || row.kind === 'waiting' ? M.ideaSideOf(row.src, row.kind === 'idea' ? {...(row.idea || {}), contract: c} : row.src.idea) : null;
    if (T) {   // T-886: direction (glyph + words, never colour only), status and horizon as fields; the kind words stay for non-ideas
      const dir = el('span', 'dv-dir'); dir.dataset.field = 'direction'; dir.dataset.side = sd ? sd.side : '';
      if (sd) { const st = el('strong', 'dv-sidetag', sd.label); st.dataset.side = sd.side; dir.append(el('span', 'dv-glyph', T.glyph || '▲'), document.createTextNode(' '), st); }
      else dir.textContent = T.direction;
      const status = tag(T.status, row.chip?.tone || 'info'); status.dataset.field = 'status';
      l1.append(dir, status);
      if (T.horizon) { const hz = tag(T.horizon, 'mute'); hz.dataset.field = 'horizon'; hz.title = T.horizonTip || T.horizon; l1.appendChild(hz); }
      if (!sd) l1.appendChild(el('span', 'dv-kind', `${row.kindLabel || {position: row.src.link ? 'Active · from an MIA idea' : 'Active · personal position', ended: 'Ended today · read-only', closed: 'Closed today', decided: 'Decided today', pick: "Today's pick", observed: 'Observed signal', plan: "Today's plan", watch: 'Index watch', approaching: 'Paper idea (approaching)'}[row.kind] || words(row.kind)}`));
      if (gone) tags.appendChild(tag('LEFT THE LIST', 'mute'));
    } else if (sd) {
      const kind = el('span', 'dv-kind'), st = el('strong', 'dv-sidetag', sd.label); st.dataset.side = sd.side;
      kind.append(st, document.createTextNode(row.kind === 'idea' ? ' idea' : ' · approved, waiting for your entry'));
      if (gone) kind.appendChild(document.createTextNode(' · this row has left the list'));
      l1.appendChild(kind);
    } else l1.appendChild(el('span', 'dv-kind', `${row.kindLabel || {position: row.src.link ? 'Active · from an MIA idea' : 'Active · personal position', ended: 'Ended today · read-only', waiting: 'Approved idea · waiting for your entry', idea: 'Idea to approve', pick: "Today's pick", observed: 'Observed signal', plan: "Today's plan", watch: 'Index watch', approaching: 'Paper idea (approaching)', closed: 'Closed today', decided: 'Decided today'}[row.kind] || row.kind}${gone ? ' · this row has left the list' : ''}`));
    // T-886: in the ticket the product / carry / rule-match words are the horizon field and the basis row
    if (T) { /* the horizon field (line 1) and the basis row carry them */ }
    else if (row.kind === 'position' && row.product) tags.appendChild(tag(row.product, row.product.startsWith('MIS') ? 'info' : 'act'));   // 8 Oct: NRML · carried overnight
    // 8 Oct 2026 (user: overnight carry allowed): an option idea is never labelled intraday-only (carry is allowed)
    else if (row.kind === 'position') tags.appendChild(tag('PRODUCT UNKNOWN', 'info'));
    else if (row.kind === 'idea' || row.kind === 'waiting') { const t = tag(c ? 'MAY BE CARRIED' : 'INTRADAY', 'info'); if (c) t.title = 'May be carried overnight: see the overnight risk (a gap can open beyond the stop).'; tags.appendChild(t); }
    if (row.kind === 'idea' && !T) tags.appendChild(tag('RULE-MATCH UNPROVEN', 'act'));
    if (row.kind === 'position' && row.src.source === 'PERSONAL') tags.appendChild(tag('PERSONAL', 'mute'));
    const exp = row.expiry || (c?.expiry ? M.expiryFacts(c.expiry, deskModel.phase, now) : null);
    if (exp) tags.appendChild(tag(exp.text, exp.today ? 'act' : 'mute'));
    (row.flags || []).forEach(f => tags.appendChild(tag(f, 'act')));
    if (row.test) tags.appendChild(tag('TEST', 'test'));
    l1.appendChild(tags);
    head.append(l1, l2);
    if (act && !T) {
      const line = el('p', 'dv-actnow'); line.dataset.testid = 'act-now';
      const fact = (key, label, text) => { const s = el('span', 'dv-actfact'); const v = el('strong', 'num', text); v.dataset.act = key; s.append(el('span', 'dv-actk', label), v); return s; };
      line.append(fact('stop', act.stop.label, act.stop.text), fact('loss', act.loss.label, act.loss.text), fact('dist', act.dist.label, act.dist.text));
      head.insertBefore(line, l2);
    }
    // T-1322: the loss-warning sentence shows on every card layout (the T-1348 ticket view had dropped it to a hover title)
    if (guards.length) {
      const note = el('p', 'dv-guardnote'); note.dataset.testid = 'guard-note'; note.setAttribute('role', 'status');
      note.append(el('strong', null, '⚠ '), document.createTextNode(`${guards.map(g => g.text).join(' · ')} · `), el('span', 'dv-advisory', M.ADVISORY_TEXT));
      head.appendChild(note);
    }
    if (chase) {
      const note = el('p', 'dv-guardnote'); note.dataset.testid = 'chase-note'; note.dataset.tone = chase.tone; note.setAttribute('role', 'status');
      note.append(el('strong', null, chase.tone === 'act' ? '⚠ ' : ''), document.createTextNode(`${chase.text} · `), el('span', 'dv-advisory', M.ADVISORY_TEXT));
      head.appendChild(note);
    }
    // 8 Oct 2026: a carried option idea (opened in an earlier session, still open): gap, weekend / holiday, trading days to expiry
    const carryIdea = row.kind === 'approaching' ? row.src : (row.ideaId ? (data.ideas || []).find(i => i.idea_id === row.ideaId) : null);
    const carry = carryIdea ? M.carryFacts(carryIdea, data.dayPolicy?.calendar || null, now) : null;
    if (carry) {
      const ct = tag('CARRIED OVERNIGHT', 'act'); tags.appendChild(ct);
      if (carry.dteText) tags.appendChild(tag(carry.dte === null ? 'DTE UNKNOWN' : `${carry.dte} trading day${carry.dte === 1 ? '' : 's'} to expiry`, carry.dteLow ? 'crit' : 'mute'));
      if (T) ct.title = carry.notes.join(' ');   // T-886 spec 3: the gap / weekend notes are the chip's tooltip
      else {
        const note = el('p', 'dv-carry', carry.notes.join(' '));
        note.dataset.low = String(carry.dteLow);
        head.appendChild(note);
      }
    }
    const acts = el('span', 'dv-acts');
    if (T) {   // T-886: age / freshness first on line 2 (spec 4: dot + age, pause + STALE, CLOSED; never colour only)
      const age = el('span', 'dv-age num', T.age); age.dataset.field = 'age'; age.dataset.state = T.ageState;
      age.title = {fresh: 'Quote age (fresh)', ageing: 'Quote age: over half the stale limit (presentation cue only)', stale: 'Quote STALE: stop / target alerts are paused until quotes are fresh', closed: 'Market closed: the last price of the session', unknown: 'Quote time not in this record'}[T.ageState] || '';
      if (!T.age) { age.hidden = true; age.title = T.ageTitle || age.title; }   // T-1445: a fresh card shows no age chip; the exact time is its tooltip
      l2.appendChild(age);
      if (readOnly()) { const ro = tag('READ-ONLY', 'mute'); ro.title = 'This screen is read-only (phone or LAN): no acknowledge, snooze, approve or reject here; act on the desk PC.'; l2.appendChild(ro); }
    }
    acts.append(...symbolBits(row.symbol, row.exchange));
    if (row.symbol && (row.kind === 'position' || row.kind === 'idea' || row.kind === 'waiting')) {
      const k = el('a', 'dv-btn dv-btn-small', 'Open Kite'); k.href = 'https://kite.zerodha.com/'; k.target = '_blank'; k.rel = 'noopener noreferrer';
      k.title = 'Opens Kite in a new tab, where YOU place the order. Nothing is pre-filled; MarketMind places no orders.';
      k.setAttribute('aria-label', 'Open Kite (you place the order)');
      acts.appendChild(k);
    }
    if (chartSource(row)) acts.appendChild(btn('Chart', 'dv-btn-small', () => openChart(), 'Chart (key F), reference only: opens over the case file; Esc closes it'));
    // T-1475: inside the app shell, the contract's quick view opens in the shell's one drawer (no drawer here)
    const QV = window.MIA_DESK_QUICK_VIEW;
    if (QV && QV.framed() && QV.contractOf(row)) {
      const qb = btn('Quick view', 'dv-btn-small', ev => { ev.stopPropagation(); QV.request(row, ev.currentTarget); }, 'Contract quick view in the app: chart, price, MIA and your levels (Esc closes)');
      qb.dataset.quickView = 'desk';
      acts.appendChild(qb);
    }
    l2.appendChild(acts);
    const why = M.whyLine(row);
    let whyText = null;
    if (why.text) {   // Teaching pattern 1: one sentence from the rule behind the state, with its source key; opens on click
      const w = el('span', 'dv-why');
      const label = `Why am I seeing this: ${row.chip ? row.chip.text : words(row.kind)}`;
      const wb = el('button', 'dv-whybtn', 'why?'); wb.type = 'button'; wb.setAttribute('aria-expanded', 'false'); wb.title = label; wb.setAttribute('aria-label', label);
      const wt = el('p', 'dv-whytext'); wt.hidden = true;
      wt.append(document.createTextNode(`${label}. ${why.text}${why.source ? ` Source: ${why.source}.` : ''} `));
      if (why.term) { const more = el('button', 'dv-link', `Glossary: ${why.term}`); more.type = 'button'; more.addEventListener('click', () => togglePop(true, why.term)); wt.appendChild(more); }
      wb.addEventListener('click', () => { wt.hidden = !wt.hidden; wb.setAttribute('aria-expanded', String(!wt.hidden)); });
      w.append(wb);
      if (T) l2.appendChild(w);   // T-1348: why? sits on line 3 of the compact case card, with the symbol, Kite and chart
      else l1.insertBefore(w, tags);   // line 1, after the kind (before the tags)
      whyText = wt;
    }
    if (T) compactLine1(l1, tags, row, weak, guards, exp);
    const ticket = T ? ticketNode(T, row, head) : null;
    const body = el('div', 'dv-casebody');
    // T-886 step 9: on the desk the facts grid (every step line as label | value) replaces the step boxes
    const flow = el('div', T ? 'dv-flow dv-facts' : 'dv-flow');
    const grid = T ? factGrid(steps, row, flow, T) : boxGrid(steps, row);
    // T-891 (b): the Idea lines the ticket shows large (SL / T1 / T2) are named on its levels row, not repeated on the card
    if (T && factCtx?.inTicket.length) ticket.querySelector('.dv-levels').dataset.keys = factCtx.inTicket.join('|');
    if (grid !== flow) flow.appendChild(grid);
    if (T) { const na = steps.filter(s => s.na); if (na.length && ['pick', 'observed', 'plan', 'watch', 'approaching'].includes(row.kind)) { const o = tag('Watch only', 'mute'); o.dataset.testid = 'na-chip'; o.title = F.naLine(na, row.kind); ticket.querySelector('.dv-chl1').appendChild(o); } }   // T-1348: on line 1 of the compact case card
    const dec = headerDecision(grid);
    if (dec) l2.appendChild(dec);
    if (whyText) head.appendChild(whyText);
    // T-1359: "In plain words" is the first card: the four answers, what happens next, rupees per lot. Everything technical
    // (the step cards but Decision, the score, market context) sits behind "Show details" (remembered on this browser);
    // a card without the server's plain block keeps every card shown.
    const plain = row.kind === 'idea' ? M.plainOf(row.src, plainGlossary()) : null;
    if (T && plain) { flow.insertBefore(moneyCard(plain, row), flow.firstChild); flow.insertBefore(plainCard(plain), flow.firstChild); }
    const lvl = T ? levelsCard(T) : null;
    if (lvl) flow.insertBefore(lvl, flow.firstChild);
    const side = el('div', T ? 'dv-side dv-aside' : 'dv-side');   // T-886 step 10: the aside (AI line, events, context)
    const sc = scoreCard(row);   // T-1061: how the idea's score is made (equity ideas with stored parts)
    side.append(...(sc ? [sc] : []), eventsCard(row), contextCard(row));
    body.append(flow, side);
    body.dataset.more = ui.moreCards ? '1' : '0';
    // T-546: in the three-column centre the side cards sit UNDER the steps, so the AI assistant panel (desk-ai.js attaches it
    // to .dv-side on its own tick) is carried into the new side column before the T-527 scroll restore; otherwise the
    // restore runs against a shorter body and the scroll offset is clamped
    const kept = keepCaseView(row.key);   // captures the offsets first: moving the panel out of the old body would clamp them
    const aiPanel = caseCol.querySelector(':scope > .dv-casebody > .dv-side > .dai');
    if (aiPanel) side.prepend(aiPanel);
    caseCol.replaceChildren(caseTop, ticket || head, body);
    if (T) layoutFacts();   // before the scroll restore and before paint: the cards' columns are final in this frame (CLS 0)
    kept();
  }
  // T-1348: line 1 of the compact case card: name · side · expiry · status, then the two most important warnings (past SL,
  // weak entry, hard to exit, held, conflict, then the rest) and a "+n" chip holding the others (click shows them).
  const WARN_RANK = t => (/PAST SL/.test(t) ? 0 : /weak|R:R/i.test(t) ? 1 : /HARD TO EXIT/.test(t) ? 2 : /HELD/.test(t) ? 3 : /CONFLICT/.test(t) ? 4 : /CHASE/.test(t) ? 5 : 6);
  function compactLine1(l1, tags, row, weak, guards, exp) {
    const status = l1.querySelector('[data-field="status"]'), hz = l1.querySelector('[data-field="horizon"]');
    if (exp && hz) { hz.textContent = exp.text; hz.dataset.tone = exp.today ? 'act' : ''; }
    const warns = [...l1.querySelectorAll(':scope > .dv-weakchip, :scope > .dv-guardchip'), ...tags.children]
      .filter(n => !(exp && n.textContent === exp.text))
      .map((n, i) => ({n, i, r: n.classList.contains('dv-weakchip') ? 1 : n.classList.contains('dv-guardchip') ? 7 : WARN_RANK(n.textContent)}))
      .sort((a, b) => a.r - b.r || a.i - b.i).map(x => x.n);
    warns.forEach(n => n.remove()); tags.remove();
    const show = warns.slice(0, 2), rest = warns.slice(2);
    const box = el('span', 'dv-tags dv-chwarn'); box.append(...show);
    if (rest.length) {
      const more = el('button', 'dv-tag t-mute dv-morechip', `+${rest.length}`); more.type = 'button'; more.dataset.testid = 'more-warnings';
      more.title = rest.map(n => n.title ? `${n.textContent}: ${n.title}` : n.textContent).join(' · ');
      const extra = el('span', 'dv-tags dv-chextra'); extra.hidden = true; extra.append(...rest);
      more.setAttribute('aria-expanded', 'false');
      more.addEventListener('click', () => { extra.hidden = !extra.hidden; more.setAttribute('aria-expanded', String(!extra.hidden)); });
      box.append(more, extra);
    }
    l1.appendChild(box);
    if (status) l1.insertBefore(status, box);
  }
  // T-1359 / T-1361 spec 2.1 card 1: the four questions, each a coloured dot + one line (its basis in the title), and the
  // what-happens-next line at the bottom
  function plainCard(p) {
    const c = el('section', 'dv-factcard dv-plaincard'); c.dataset.step = 'plain'; c.dataset.testid = 'plain-card';
    c.append(el('div', 'dv-fchead', ''));
    c.firstChild.append(el('h3', null, 'Four questions'));
    const ul = el('ul', 'dv-plainlist');
    for (const a of p.answers) {
      const li = el('li', 'dv-plainq'); li.dataset.tone = a.tone; li.dataset.q = a.id; li.title = a.basis ? `${a.question} ${a.text} (${a.basis})` : `${a.question} ${a.text}`;
      const dot = el('i', 'dv-pdot'); dot.dataset.tone = a.tone;
      li.append(dot, el('span', 'dv-plainqq', a.question), el('span', 'dv-plaina', factText(a.text)));
      ul.appendChild(li);
    }
    c.appendChild(ul);
    if (p.next) c.appendChild(el('p', 'dv-plainnext', factText(p.next)));
    c.appendChild(el('p', 'dv-plainlabel', p.label));
    return c;
  }
  // Owner 23 Oct: the Levels card comes FIRST (top-left of the case grid): entry (or average), the stop (current / trailed) and
  // EVERY target T1..Tn with its rupees per lot. The case header keeps its one compact line (E, SL, T1-T3, NOW); this card is
  // the full ladder, so it is the only place that lists T4 and beyond.
  function levelsCard(T) {
    const lad = T.ladder || {};
    if (T.entry.label === 'TRIGGER' || !(num(lad.entry) || num(lad.stop) || (T.allTargets || []).length)) return null;
    const c = el('section', 'dv-factcard dv-levelscard'); c.dataset.step = 'levels'; c.dataset.testid = 'levels-card';
    const h = el('div', 'dv-fchead'); h.append(el('h3', null, 'Levels')); c.appendChild(h);
    const ul = el('ul', 'dv-moneylist');
    // T-1512: the price and its rupees per lot are two parts of one value (the rupees muted), never a '·' dump
    const line = (key, label, value, sub, tone) => {
      const li = el('li', 'dv-money'); li.dataset.tone = tone || ''; li.dataset.level = key;
      const v = el('span', 'dv-moneyv', value);
      if (sub) v.append(' ', el('span', 'dv-moneysub', factText(sub.replace(/\s*·\s*/g, ', '))));
      li.append(el('span', 'dv-moneyk', label), v); ul.appendChild(li);
    };
    line('entry', T.entry.label, T.entry.value, '');
    line('stop', T.stop.label, T.stop.value, [T.stop.sub === 'current stop' ? '' : T.stop.sub, T.stop.note].filter(Boolean).join(' · '), 'act');
    (T.allTargets || []).forEach(t => line(t.label, t.label, t.value, t.sub));
    if (T.yours && T.yours.text) line('yours', T.yours.label || 'Your GTT', T.yours.text, 'yours, for reference', 'mute');   // T-1311: never SL / T1
    c.appendChild(ul);
    c.appendChild(el('p', 'dv-plainlabel', `${lad.unit === 'premium' ? 'option premium' : 'price'} in ₹, per lot where known`));
    return c;
  }
  // T-1361 spec 2.1 card 2: money in rupees (per lot at the stop and the targets, the lots your cash allows); never points
  function moneyCard(p, row) {
    const c = el('section', 'dv-factcard dv-moneycard'); c.dataset.step = 'money'; c.dataset.testid = 'money-card';
    const h = el('div', 'dv-fchead'); h.append(el('h3', null, 'Money')); const q = qmark('lot'); if (q) h.appendChild(q);
    c.appendChild(h);
    const lines = p.rupeeLines && p.rupeeLines.length ? p.rupeeLines : [];
    const ul = el('ul', 'dv-moneylist');
    lines.forEach(([label, text, tone]) => { const li = el('li', 'dv-money'); li.dataset.tone = tone; li.append(el('span', 'dv-moneyk', label), el('span', 'dv-moneyv num', text)); ul.appendChild(li); });
    if (!lines.length) ul.appendChild(el('li', 'dv-money', 'Rupees not in this answer.'));
    c.appendChild(ul);
    if (p.per) c.appendChild(el('p', 'dv-plainlabel', p.per));
    if (p.lots) c.appendChild(el('p', 'dv-plainrs', p.lots));
    return c;
  }
  // T-886 step 8 (spec 2.3-2.5): the ticket fixed at the top of the case pane: the header (instrument, direction, status,
  // horizon, age, symbol, Approve / Reject that click step 5's own buttons), the levels row (entry, stop, T1-T3, now; fixed
  // height, CLS 0), the mini ladder and the basis. Values come from MIA_DESK_VIEW.ticketOf (formatting only, no new figure).
  function ticketNode(T, row, head) {
    const t = el('section', 'dv-ticket'); t.setAttribute('role', 'region'); t.setAttribute('aria-label', `Selected: ${T.instrument}`);
    t.dataset.age = T.ageState; cls(t, 'is-test', T.test); cls(t, 'is-gone', T.gone);
    const lv = el('div', 'dv-levels'); lv.setAttribute('role', 'list'); lv.setAttribute('aria-label', 'Levels');
    const cell = (field, x, kind) => {
      const c = el('div', 'dv-lvl'); c.dataset.field = field; c.dataset.kind = kind; c.setAttribute('role', 'listitem');
      c.setAttribute('aria-label', `${x.label} ${x.value}${x.sub ? ` ${x.sub}` : ''}`);
      const glyph = kind === 'stop' ? '◆ ' : kind === 'target' ? '┆ ' : '';
      // T-1348: one short inline line: the stop and T1 keep their rupees per lot; the entry's unit word, T2 / T3's rupees and
      // the long subs ride in the cell's title (aria-label keeps the full text)
      const keepSub = kind === 'stop' || kind === 'now' || (kind === 'target' && x.label === 'T1');
      c.title = `${x.label} ${x.value}${x.sub ? ` ${x.sub}` : ''}`;
      c.append(el('span', 'dv-lvlk', `${glyph}${x.label}`), el('span', 'dv-lvlv num', x.value), el('span', 'dv-lvls', keepSub ? x.sub || '' : ''));
      const q = kind === 'stop' || kind === 'now' ? qmark(kind === 'stop' ? 'stop' : 'premium') : null;   // T-1359: '?' on SL and the price now
      if (q) c.appendChild(q);
      return c;
    };
    const stopCell = cell('stop', T.stop, 'stop');
    if (T.stop.note) stopCell.title = `${stopCell.title} · ${T.stop.note}`;
    lv.append(cell('entry', T.entry, 'entry'), stopCell);
    // T-1480: the act-now facts (stop, loss at the stop, distance), never cut: the stop cell's value and sub; the distance is
    // an idea's NOW sub (to its entry) or, where the NOW sub has another job (T.distCell), a cell of its own
    if (T.act) { stopCell.querySelector('.dv-lvlv').dataset.act = 'stop'; stopCell.querySelector('.dv-lvls').dataset.act = 'loss'; }
    if (T.distCell) {
      const d = cell('dist', {label: T.act.dist.label, value: T.act.dist.text, sub: ''}, 'dist');
      d.querySelector('.dv-lvlv').dataset.act = 'dist'; lv.appendChild(d);
    }
    lv.append(...T.targets.map(x => cell('target', x, 'target')));
    const nowCell = cell('now', T.now, 'now'); nowCell.dataset.state = T.ageState; lv.appendChild(nowCell);
    if (T.act && !T.distCell) nowCell.querySelector('.dv-lvls').dataset.act = 'dist';
    // T-1348 (owner 22 Oct ~15:2x: "we can have these details in one card, why we want to spend so much extra space ?"): the
    // case header is ONE compact card: line 1 contract · side · expiry · status + at most two warnings (+n), line 2 the levels
    // inline (E · SL with the 1-lot loss · T1-T3 · NOW with its age), line 3 age · symbol Copy · Open Kite · Chart · why? ·
    // the measured edge and the decision buttons. The rule basis rides as the measured chip's tooltip; RULE-MATCH UNPROVEN
    // is the measured chip's own words. The ladder bar is gone (the inline levels say the same).
    const l1 = head.querySelector(':scope > .dv-chl1'), l2 = head.querySelector(':scope > .dv-chl2');
    const basisTip = `${['idea', 'waiting', 'ended', 'decided'].includes(row.kind) ? 'Rule' : 'Basis'}: ${T.basis.tip || T.basis.text}`;
    if (row.familyEvidence) { const fe = row.familyEvidence, mc = tag(fe.text, fe.tone || 'mute'); mc.dataset.field = 'measured'; mc.dataset.verdict = fe.verdict || fe.state; mc.title = `${fe.tip || fe.text} · ${basisTip}`; mc.setAttribute('aria-label', `${fe.text}. ${basisTip}.`); l2.insertBefore(mc, l2.querySelector('.dv-hdec'));
    } else if (row.kind === 'idea') { const u = tag('UNPROVEN', 'act'); u.title = basisTip; l2.insertBefore(u, l2.querySelector('.dv-hdec')); }
    if (T.test) l1.appendChild(tag('TEST', 'test'));
    head.insertBefore(lv, l2);
    t.append(head);
    return t;
  }
  // T-886 step 9 (spec 2.1 principle 2, 3): the facts grid. One card per step that applies, every `lines` entry of the
  // step inline as label | value (MIA_DESK_VIEW.factCards: compact label and value, the model's full text as the tooltip);
  // notes, bases and sources sit behind the card title's info button. No detail row and nothing scrolls the ticket: keys
  // 1-7 bring that step's card into view inside the facts pane and flash it. Each step's full node (lines, notes, action
  // buttons) stays in a hidden store inside its card: Approve / Reject and the card's action mirrors CLICK those buttons
  // (one handler, one in-flight guard); a step whose action opens an input (override reason, "I took this") shows it there.
  let factCtx = null;   // the facts grid on screen: {host, row, cards: Map(step id -> card), stores: Map(step id -> store)}
  const STEP_IDS = ['alert', 'idea', 'evidence', 'risk', 'decision', 'trade', 'outcome'];
  function factGrid(steps, row, host, T) {
    host.setAttribute('role', 'group'); host.setAttribute('aria-label', 'Case facts');
    const byId = new Map(steps.map(s => [s.id, s])), cards = new Map(), stores = new Map();
    const spare = el('div', 'dv-boxstore'); spare.hidden = true;
    const list = V.factCards(steps, T);
    const colsWrap = el('div', 'dv-fcols');
    if (row.src?._detail === 'error') {   // T-886 spec 5: the evidence read failed; the cards keep what /monitor gave
      const f = el('p', 'dv-fstate', 'Evidence read failed · retrying'); f.dataset.tone = 'act'; f.title = `GET /inbox/${row.src.event_id}: ${row.src._detail_reason || 'network'}; read again automatically`;
      host.appendChild(f);
    }
    list.forEach(c => {
      const st = byId.get(c.id), node = stepNode(st, row); node.id = `dv-step-${st.id}`;
      const card = el('section', 'dv-factcard'); card.dataset.step = c.id; card.dataset.state = st.state || '';
      if (c.actionable) card.dataset.actionable = 'true';   // T-1048: a card with a button of its own is never behind More
      const h = el('div', 'dv-fchead');
      h.append(el('span', 'dv-stn', String(c.n)), el('h3', null, c.title));
      if (st.chip?.text) h.appendChild(tag(st.chip.text, st.chip.tone));
      if (c.tip) {
        const ib = el('button', 'dv-info', 'ⓘ'); ib.type = 'button'; ib.title = c.tip;
        ib.setAttribute('aria-label', `${c.title}: notes and sources`); ib.setAttribute('aria-expanded', 'false');
        const tip = el('p', 'dv-ftip', c.tip); tip.hidden = true;
        ib.addEventListener('click', () => { tip.hidden = !tip.hidden; ib.setAttribute('aria-expanded', String(!tip.hidden)); });
        h.appendChild(ib); card.append(h, tip);
      } else card.appendChild(h);
      // T-1512: the collapsed card shows its 2-4 key facts (label | value, proportional font, tabular figures); "Show
      // details" shows the rest under small headings (desk-view.js factCards face / groups, ui-core/fact-format.js)
      const factList = rows => {
        const dl = el('dl', 'dv-frows');
        rows.forEach(r => { const d = el('div', 'dv-frow'); d.dataset.key = r.key; const dd = el('dd', null, r.value); dd.dataset.tone = r.tone || 'calm'; if (r.tip && r.tip !== r.value) dd.title = r.tip; if (r.more) dd.dataset.more = '1'; d.append(el('dt', null, r.label), dd); dl.appendChild(d); });
        return dl;
      };
      if (c.face.length) card.appendChild(factList(c.face));
      if (c.groups.length) {
        const more = el('div', 'dv-fmore'); more.dataset.testid = 'card-more-facts';
        c.groups.forEach(g => { const sec = el('section', 'dv-fgroup'); sec.append(el('h4', null, g.title), factList(g.rows)); more.appendChild(sec); });
        card.appendChild(more);
      }
      if (c.id === 'decision' && (st.actions || []).length) card.appendChild(el('p', 'dv-fnote', 'Track this trade / Reject in the ticket · recorded only'));
      const store = el('div', 'dv-boxstore'); store.hidden = true; store.appendChild(node);
      if (c.id !== 'decision' && (st.actions || []).length) {   // the card's action mirrors (acknowledge / snooze, I took this / Skip)
        const srcs = [...node.querySelectorAll(':scope > .dv-stacts > button')];
        if (srcs.length) {
          const fa = el('div', 'dv-faceacts');
          srcs.forEach(s0 => {
            const b = btn(s0.textContent, `${s0.className.split(/\s+/).filter(x => x && x !== 'dv-btn' && x !== 'dv-btn-small').join(' ')} dv-btn-small`.trim(), ev => {
              ev.stopPropagation();
              if (s0.disabled) return;
              s0.click();
              if (node.querySelector('.dv-stacts select, .dv-stacts input')) openBox(c.id);
            }, s0.title);
            b.disabled = s0.disabled; b.dataset.mirror = c.id;
            fa.appendChild(b);
          });
          const stt = node.querySelector(':scope > .dv-stacts > .dv-state'), out = el('span', 'dv-state');
          if (stt) { out.textContent = stt.textContent; new MutationObserver(() => { out.textContent = stt.textContent; }).observe(stt, {childList: true, characterData: true, subtree: true}); }
          fa.appendChild(out);
          card.appendChild(fa);
        }
      }
      card.appendChild(store);
      colsWrap.appendChild(card);
      cards.set(c.id, card); stores.set(c.id, store);
    });
    steps.forEach(st => { if (!cards.has(st.id)) { const node = stepNode(st, row); node.id = `dv-step-${st.id}`; spare.appendChild(node); } });
    host.append(colsWrap, spare);
    factCtx = {host, row, cards, stores, colsWrap, order: list.map(c => cards.get(c.id)), inTicket: list.flatMap(c => c.inTicket || []), width: -1, hostH: -1};
    boxCtx = null;
    return host;
  }
  // T-1348 (owner 22 Oct 15:40: "reduce the size of cards, keep them of same height, 10 cards at max in 2 rows each being
  // dynamic"; T-1361 spec 2.1, owner-approved; replaces the T-891 / T-892 packer): every card under the case header (four
  // questions, money, the step cards, the AI assistant, this row's events, market context, the score) is one cell of ONE
  // grid of equal-height cards in --dv-card-rows rows that fill the pane, as many columns as fit at --dv-card-min-w (at most
  // --dv-card-max-cols); the cards past those rows sit behind a "More (n)" card that opens them in place. The phone keeps
  // one column of natural height. T-1513: a collapsed card never scrolls inside (the shared rule, /ui-core/card-scroll.js):
  // what does not fit is behind its "Show details" (the card opens in place); only the config's list cards scroll.
  let factsRO = null, factsMO = null, clipQueued = false;
  // the rule on every case card; re-run when a card's content changes after the layout (the AI note, a late read)
  function clipFacts() {
    clipQueued = false;
    const body = factCtx && factCtx.host.isConnected ? factCtx.host.closest('.dv-casebody') : null;
    if (!body || !UI || !UI.clipCard) return;
    for (const n of body.querySelectorAll(':scope > .dv-flow > .dv-factcard, :scope > .dv-flow > .dv-fcols > .dv-factcard, :scope > .dv-side > *')) {
      if (n.hidden || n.classList.contains('dv-morecard')) continue;
      const cut = UI.clipCard(n, Boolean(n.dataset.open) || UI.isListCard(n.dataset.card, UI.LAYOUT), window);
      if (cut) n.dataset.clipped = '1'; else delete n.dataset.clipped;
    }
  }
  const queueClip = () => { if (!clipQueued) { clipQueued = true; requestAnimationFrame(clipFacts); } };
  // T-1348 (owner rule 22 Oct ~16:00): the grid sizes are desk-v2.css variables (--dv-card-min-w, --dv-card-max-cols,
  // --dv-card-rows, --dv-card-gap), read here, never repeated
  // owner 23 Oct: the Levels card (entry, stop, every target) first, then by priority: what to do now (decision, alert, my trade),
  // risk at the stop and money, evidence and the four questions, the idea's details, outcome, market context, this row's events
  const CARD_ORDER = ['levels', 'decision', 'alert', 'trade', 'risk', 'money', 'evidence', 'plain', 'ai', 'idea', 'outcome', 'context', 'events', 'score'];
  const cardKey = n => n.dataset.step || (n.classList.contains('dai') ? 'ai' : n.classList.contains('dv-eventscard') ? 'events' : n.classList.contains('dv-contextcard') ? 'context' : n.classList.contains('dv-score') ? 'score' : 'other');
  const CARD_NAMES = {ai: 'AI note', events: "This row's events", context: 'Market context', score: 'How it was ranked'};
  const cardTitle = n => (CARD_NAMES[cardKey(n)] || n.querySelector('h3')?.textContent || cardKey(n)).replace(/\s+/g, ' ').trim();
  function layoutFacts() {
    const ctx = factCtx;
    if (!ctx || !ctx.host.isConnected) return;
    const body = ctx.host.closest('.dv-casebody');
    if (!body) return;
    body.querySelector(':scope > .dv-morecard')?.remove();
    const cards = [...body.querySelectorAll(':scope > .dv-flow > .dv-factcard, :scope > .dv-flow > .dv-fcols > .dv-factcard, :scope > .dv-side > *')].filter(n => !n.hidden);
    // T-1361 spec 2.1: the cards in the order a trader reads them; the ones that do not fit in two rows sit behind "More (n)"
    // T-1048: a card that carries its own action (a personal trade's idea card: "Track with this plan") ranks right after
    // Levels, so the action is never hidden behind "More (n)"
    const rank = n => { const k = cardKey(n), i = CARD_ORDER.indexOf(k); return n.dataset.actionable === 'true' && k !== 'levels' ? 0.5 : i < 0 ? CARD_ORDER.length : i; };
    cards.sort((x, y) => rank(x) - rank(y)).forEach((n, i) => { n.style.order = String(i); n.classList.remove('is-more'); n.dataset.card = cardKey(n); });
    if (isPhone()) { body.style.removeProperty('--dv-ccols'); body.style.removeProperty('--dv-cardh'); clipFacts(); return; }
    const cs = getComputedStyle(body);
    const FACT_GAP = cssPx(body, '--dv-card-gap', 8), CARD_MIN_W = cssPx(body, '--dv-card-min-w', 300);
    const CARD_MAX_COLS = cssPx(body, '--dv-card-max-cols', 3), CARD_ROWS = UI ? UI.LAYOUT.rows : cssPx(body, '--dv-card-rows', 2), SHARE = UI ? 1 / UI.LAYOUT.rows : cssPx(body, '--dv-card-h-share', 0.25);
    const w = body.clientWidth - parseFloat(cs.paddingLeft || '0') - parseFloat(cs.paddingRight || '0');
    const h = body.clientHeight - parseFloat(cs.paddingTop || '0') - parseFloat(cs.paddingBottom || '0');
    // T-1401 (T-1394 section 3.3): the template's grid: LAYOUT.rows equal half-height rows, the columns of the screen's
    // breakpoint for a page with a list (2 at 1366, 3 at 1920), at most LAYOUT.maxCards cards (the last slot "More (n)")
    const byWidth = Math.max(1, Math.floor((w + FACT_GAP) / (CARD_MIN_W + FACT_GAP)));
    const cols = UI ? Math.max(1, Math.min(UI.gridCols(screenW(), true, UI.LAYOUT), byWidth)) : Math.max(1, Math.min(CARD_MAX_COLS, byWidth, Math.ceil(cards.length / CARD_ROWS)));
    const room = UI ? Math.min(cols * CARD_ROWS, UI.LAYOUT.maxCards) : cols * CARD_ROWS;
    if (cards.length > room) {
      const hidden = cards.slice(room - 1);
      const more = el('button', 'dv-factcard dv-morecard'); more.type = 'button'; more.dataset.testid = 'more-cards';
      more.style.order = String(room - 1);
      const open = body.dataset.more === '1';
      more.append(el('h3', null, open ? 'Fewer cards' : `More (${hidden.length})`));
      more.title = hidden.map(n => cardTitle(n)).join(' · ');   // which cards wait here
      more.setAttribute('aria-expanded', String(open));
      more.addEventListener('click', () => { ui.moreCards = !ui.moreCards; body.dataset.more = ui.moreCards ? '1' : '0'; layoutFacts(); });
      if (!open) hidden.forEach(n => n.classList.add('is-more'));
      else more.style.order = String(cards.length);
      body.appendChild(more);
    }
    // T-1377 (owner 22 Oct: "half the previous card height and leave bottom space for fields that need to expand")
    // T-1394 3.3 "no slot stays blank": fewer cards than the rows hold grow down to fill the grid (equal rows)
    const usedRows = UI ? Math.max(1, Math.min(CARD_ROWS, Math.ceil(Math.min(cards.length, room) / cols))) : CARD_ROWS;
    const cardH = UI ? Math.max(80, Math.floor((h - FACT_GAP * (usedRows - 1)) / usedRows)) : Math.max(110, Math.floor(h * SHARE));
    // each card opens its lower detail area in place (its own toggle; the others keep their size); remembered per card kind
    for (const n of cards) {
      const k = cardKey(n);
      let tg = n.querySelector(':scope > .dv-cardopen');
      if (!tg) {
        tg = el('button', 'dv-cardopen'); tg.type = 'button'; tg.dataset.testid = 'card-open';
        tg.addEventListener('click', ev => { ev.stopPropagation(); if (ui.openCards.has(k)) ui.openCards.delete(k); else ui.openCards.add(k); layoutFacts(); });
        n.appendChild(tg);
      }
      const open = ui.openCards.has(k);
      if (open) n.dataset.open = '1'; else delete n.dataset.open;
      tg.textContent = open ? 'Less' : 'Show details'; tg.setAttribute('aria-expanded', String(open));
      tg.setAttribute('aria-label', `${open ? 'Close' : 'Open'} the details of ${cardTitle(n)}`);
    }
    body.style.setProperty('--dv-ccols', String(cols));
    body.style.setProperty('--dv-cardh', `${cardH}px`);
    // 22 Oct night (owner: "card of enough size to show up details properly"): a card never cuts its own facts at 1366
    // (the My trade card hid the Broker GTT line under Show details). The equal row height grows to the tallest closed
    // card's content, never past the pane's share for CARD_ROWS rows; past that the card scrolls inside as before.
    const fitH = UI ? cardH : Math.floor((h - FACT_GAP * (CARD_ROWS - 1)) / CARD_ROWS);
    // measured CLOSED (an opened card is folded for the read), so opening one card never resizes the others
    const shown = cards.filter(n => !n.classList.contains('is-more')), opened = shown.filter(n => n.dataset.open);
    opened.forEach(n => { delete n.dataset.open; });
    const need = Math.max(0, ...shown.map(n => n.scrollHeight + n.offsetHeight - n.clientHeight));
    opened.forEach(n => { n.dataset.open = '1'; });
    if (need > cardH) body.style.setProperty('--dv-cardh', `${Math.min(need, Math.max(cardH, fitH))}px`);
    body.dataset.cols = String(cols); body.dataset.rows = String(usedRows);
    ctx.width = body.clientWidth; ctx.hostH = body.clientHeight;
    if (typeof ResizeObserver === 'function') {
      if (!factsRO) factsRO = new ResizeObserver(() => {
        const f = factCtx, b = f && f.host.isConnected ? f.host.closest('.dv-casebody') : null;
        if (b && (b.clientWidth !== f.width || b.clientHeight !== f.hostH)) layoutFacts();
      });
      factsRO.disconnect(); factsRO.observe(body);
    }
    clipFacts();
    if (typeof MutationObserver === 'function') {
      if (!factsMO) factsMO = new MutationObserver(queueClip);
      factsMO.disconnect(); factsMO.observe(body, {childList: true, subtree: true, characterData: true});
    }
  }
  function flashCard(id) {
    const card = factCtx && factCtx.cards.get(id);
    if (!card) return false;
    // T-1348: a card waiting behind "More (n)" is opened first, so its key always brings it into view
    if (card.classList.contains('is-more')) { ui.moreCards = true; const b = card.closest('.dv-casebody'); if (b) b.dataset.more = '1'; layoutFacts(); }
    const sc = card.closest('.dv-casebody');
    if (sc) {   // into view inside the facts pane only (the ticket never moves): no scrollIntoView
      const r = card.getBoundingClientRect(), b = sc.getBoundingClientRect();
      if (r.top < b.top) sc.scrollTop -= b.top - r.top + 8;
      else if (r.bottom > b.bottom) sc.scrollTop += Math.min(r.bottom - b.bottom + 8, r.top - b.top - 8);
    }
    factCtx.host.querySelectorAll('.dv-factcard.is-flash').forEach(x => x.classList.remove('is-flash'));
    void card.offsetWidth; card.classList.add('is-flash');
    return true;
  }
  function clearFlash() {
    const on = factCtx ? [...factCtx.host.querySelectorAll('.dv-factcard.is-flash')] : [];
    on.forEach(x => x.classList.remove('is-flash'));
    return on.length > 0;
  }
  // ── T-611.2: the seven steps as boxes ──────────────────────────────────────────────────────────────────────────────
  // A box (.dv-box) = number, title, status chip, 2-4 headline facts (label | value, never prose) and, on the alert and
  // My-trade boxes, their action buttons. A step with nothing to show (N/A, no alert, an open trade's outcome) is a chip in
  // ONE chip row after the boxes. A click, Enter or the keys 1-7 open a step: its full content (plain sentence, key figures,
  // ladder, every line and note, the action buttons: the .dv-step node) opens in a full-width DETAIL ROW directly under the
  // row of boxes it belongs to, so no box moves and no grid cell is left empty (UX choice over "expand in place", see the
  // T-611 commit). Esc closes it. The open step is remembered per row kind on this browser and survives every poll rebuild.
  const BOX_PREF = 'mia-dv-box';
  const boxOpen = (() => { try { const v = JSON.parse(localStorage.getItem(BOX_PREF) || '{}'); return v && typeof v === 'object' && !Array.isArray(v) ? v : {}; } catch { return {}; } })();
  const saveBoxOpen = () => { try { localStorage.setItem(BOX_PREF, JSON.stringify(boxOpen)); } catch { /* preference only */ } };
  let boxCtx = null;   // the case file on screen: {grid, row, faces, openId, setOpen}
  const CHIP_NUM = ['①', '②', '③', '④', '⑤', '⑥', '⑦'];
  const BOX_FACE_LINES = new Set(['Broker GTT']);   // T-900: My trade lines always shown on the box face (beside Stop)
  function boxGrid(steps, row) {
    const grid = el('div', 'dv-boxes'); grid.setAttribute('role', 'group'); grid.setAttribute('aria-label', 'Case file: seven steps');
    const watchOnly = ['pick', 'observed', 'plan', 'watch', 'approaching'].includes(row.kind);
    const bodies = new Map(), faces = new Map(), boxes = [];
    const detail = el('div', 'dv-boxdetail'); detail.hidden = true; detail.id = 'dv-boxdetail';
    const chipRow = el('div', 'dv-chiprow'); chipRow.dataset.testid = 'chip-row';
    const stored = st => { const b = stepNode(st, row); b.id = `dv-step-${st.id}`; bodies.set(st.id, b); const keep = el('div', 'dv-boxstore'); keep.hidden = true; keep.appendChild(b); return keep; };
    for (let i = 0; i < steps.length; i += 1) {
      const st = steps[i];
      if (st.chipOnly) {
        // 9 Oct 2026 (user, INOXWIND pick): on a watch-only row a run of steps that do not apply reads as ONE plain sentence
        if (watchOnly && st.na) {
          const run = [st];
          while (i + 1 < steps.length && steps[i + 1].na) run.push(steps[++i]);
          const line = el('p', 'dv-naline', F.naLine(run, row.kind)); line.dataset.testid = 'na-line';
          line.dataset.steps = run.map(x => x.id).join(' ');
          line.title = run.map(x => `${x.title}: ${x.notes.join(' ')}`).join('\n');
          chipRow.appendChild(line);
          run.forEach(x => chipRow.appendChild(stored(x)));
          continue;
        }
        const chip = el('button', 'dv-boxchip'); chip.type = 'button'; chip.dataset.step = st.id; chip.dataset.state = st.state;
        chip.setAttribute('aria-expanded', 'false'); chip.setAttribute('aria-controls', detail.id);
        chip.title = `${st.title}: ${(st.notes || []).join(' ') || st.chipText} (key ${st.n})`;
        chip.append(el('span', 'dv-chipn', CHIP_NUM[st.n - 1] || String(st.n)), document.createTextNode(` ${st.chipText}`));
        chip.addEventListener('click', () => toggleBox(st.id));
        const store = stored(st);
        chipRow.append(chip, store);
        faces.set(st.id, {face: chip, store});
        continue;
      }
      const store = stored(st), bodyNode = bodies.get(st.id);
      const box = el('section', 'dv-box'); box.dataset.step = st.id; box.dataset.state = st.state; box.dataset.open = '0';
      const hb = el('button', 'dv-boxhead'); hb.type = 'button'; hb.setAttribute('aria-expanded', 'false'); hb.setAttribute('aria-controls', detail.id);
      hb.title = `Step ${st.n} ${st.title}: open the full step (key ${st.n}); Esc closes`;
      hb.append(el('span', 'dv-stn', String(st.n)), el('h3', null, st.title), el('span', 'dv-boxcaret', '▸'), tag(st.chip.text, st.chip.tone));   // the caret stays with the title when a long chip wraps
      hb.addEventListener('click', () => toggleBox(st.id));
      box.appendChild(hb);
      // T-900 (T-758 root cause on the phone layout): the box face showed only the model's 2-4 `headline` facts (capped at
      // HEADLINE_MAX), so the "Broker GTT" line, which lives in the step's `lines`, was only inside the collapsed step. On the
      // My trade box it is placed on the face right after MIA's Stop. Only that line: other trade lines (a closed leg's P&L)
      // stay off the face (T-612.7 Q3: no P&L on the desk).
      const face = st.headline.slice();
      if (st.id === 'trade') {
        const extra = (st.lines || []).filter(l => BOX_FACE_LINES.has(l.k) && !face.some(h => h.k === l.k));
        const at = face.findIndex(h => h.k === 'Stop');
        face.splice(at < 0 ? face.length : at + 1, 0, ...extra);
      }
      if (face.length) {
        const dl = el('dl', 'dv-bfacts');
        // T-1512: the phone's box faces read through the same formatter (words, sentence case, proportional font)
        for (const h of face) { const v = factText(h.v), dd = el('dd', null, v); if (v !== h.v) dd.title = h.v; dd.dataset.tone = h.tone || ''; dd.dataset.key = h.k; dl.append(el('dt', null, h.k), dd); }
        dl.addEventListener('click', () => toggleBox(st.id));
        box.appendChild(dl);
      }
      if (st.ladder) { const lad = miniLadder(st.ladder); if (lad) box.appendChild(lad); }
      // action mirrors on the face (acknowledge / snooze on box 1, I took this / Skip on box 6): each CLICKS the step's own
      // button, so handlers and guards are the same; one that opens an input (the "I took this" chooser) opens the step
      if (st.id !== 'decision' && st.actions.length) {
        const srcs = [...bodyNode.querySelectorAll(':scope > .dv-stacts > button')];
        if (srcs.length) {
          const fa = el('div', 'dv-faceacts');
          srcs.forEach(s0 => {
            const b = btn(s0.textContent, `${s0.className.split(/\s+/).filter(x => x && x !== 'dv-btn' && x !== 'dv-btn-small').join(' ')} dv-btn-small`.trim(), ev => {
              ev.stopPropagation();
              if (s0.disabled) return;
              s0.click();
              if (bodyNode.querySelector('.dv-stacts select, .dv-stacts input')) openBox(st.id);
            }, s0.title);
            b.disabled = s0.disabled; b.dataset.mirror = st.id;
            fa.appendChild(b);
          });
          const stt = bodyNode.querySelector(':scope > .dv-stacts > .dv-state'), out = el('span', 'dv-state');
          if (stt) new MutationObserver(() => { out.textContent = stt.textContent; }).observe(stt, {childList: true, characterData: true, subtree: true});
          fa.appendChild(out);
          box.appendChild(fa);
        }
      }
      box.appendChild(store);
      grid.appendChild(box);
      faces.set(st.id, {face: box, head: hb, store, index: boxes.length});
      boxes.push(st);
    }
    // an orphan box (the last of an odd count) spans the rest of its row: data-span2 (2 columns), data-span3 (3 columns)
    const n = boxes.length;
    if (n) {
      const last = faces.get(boxes[n - 1].id).face;
      if (n % 2 === 1) last.dataset.span2 = '1';
      if (n % 3) last.dataset.span3 = String(4 - (n % 3));
    }
    boxes.forEach((st, i) => { faces.get(st.id).face.style.order = String(i * 10); });
    chipRow.style.order = '9000';
    grid.append(detail);
    if (chipRow.childNodes.length) grid.appendChild(chipRow);
    let openId = null;
    function place(id) {   // the detail row's CSS order: after the last box of the opened box's row (2 and 3 columns), or after the chip row
      const f = faces.get(id);
      if (f && f.index !== undefined) {
        const rowEnd = cols => Math.min(n - 1, Math.floor(f.index / cols) * cols + cols - 1) * 10 + 5;
        detail.style.setProperty('--dv-o2', String(rowEnd(2))); detail.style.setProperty('--dv-o3', String(rowEnd(3)));
      } else { detail.style.setProperty('--dv-o2', '9500'); detail.style.setProperty('--dv-o3', '9500'); }
    }
    function setOpen(id) {
      if (openId) {   // the open step goes back into its own box (hidden)
        const f = faces.get(openId);
        if (f) { f.store.appendChild(bodies.get(openId)); f.face.dataset.open = '0'; (f.head || f.face).setAttribute('aria-expanded', 'false'); }
      }
      openId = id && faces.has(id) ? id : null;
      if (openId) {
        const f = faces.get(openId);
        place(openId);
        detail.dataset.step = openId;
        detail.replaceChildren(bodies.get(openId));
        f.face.dataset.open = '1'; (f.head || f.face).setAttribute('aria-expanded', 'true');
        detail.hidden = false;
      } else { detail.hidden = true; detail.replaceChildren(); delete detail.dataset.step; }
      grid.dataset.open = openId || '';
    }
    boxCtx = {grid, row, faces, get openId() { return openId; }, setOpen};
    const want = boxOpen[row.kind];
    if (want && faces.has(want)) setOpen(want);
    return grid;
  }
  function toggleBox(id) { if (boxCtx) openBox(boxCtx.openId === id ? null : id); }
  function openBox(id) {
    // T-886: in the facts grid a step's own node opens inside its card only when its action needs an input
    if (factCtx && caseCol.contains(factCtx.host)) { const s = id ? factCtx.stores.get(id) : null; if (s) s.hidden = false; return; }
    if (!boxCtx) return;
    boxCtx.setOpen(id);
    if (id && boxCtx.openId) boxOpen[boxCtx.row.kind] = id; else delete boxOpen[boxCtx.row.kind];
    saveBoxOpen();
    ui.caseOpenStep = boxCtx.openId;
    if (boxCtx.openId) { const d = boxCtx.grid.querySelector('.dv-boxdetail'); if (d && !d.hidden && d.scrollIntoView) d.scrollIntoView({block: 'nearest'}); }
  }
  // Box 2's mini ladder: stop, entry and targets on one axis (and a linked trade's LTP), named with its unit
  function miniLadder(l) {
    const pts = [['SL', l.stop, 'stop'], ['E', l.entry, 'entry'], ...(l.targets || []).map((t, i) => [`T${i + 1}`, t, 'target'])].filter(([, v]) => num(v));
    if (pts.length < 2) return null;
    const vals = pts.map(p => p[1]).concat(num(l.ltp) ? [l.ltp] : []);
    const lo = Math.min(...vals), hi = Math.max(...vals), span = hi - lo || 1;
    const box = el('div', 'dv-mladder'); box.setAttribute('role', 'img');
    box.setAttribute('aria-label', `Levels (${l.unit}): ${pts.map(([k, v]) => `${k} ${price(v)}`).join(', ')}${num(l.ltp) ? `, ${l.ltpLabel || 'LTP'} ${price(l.ltp)}` : ''}`);
    const track = el('div', 'dv-mltrack');
    for (const [k, v, kind] of pts) { const m = el('span', 'dv-mlmark'); m.dataset.kind = kind; m.style.left = `${(v - lo) / span * 100}%`; m.title = `${k} ${price(v)} (${l.unit})`; track.appendChild(m); }
    if (num(l.ltp)) { const m = el('span', 'dv-mlltp'); m.style.left = `${Math.max(0, Math.min(100, (l.ltp - lo) / span * 100))}%`; m.title = `${l.ltpLabel || 'LTP'} ${price(l.ltp)}`; track.appendChild(m); }
    const lastT = pts[pts.length - 1];
    const lbl = el('div', 'dv-mllbl num');
    lbl.append(el('span', null, `SL ${price(l.stop)}`), el('span', null, num(l.ltp) ? `${l.ltpLabel || 'LTP'} ${price(l.ltp)}` : `E ${price(l.entry)}`), el('span', null, `${lastT[0]} ${price(lastT[1])}`));
    box.append(track, lbl);
    return box;
  }
  // T-611.4 (supersedes the T-520 decision bar): Approve / Reject in the case header. Each header button CLICKS the step-5
  // button itself (inside box 5, also while box 5 is closed), so the handler, the disabled and override rules, the
  // confirmation and decide()'s in-flight guard are the same: one submission. The override reason box opens in box 5,
  // which then opens. The step's result text is mirrored next to the buttons.
  function headerDecision(grid) {
    const acts = grid.querySelector('.dv-step[data-step="decision"] .dv-stacts');
    const srcs = acts ? [...acts.querySelectorAll(':scope > button')] : [];
    if (!srcs.length) return null;
    const bar = el('span', 'dv-hdec'); bar.setAttribute('role', 'group'); bar.setAttribute('aria-label', 'Your decision (recorded only; nothing is ordered)');
    bar.appendChild(el('span', 'dv-hdec-label', 'recorded only'));
    for (const s of srcs) {
      const b = btn(s.textContent, s.className.split(/\s+/).filter(x => x && x !== 'dv-btn').join(' '), () => {
        if (s.disabled) return;
        s.click();
        const inp = acts.querySelector('input');   // the override reason box opens in step 5: open box 5 and focus it
        if (inp) { openBox('decision'); inp.focus(); }   // T-886: focus brings it into view inside the facts pane
      }, s.title);
      b.disabled = s.disabled; b.dataset.mirror = 'decision';
      bar.appendChild(b);
    }
    const st = acts.querySelector('.dv-state'), out = el('span', 'dv-state');
    if (st) { out.textContent = st.textContent; new MutationObserver(() => { out.textContent = st.textContent; }).observe(st, {childList: true, characterData: true, subtree: true}); }
    bar.appendChild(out);
    return bar;
  }
  // T-527 (user 9 Oct 11:25, live: "on scrolling in Why am I seeing this the screen pulls back to the top"): a case-file
  // rebuild (a poll that changed its inputs, or a forced render) replaced every node, so each scroll container restarted at
  // 0. For the SAME row the scroll offsets of every scrolled container (the case column, its body, its steps, the side
  // column, inner lists), the page scroll and the focused control are put back after the rebuild. A different row starts
  // at the top. Open "Details" already survive the rebuild (openDetails).
  let caseViewKey = null;
  function keepCaseView(key) {
    const same = caseViewKey === key;
    caseViewKey = key;
    if (!same) return () => {};
    const sigOf = n => { const c = typeof n.className === 'string' ? n.className : ''; const all = caseCol.querySelectorAll(c ? `${n.tagName}.${c.trim().split(/\s+/).map(x => CSS.escape(x)).join('.')}` : n.tagName); return [n.tagName, c, [...all].indexOf(n)]; };
    const find = ([tag, c, i]) => { const all = caseCol.querySelectorAll(c ? `${tag}.${c.trim().split(/\s+/).map(x => CSS.escape(x)).join('.')}` : tag); return all[i] || null; };
    const scrolled = [[null, caseCol.scrollTop, caseCol.scrollLeft], ...[...caseCol.querySelectorAll('*')].filter(n => n.scrollTop > 0 || n.scrollLeft > 0).map(n => [sigOf(n), n.scrollTop, n.scrollLeft])];
    const act = document.activeElement && caseCol.contains(document.activeElement) && document.activeElement !== caseCol ? document.activeElement : null;
    const focus = act ? {sig: sigOf(act), text: act.textContent} : null;
    const page = [window.scrollX, window.scrollY];
    return () => {
      for (const [sig, top, left] of scrolled) { const n = sig ? find(sig) : caseCol; if (n) { n.scrollTop = top; n.scrollLeft = left; } }
      if (focus) { const n = find(focus.sig); if (n && n.textContent === focus.text && typeof n.focus === 'function') n.focus({preventScroll: true}); }
      if (window.scrollX !== page[0] || window.scrollY !== page[1]) window.scrollTo(page[0], page[1]);
    };
  }
  // 9 Oct 2026 clarity pass (user: "numbers floating everywhere; an inexperienced trader should understand by looking"):
  // the plain layer of a step: ONE sentence, a few labelled key figures, a price ladder and one-line word meanings, built
  // by desk-format.js from figures the step already shows. The full lines and notes (bases, formulas, sources,
  // UNAVAILABLE reasons) stay, closed under "Details". Rendering only: desk-model.js decides nothing here.
  const openDetails = new Set();   // `${row key}|${step id}` of Details the user opened; survives the rebuild on each poll
  function plainOf(st, row) {
    try {
      const kind = row.kind, r = row.src || {};
      if (kind === 'position' && (st.id === 'trade' || st.id === 'risk')) {
        const leg = ((data.riskDay || {}).legs || []).find(l => l && (l.name === r.name || l.name === r.tradingsymbol)) || null;
        const asOf = row.asOf ? F.hhmm(row.asOf) : '';
        const p = F.plainPosition(r, {leg, stale: row.stale, asOf, marketClosed: row.marketClosed, noPnl: true});   // T-612.7 (Q3): no P&L on the desk
        if (st.id === 'risk') return {sentence: p.risk.text, warn: p.risk.unknown};
        return {sentence: p.sentence, cards: p.cards, ladder: p.ladder, terms: ['tradeR', 'R']};
      }
      if (kind === 'closed' && st.id === 'trade') {
        return {sentence: F.plainClosed({name: row.name, side: r.side, qty: r.quantity, lot: r.lot_size, entry: r.avg_price, exit: r.exit_price, gross: r.pnl, net: r.net_pnl,
          charges: r.charges, openedAt: r.opened_at, closedAt: r.closed_at, rUnknown: 'the stop at entry is not in the closed-trade data'}).sentence};
      }
      if (kind === 'closed' && st.id === 'outcome') {
        const learn = st.lines.find(l => l.k === 'To learn');
        return learn ? {sentence: learn.v, warn: learn.tone === 'act', terms: ['tradeR', 'charges', 'maeMfe']} : null;
      }
      if ((kind === 'idea' || kind === 'waiting') && st.id === 'idea') {
        const it = kind === 'idea' ? M.levelsOfItem(r, row.idea) : {entry: r.idea?.entry, stop: r.idea?.stop, targets: r.idea?.targets || [], c: r.idea?.contract};
        const lot = F.lotOf(it.c?.lot_size, r.liquidity?.lot_size, r.lot_size, r.idea?.lot_size);
        // T-652: the traded side (an option idea is BUY CE / BUY PE; a payload side SELL on it is a bearish long PE)
        const sd = M.ideaSideOf(r, kind === 'idea' ? {...(row.idea || {}), contract: it.c} : r.idea);
        const p = F.plainIdea({entry: it.entry, stop: it.stop, targets: it.targets, lot, side: sd.side, option: sd.option});
        return {sentence: p.sentence, cards: p.cards, ladder: p.ladder, ladderUnit: num(lot) ? '1 lot' : null};
      }
      if (['pick', 'observed', 'plan', 'watch', 'approaching'].includes(kind) && st.id === 'idea') {
        const p = F.plainWatchRow(row);
        return p ? {sentence: p.sentence, cards: p.cards, ladder: p.ladder || null, ladderUnit: p.ladderUnit || null} : null;
      }
      if (kind === 'idea' && st.id === 'risk' && r.sizing) {
        const p = F.plainIdeaRisk(r.sizing);
        return {sentence: p.sentence, cards: p.cards, terms: ['R']};
      }
    } catch { /* the plain layer is presentation only: the step still shows every line */ }
    return null;
  }
  function keyCards(cards) {
    const dl = el('dl', 'dv-cards'); dl.setAttribute('aria-label', 'Key figures');
    cards.forEach(c => {
      const d = el('div', 'dv-cardk'); if (c.tone === 'act' || c.value === 'UNKNOWN') d.dataset.unknown = 'true';
      const v = el('dd', 'num dv-cardv'); v.dataset.tone = c.tone || '';
      if (c.tone === 'up' || c.tone === 'down') v.appendChild(el('span', 'dv-sr', c.tone === 'up' ? 'up ' : 'down '));
      v.appendChild(document.createTextNode(c.value));
      d.append(el('dt', null, c.label), v, el('dd', 'dv-cardsub', c.sub)); dl.appendChild(d);
    });
    return dl;
  }
  function ladderNode(rungs, unit) {
    const box = el('div', 'dv-ladder'); box.setAttribute('aria-label', 'Price ladder, highest first');
    const head = el('div', 'dv-ladhead'); head.append(el('span', null, 'Price ladder'), el('span', null, '₹ / unit'), el('span', null, unit ? `₹ for ${unit}` : 'Whole position'));
    const ol = el('ol');
    rungs.forEach(r => {
      const li = el('li'); li.dataset.kind = r.kind;
      const lab = el('span', 'dv-ladlbl'); lab.append(document.createTextNode(r.label), el('small', null, r.note || ''));
      const rv = el('span', 'num', r.rupees); rv.dataset.tone = r.tone || '';
      li.append(el('span', 'dv-rung'), lab, el('span', 'num', r.value), rv); ol.appendChild(li);
    });
    box.append(head, ol, el('p', 'dv-note', 'From the entry, before charges.'));
    return box;
  }
  function stepNode(st, row) {
    const n = el('section', 'dv-step'); n.dataset.state = st.state; n.dataset.step = st.id; n.tabIndex = -1;
    const h = el('div', 'dv-sthead'); h.append(el('span', 'dv-stn', String(st.n)), el('h3', null, st.title), tag(st.chip.text, st.chip.tone));
    n.appendChild(h);
    const plain = st.na ? null : plainOf(st, row);
    let host = n;
    if (plain) {
      const lead = el('p', 'dv-lead', plain.sentence); lead.dataset.testid = 'step-lead'; if (plain.warn) lead.dataset.tone = 'act';
      n.appendChild(lead);
      if (plain.cards || plain.ladder) {
        const g = el('div', 'dv-sumgrid');
        if (plain.cards) g.appendChild(keyCards(plain.cards));
        if (plain.ladder) g.appendChild(ladderNode(plain.ladder, plain.ladderUnit));
        n.appendChild(g);
      }
      if (plain.terms) {
        const tl = el('dl', 'dv-terms'); tl.setAttribute('aria-label', 'What these words mean');
        plain.terms.forEach(k => { const d = el('div'); d.append(el('dt', null, {R: 'R', tradeR: 'Trade R', stopAtEntry: 'Stop at entry', charges: 'Charges', maeMfe: 'MAE / MFE'}[k] || k), el('dd', null, F.PLAIN_TERMS[k])); tl.appendChild(d); });
        n.appendChild(tl);
      }
      if (st.lines.length || st.notes.length) {
        const det = el('details', 'dv-details'); const dkey = `${row.key}|${st.id}`;
        det.open = openDetails.has(dkey);
        det.addEventListener('toggle', () => { if (det.open) openDetails.add(dkey); else openDetails.delete(dkey); });
        det.appendChild(el('summary', null, 'Details: every figure, its basis and source'));
        n.appendChild(det); host = det;
      }
    }
    if (st.lines.length) {
      const dl = el('dl', 'dv-kv');
      st.lines.forEach(l => { const d = el('div'); const v = factText(l.v), dd = el('dd', null, v); if (v !== l.v) dd.title = l.v; dd.dataset.tone = l.tone || ''; d.append(el('dt', null, l.k), dd); dl.appendChild(d); });   // T-1512
      host.appendChild(dl);
    }
    st.notes.forEach(t => host.appendChild(el('p', 'dv-note', t)));
    if (learnOn() && M.STEP_LEARN[st.id] && !st.na) n.appendChild(el('p', 'dv-learn', M.STEP_LEARN[st.id]));   // Teaching pattern 4 (Learn mode)
    if (!plain?.ladder && st.bar && num(st.bar.stop) && num(st.bar.ltp) && num(st.bar.t1) && st.bar.t1 !== st.bar.stop) {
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
      const feedback = [...st.actions].reverse().map(act => actionFeedback.get(actionFeedbackKey(act))).find(Boolean);
      if (feedback) setText(state, feedback);
      a.appendChild(state); n.appendChild(a);
    }
    return n;
  }
  function actionButton(act, row, box, state) {
    if (act.id === 'ack') return btn(act.label, 'dv-btn-small', () => ackCritical(row.alerts.find(g => g.id === act.group), row, state));   // T-888: a CRITICAL clears its merged URGENT too
    if (act.id === 'snooze') return btn(act.label, 'dv-btn-small', () => doSnooze(row.alerts.find(g => g.id === act.group), act.minutes, row, state));
    if (act.id === 'approve') return btn(act.label || 'Track this trade', 'dv-btn-pri', () => decide(act.item, 'approve', '', state), act.title);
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
    if (act.id === 'open-idea') return btn(act.label, 'dv-btn-small', () => {   // 8 Oct: a lifecycle update links to its idea
      const hit = (deskModel?.rows || []).find(r => r.ideaId === act.ideaId && r.key !== row.key);
      if (hit) select(hit.key, {scroll: true}); else { showView('review'); window.MIA_DESK_REVIEW?.open?.('paper'); }
    }, 'Select the original idea (or open Review → Paper ideas)');
    if (act.id === 'adopt') return btn(act.label, 'dv-btn-pri dv-btn-small', () => adopt(row, act, state),
      'Track this exact matching idea against your open position; bookkeeping only, nothing is ordered');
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
  // T-1061 (owner 19 Oct, from the friend's confluence radar): the idea's setup score and each part as a bar (points of
  // its maximum), from the parts the engine stored with the idea. Read-only; the weights are UNCALIBRATED and say so.
  function scoreCard(row) {
    const s = row.idea && row.idea.score_parts;
    const parts = s && Array.isArray(s.parts) ? s.parts : [];
    if (!parts.length) return null;
    const card = el('section', 'dv-card dv-score'); card.dataset.testid = 'score-card';
    // T-1401 (owner 23 Oct: keep it, in plain words; T-1394: no score / rating wording): how the engine ranked the idea
    card.appendChild(el('h3', null, 'How the engine ranked this idea'));
    card.appendChild(el('p', 'dv-note', `Ranking points ${num(s.total) ? s.total.toFixed(1) : '—'} of 100: an ordering aid, not a rating and not advice`));
    parts.forEach(p => {
      const line = el('div', 'dv-scorerow'); line.dataset.part = p.id;
      const bar = el('span', 'dv-scorebar'), fill = el('i');
      fill.style.width = `${num(p.max) && p.max > 0 ? Math.max(0, Math.min(100, (p.points / p.max) * 100)) : 0}%`;
      bar.appendChild(fill);
      line.append(el('span', 'dv-scorelabel', p.label), bar, el('span', 'num', `${num(p.points) ? p.points.toFixed(1) : '—'} / ${p.max}`));
      card.appendChild(line);
    });
    card.appendChild(el('p', 'dv-note', s.basis || 'UNCALIBRATED weights'));
    return card;
  }
  function eventsCard(row) {
    const card = el('section', 'dv-card dv-eventscard'); card.appendChild(el('h3', null, "This row's events"));
    const items = [];
    // T-1270: a service kind (idea cancelled / monitoring failed) says what happened in plain words, not its inbox event type
    row.alerts.forEach(g => items.push({at: g.latest.event_at, tier: isAcked(g) ? 'acked' : g.tier, text: `${M.serviceAlertText(g.latest) || words(g.latest.event_type).toLowerCase()}${g.count > 1 ? ` ×${g.count}` : ''}${num(g.latest.price) ? ` at ${price(g.latest.price)}` : ''}`}));
    if (row.kind === 'position') items.push(...M.legEvents(row.src).filter(e => !items.some(i => i.at === e.at)));
    if (row.idea?.events) row.idea.events.forEach(e => items.push({at: e.at, tier: 'info', text: `${words(e.type).toLowerCase()}${num(e.price) ? ` at ${price(e.price)}` : ''}`}));
    items.sort((a, b) => tsOf(b.at) - tsOf(a.at));
    if (!items.length) { card.appendChild(el('p', 'dv-empty', 'No events for this row yet.')); return card; }
    const ol = el('ol', 'dv-events');
    items.slice(0, 40).forEach(i => { const li = el('li'); li.append(el('span', 'tm', hhmm(i.at)), el('span', `dv-g g-${i.tier}`), el('span', null, i.text)); ol.appendChild(li); });
    card.appendChild(ol);
    return card;
  }
  function contextCard(row) {   // R-089 market context from Insight (context-panel.js reads it, memoised); loaded on selection
    const card = el('section', 'dv-card dv-contextcard'); card.appendChild(el('h3', null, 'Market context (Insight)'));
    const c = row.kind === 'idea' ? M.levelsOfItem(row.src, row.idea).c : null;
    const symbol = c?.underlying || row.src.underlying || (row.kind === 'plan' || row.kind === 'watch' ? 'NIFTY' : row.kind === 'pick' ? row.symbol : null);
    // 9 Oct 2026 (user: "Market context (Insight)" with nothing under it): the card always says something. context-panel
    // keeps its block hidden until Insight answers, so the line below stays until the block is VISIBLE, and says
    // "unavailable: reason" when no answer came within CONTEXT_WAIT_MS of the card being on screen.
    const panel = window.MIA_CONTEXT?.evidence;
    // T-886 spec 3: one short line ("Context: loading…" / "Context: not available", T-1512 sentence case); the full sentence is its tooltip
    const say = state => { const t = F.contextText(state, symbol); setText(msg, state === 'loading' ? 'Context: loading…' : 'Context: not available'); msg.title = t; msg.dataset.state = state === 'loading' ? 'loading' : 'unavailable'; };
    const msg = el('p', 'dv-empty'); msg.dataset.testid = 'ctx-msg';
    say(!symbol ? 'nosymbol' : !panel ? 'nopanel' : 'loading');
    card.appendChild(msg);
    const block = symbol && panel ? panel({symbol, side: c?.option_type, strike: Number(c?.strike), action: 'BUY'}) : null;
    if (!block) { if (symbol && panel) say('none'); return card; }
    card.appendChild(block);
    const shown = () => { const v = block.querySelector('.ctx-block'); return Boolean(v && !v.hidden); };
    const sync = () => { msg.hidden = shown(); };
    new MutationObserver(sync).observe(block, {subtree: true, attributes: true, attributeFilter: ['hidden']});
    const giveUp = () => setTimeout(() => { if (!shown()) say('none'); sync(); }, CONTEXT_WAIT_MS);
    if (typeof IntersectionObserver === 'function') {
      const io = new IntersectionObserver(es => { if (es.some(e => e.isIntersecting)) { io.disconnect(); giveUp(); } });
      io.observe(card);
    } else giveUp();
    return card;
  }

  // ── actions (existing endpoints only; every write is a click) ────────────────────────────────────────────────────
  async function post(url, body) {
    const r = await fetch(url, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body || {})});
    let d = {}; try { d = await r.json(); } catch { /* empty body */ }
    if (!r.ok) throw new Error(typeof d.detail === 'string' ? d.detail : `HTTP ${r.status}`);
    return d;
  }
  // T-1348 audit: an ACTION alert on no row is acknowledged like a row's (alert-acks); never a CRITICAL one
  const ackLoose = () => (deskModel.looseOpen || []).filter(g => g.tier === 'action' && !isAcked(g))
    .forEach(g => doAck(g, {name: g.latest?.tradingsymbol || g.latest?.symbol || g.latest?.title || 'alert not on a row'}));
  async function doAck(g, row, state) {
    if (!g || readOnly()) return false;
    const pendingKey = `ack:${g.id}`;
    if (pendingSafeActions.has(pendingKey)) return false;
    pendingSafeActions.add(pendingKey);
    localAcks.add(g.id);
    const message = 'Acknowledged (the row stays; its glyph turns hollow).';
    actionFeedback.set(`ack:${g.id}`, message);
    if (state) setText(state, message);
    schedule();
    try {
      await post(`${API}/alerts/ack`, {key: g.id, symbol: row.name, kind: g.latest.event_type, tier: g.tier, source: 'desk-v2'});
      await window.MIA_ALERT_ACKS?.refresh?.();
      return true;
    } catch (e) {
      localAcks.delete(g.id);
      const message = `Acknowledge failed: ${e.message}`;
      actionFeedback.set(`ack:${g.id}`, message);
      if (state) setText(state, message);
      return false;
    } finally { pendingSafeActions.delete(pendingKey); schedule(); }
  }
  // T-888: a CRITICAL line is one line per event: its Acknowledge also acknowledges the alerts-fx line merged into it (the
  // same server key is not posted twice; a different key of the same event is)
  async function ackCritical(g, row, state) {
    if (!g || readOnly()) return;
    const merged = mergedFx(g), own = new Set([String(g.id), ...(g.ids || []).map(String)]);
    if (!await doAck(g, row, state)) return;   // the desk acknowledge failed: the URGENT side stays as it was
    merged.forEach(f => { try { window.MIA_ALERT_FX.ack(f.id, {server: !own.has(String(f.id))}); } catch { /* the desk line is acknowledged */ } });
  }
  async function doSnooze(g, minutes, row, state) {
    if (!g || g.tier === 'critical' || readOnly()) return;   // CRITICAL is never snoozed (the server refuses it too)
    const pendingKey = `snooze:${g.id}`;
    if (pendingSafeActions.has(pendingKey)) return;
    pendingSafeActions.add(pendingKey);
    localSnoozes.set(String(g.id), Date.now() + minutes * 60_000);
    const message = `Snoozed ${minutes} min.`;
    actionFeedback.set(`snooze:${g.id}`, message);
    if (state) setText(state, message);
    schedule();
    try {
      await post(`${API}/alerts/snooze`, {key: g.id, minutes, symbol: row.name, kind: g.latest.event_type, tier: g.tier, source: 'desk-v2'});
      await window.MIA_ALERT_ACKS?.refresh?.();
    } catch (e) {
      localSnoozes.delete(String(g.id));
      const message = `Snooze failed: ${e.message}`;
      actionFeedback.set(`snooze:${g.id}`, message);
      if (state) setText(state, message);
    } finally { pendingSafeActions.delete(pendingKey); schedule(); }
  }
  // 9 Oct (demo review): one decision request per item at a time. A double click used to send a second POST whose
  // 409 "Already APPROVED" overwrote the ✓ with a ✗, so a recorded approval looked failed.
  const deciding = new Set();
  async function decide(item, action, reason, state) {
    if (readOnly() || item.test) return;
    const id = String(item.event_id);
    if (deciding.has(id)) return;
    deciding.add(id);
    setText(state, '…');
    try {
      const d = await post(`${API}/inbox/${encodeURIComponent(item.event_id)}/${action}?mode=live`, {note: '', override_reason: reason || ''});
      setText(state, `✓ ${d.status || action.toUpperCase()} · recorded only, nothing is ordered${d.link ? ' · now in Approved · waiting' : ''}`);
      setTimeout(() => POLL.refreshNow(URLS.monitor), 800);
    } catch (e) {
      const m = /^Already (APPROVED|REJECTED|LAPSED)\b/.exec(e.message || '');
      setText(state, m ? `ℹ Already ${m[1]} (decided earlier; nothing changed) · nothing is ordered` : `✗ ${e.message}`);
      if (m) setTimeout(() => POLL.refreshNow(URLS.monitor), 300);
    } finally { deciding.delete(id); }
  }
  async function postLink(linkId, action, body, state) {
    if (readOnly()) return;
    const key = `link:${action}:${linkId}`, optimistic = `✓ ${words(action)} · bookkeeping only, nothing ordered`;
    actionFeedback.set(key, optimistic); setText(state, optimistic);
    try { const d = await post(`${API}/links/${encodeURIComponent(linkId)}/${action}?mode=live`, body); const message = `✓ ${words(d.state || action)} · bookkeeping only, nothing ordered`; actionFeedback.set(key, message); setText(state, message); setTimeout(() => POLL.refreshNow(URLS.monitor), 800); }
    catch (e) { const message = `${words(action)} failed: ${e.message}`; actionFeedback.set(key, message); setText(state, message); }
  }
  async function adopt(_row, act, state) {
    if (readOnly() || !act.ideaId || !act.positionId) return;
    const key = `adopt:${act.positionId}:${act.ideaId}`;
    setText(state, 'Checking the match…');
    const payload = {idea_id: act.ideaId, position_id: act.positionId};
    try {
      await post(`${API}/links/adopt?mode=live`, payload);
      const message = '✓ adopted after entry · bookkeeping only, nothing ordered';
      actionFeedback.set(key, message); setText(state, message);
      setTimeout(() => POLL.refreshNow(URLS.monitor), 800);
    } catch (e) {
      const override = /Adoption needs an override reason \(at least (\d+) characters\)/i.exec(e.message || '');
      if (override) {
        const reason = window.prompt(`Why adopt despite the risk gate? (at least ${override[1]} characters)`);
        if (reason && reason.trim().length >= Number(override[1])) {
          try {
            await post(`${API}/links/adopt?mode=live`, {...payload, override_reason: reason.trim()});
            const message = '✓ adopted after entry · override recorded · nothing ordered';
            actionFeedback.set(key, message); setText(state, message);
            setTimeout(() => POLL.refreshNow(URLS.monitor), 800);
            return;
          } catch (retryError) {
            e = retryError;
          }
        } else if (reason !== null) {
          e = new Error(`Override reason needs at least ${override[1]} characters.`);
        } else {
          setText(state, 'Adoption cancelled; nothing changed.');
          return;
        }
      }
      const message = `Track with this plan failed: ${e.message}`;
      actionFeedback.set(key, message); setText(state, message);
    }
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
    if (row.kind === 'paper') return {entry: s.entry, stop: s.stop, targets: s.targets || []};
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
  function openChart(rowOverride) {
    const row = rowOverride && rowOverride.key ? rowOverride : rowOf(ui.selected);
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
          localization: {locale: 'en-IN', timeFormatter: t => F.ist(new Date(Number(t) * 1000))}});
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
      if (clearFlash()) { ev.preventDefault(); return; }   // T-886: Esc clears the flashed card first
      if (boxCtx && boxCtx.openId && caseCol.contains(boxCtx.grid)) { const id = boxCtx.openId; openBox(null); boxCtx.faces.get(id)?.head?.focus({preventScroll: true}); ev.preventDefault(); return; }   // T-611: Esc closes the open step first
      if (document.body.classList.contains('dv-case-open')) { document.body.classList.remove('dv-case-open'); return; }
      if (caseCol.contains(document.activeElement)) { list.focus(); return; }
      return;
    }
    if (!overlay.hidden) return;   // while the chart is open, only Esc acts
    if (ui.view === 'review') { if (k === '?') { togglePop(); ev.preventDefault(); } return; }   // desk keys act on the Desk only
    if (ui.gPending && /^[1-6]$/.test(k)) {
      ui.gPending = false;
      const lane = M.lanesInOrder(deskModel, navOrder())[Number(k) - 1];   // T-606: numbered in display order
      if (lane && ui.folds[lane.id]) toggleFold(lane.id, true);
      const first = lane?.rows[0]; if (first) select(first.key, {scroll: true});
      ev.preventDefault(); return;
    }
    ui.gPending = false;
    if (/^[1-7]$/.test(k) && factCtx && caseCol.contains(factCtx.host)) {   // T-886: keys 1-7 bring that step's card into view and flash it
      if (flashCard(STEP_IDS[Number(k) - 1])) ev.preventDefault();
      return;
    }
    if (/^[1-7]$/.test(k) && boxCtx && caseCol.contains(boxCtx.grid)) {   // T-611.2: keys 1-7 open / close that step of the case file
      const st = boxCtx.faces.has(['alert', 'idea', 'evidence', 'risk', 'decision', 'trade', 'outcome'][Number(k) - 1]) ? ['alert', 'idea', 'evidence', 'risk', 'decision', 'trade', 'outcome'][Number(k) - 1] : null;
      if (st) { toggleBox(st); ev.preventDefault(); }
      return;
    }
    const row = ui.selected ? deskModel.byKey.get(ui.selected) : null;
    const handled = () => ev.preventDefault();
    if (k === 'j' || k === 'ArrowDown') { if (document.activeElement === list || !caseCol.contains(document.activeElement)) { select(M.neighbour(deskModel, ui.selected, 1, navOrder()), {scroll: true}); handled(); } }
    else if (k === 'k' || k === 'ArrowUp') { if (document.activeElement === list || !caseCol.contains(document.activeElement)) { select(M.neighbour(deskModel, ui.selected, -1, navOrder()), {scroll: true}); handled(); } }
    else if (k === 'Enter' && (document.activeElement === list || document.activeElement === document.body)) { caseCol.querySelector('.dv-ticket .dv-hdec button:not([disabled]), .dv-ticket .dv-acts button, .dv-boxhead, .dv-boxchip')?.focus(); handled(); }   // T-886: the ticket's first action
    else if (k === 'a' && row) { const g = row.alerts.find(x => !isAcked(x) && (x.tier === 'critical' || x.tier === 'action')); if (g) ackCritical(g, row); handled(); }
    else if (k === 'A') { deskModel.rows.forEach(r => r.alerts.filter(g => g.tier === 'action' && !isAcked(g)).forEach(g => doAck(g, r))); ackLoose(); handled(); }   // never CRITICAL
    else if (k === 's' && row) { const g = row.alerts.find(x => !isAcked(x) && x.tier === 'action'); if (g) doSnooze(g, 15, row); handled(); }
    else if (k === 'c' && row?.symbol) { copyText(row.symbol, () => {}); handled(); }
    else if ((k === 'f' || k === 'F') && row) { openChart(); handled(); }
    else if (k === 'g') { ui.gPending = true; setTimeout(() => { ui.gPending = false; }, 1500); }
    else if (k === '?') { togglePop(); handled(); }
  });

  // age labels and the clock: text only, once a second
  setInterval(() => { if (!document.hidden && deskModel) renderKpis(Date.now()); }, 60000);   // T-1445: the KPI ages move once a minute, never every second
  window.addEventListener('resize', () => schedule());
  // The API desk-review.js and desk-tour.js use (read-only views of the state; every write stays a click on this page).
  const deskApi = {API, POLL, F, M, readOnly, copyText, symbolBits, setTest, showView, openChart, select: (key, o) => { showView('desk'); select(key, o || {scroll: true}); },
    data: () => data, src: () => srcBundle(), model: () => deskModel, alertCap, closedRows: () => (deskModel ? deskModel.closedRows || [] : []),   // T-612: closed legs are Review-only
    tourSlot, kpis: kpiHost, helpBtn, viewSeg, listCol, caseCol};
  window.MIA_DESK_V2 = {stats, state: ui, select, openChart, closeChart, render: (force = true) => render(force), focusAlert, model: () => deskModel, poller: () => POLL.stats(), push: () => ({...pushStats, stream: POLL.events ? POLL.events.stats() : null}), api: deskApi, showView, holdForCss};
  render(true);
})();
