"use strict";
// T-337: "Today's game plan" - the pre-market routine (backdrop, risk budget in words, calendar flags, watch plan with
// "if price does X then Y" lines, yesterday's recap, before-you-trade checklist) at the TOP of the Orchestrator page.
// DECISION SUPPORT ONLY: nothing here is an order, an approval or an alert. One same-origin endpoint, GET
// /api/orchestrator/premarket-plan (built server-side from data the Orchestrator already holds; no Kite call). The panel
// is open by default only before 09:15 IST (server session mode, clock as fallback) and collapsed otherwise. Rows are
// persistent DOM nodes patched in place (no row is created, moved or removed by a refresh), refresh every 60 s while the
// tab is visible. Server text is written with textContent only; nothing is stored in the browser.
(() => {
  const root = document.getElementById('plan-panel');
  if (!root) return;
  const API = '/api/orchestrator/premarket-plan';
  const MODE_API = '/api/orchestrator/session/mode';
  const POLL_MS = 60000;
  const INDICES = ['NIFTY', 'BANKNIFTY'];
  const SLOTS = 5, SCAN_SLOTS = 3;
  const el = (tag, cls, text) => { const n = document.createElement(tag); if (cls) n.className = cls; if (text !== undefined) n.textContent = text; return n; };
  const num = v => typeof v === 'number' && Number.isFinite(v);
  const arr = v => Array.isArray(v) ? v : [];
  const fmt = (v, d = 2) => num(v) ? v.toLocaleString('en-IN', {maximumFractionDigits: d}) : null;
  const signed = (v, d = 2) => num(v) ? `${v > 0 ? '+' : v < 0 ? '−' : ''}${Math.abs(v).toLocaleString('en-IN', {maximumFractionDigits: d})}` : null;
  const rs = v => num(v) ? `Rs ${Math.round(v).toLocaleString('en-IN')}` : null;
  const setText = (node, text) => { if (node.textContent !== text) node.textContent = text; };
  const setTitle = (node, text) => { if (text) node.title = text; else node.removeAttribute('title'); };
  // A value or a dash that carries the reason it is unknown as its tooltip and a visible class.
  const put = (node, value, reason) => {
    const known = value !== null && value !== undefined && value !== '';
    setText(node, known ? String(value) : '—');
    node.classList.toggle('pl-null', !known);
    setTitle(node, known ? '' : (reason || 'unknown'));
  };
  const setHidden = (node, hidden) => { if (node.hidden !== hidden) node.hidden = hidden; };
  const reasonOf = (block, key) => (block && block.reasons && block.reasons[key]) || null;

  // -- skeleton (built once) -----------------------------------------------------------------------------------------
  root.className = 'mon-section pl-panel';
  root.setAttribute('aria-label', "Today's game plan");
  const summary = el('summary', 'pl-summary');
  const title = el('span', 'pl-title', "Today's game plan");
  const label = el('span', 'pl-label', 'Decision support - not orders');
  label.title = 'Built from data the Orchestrator already holds. Nothing here is an approval, an alert or an order; trigger lines only restate existing levels.';
  const badge = el('span', 'pl-badge pl-badge-na', 'LOADING');
  const meta = el('span', 'pl-meta', '');
  summary.append(title, label, badge, meta);
  const body = el('div', 'pl-body');
  const status = el('p', 'pl-status', '');
  status.setAttribute('role', 'status');
  status.hidden = true;
  const grid = el('div', 'pl-grid');
  body.append(status, grid);
  root.append(summary, body);

  const section = (name, titleText) => {
    const box = el('section', `pl-sec pl-sec-${name}`);
    const h = el('h4', 'pl-h', titleText);
    box.append(h);
    grid.append(box);
    return box;
  };

  // (a) backdrop
  const secBack = section('backdrop', 'Market backdrop');
  const idxRows = {};
  const IDX_LABEL = {spot: 'Spot', pdc: 'PDC', pdh: 'PDH', pdl: 'PDL', vs: 'vs PDC', gap: 'Gap', pcr: 'PCR', maxpain: 'Max pain', support: 'Support', resistance: 'Resist.'};
  const idxHead = el('div', 'pl-idx pl-idx-head');
  ['Index', 'Spot', 'PDC', 'PDH', 'PDL', 'vs PDC', 'Gap', 'PCR', 'Max pain', 'Support', 'Resistance'].forEach(t => idxHead.append(el('span', 'pl-c', t)));
  secBack.append(idxHead);
  INDICES.forEach(sym => {
    const row = el('div', 'pl-idx');
    const cells = {};
    ['symbol', 'spot', 'pdc', 'pdh', 'pdl', 'vs', 'gap', 'pcr', 'maxpain', 'support', 'resistance'].forEach(k => { cells[k] = el('span', 'pl-c pl-num'); cells[k].setAttribute('data-label', IDX_LABEL[k] || ''); row.append(cells[k]); });
    cells.symbol.textContent = sym;
    cells.symbol.className = 'pl-c pl-sym';
    secBack.append(row);
    idxRows[sym] = cells;
  });
  const backLine = el('p', 'pl-line');
  const regimeSpan = el('span', 'pl-chip'), vixSpan = el('span', 'pl-chip'), srcSpan = el('span', 'pl-dim');
  backLine.append(regimeSpan, vixSpan, srcSpan);
  secBack.append(backLine);

  // (b) risk
  const secRisk = section('risk', "Today's risk budget");
  const riskWords = el('p', 'pl-words');
  const riskLine = el('p', 'pl-line');
  const riskEq = el('span', 'pl-chip'), riskR = el('span', 'pl-chip');
  riskLine.append(riskEq, riskR);
  secRisk.append(riskWords, riskLine);

  // (c) calendar
  const secCal = section('calendar', 'Calendar flags');
  const calEvents = el('p', 'pl-line'), calBan = el('p', 'pl-line'), calHol = el('p', 'pl-line');
  secCal.append(calEvents, calBan, calHol);

  // (e) yesterday
  const secYes = section('yesterday', "Yesterday's recap");
  const yesLine = el('p', 'pl-words'), yesLine2 = el('p', 'pl-line');
  secYes.append(yesLine, yesLine2);

  // (f) checklist - fixed slots keyed by id
  const secChk = section('checklist', 'Before you trade');
  const chkList = el('ul', 'pl-chk');
  const CHK_IDS = ['kite', 'go_no_go', 'engine', 'session', 'quiet'];
  const chkRows = {};
  CHK_IDS.forEach(id => {
    const li = el('li', 'pl-chk-row pl-st-unknown');
    const mark = el('span', 'pl-mark', '?'), name = el('span', 'pl-chk-name', ''), detail = el('span', 'pl-chk-detail', '');
    li.append(mark, name, detail);
    chkList.append(li);
    chkRows[id] = {li, mark, name, detail};
  });
  secChk.append(chkList);

  // (d) watch plan - SLOTS persistent rows per list
  const secWatch = section('watch', 'Watch plan');
  const pair = el('div', 'pl-pair');
  const makeList = (heading, count, host) => {
    const wrap = el('div', 'pl-list');
    const h = el('h5', 'pl-lh', heading);
    const note = el('p', 'pl-dim pl-listnote');
    wrap.append(h, note);
    const slots = [];
    for (let i = 0; i < count; i += 1) {
      const row = el('div', 'pl-w');
      row.hidden = true;
      const head = el('div', 'pl-whead');
      const sym = el('span', 'pl-sym'), side = el('span', 'pl-side'), lv = el('span', 'pl-num pl-levels'), tags = el('span', 'pl-dim pl-tags');
      head.append(sym, side, lv, tags);
      const lines = [el('div', 'pl-if')];   // first trigger line visible; the rest ride in the row's tooltip (keeps the panel short)
      row.append(head, ...lines);
      wrap.append(row);
      slots.push({row, sym, side, lv, tags, lines});
    }
    (host || secWatch).append(wrap);
    return {wrap, note, slots};
  };
  const lists = {picks: makeList("Today's picks (existing board)", SLOTS), rising: makeList('Scanner: top rising', SCAN_SLOTS, pair), falling: makeList('Scanner: top falling', SCAN_SLOTS, pair)};
  secWatch.append(pair);
  const foot = el('p', 'pl-foot', '');
  body.append(foot);

  // -- patching ------------------------------------------------------------------------------------------------------
  const patchPlan = plan => {
    const bd = plan.backdrop || {};
    INDICES.forEach(sym => {
      const d = (bd.indices || {})[sym] || {}, c = idxRows[sym];
      put(c.spot, fmt(d.spot), reasonOf(d, 'spot')); put(c.pdc, fmt(d.pdc), reasonOf(d, 'pdc'));
      put(c.pdh, fmt(d.pdh), reasonOf(d, 'pdh')); put(c.pdl, fmt(d.pdl), reasonOf(d, 'pdl'));
      put(c.vs, num(d.spot_vs_pdc_pct) ? `${signed(d.spot_vs_pdc_pct)}%` : null, reasonOf(d, 'spot_vs_pdc_pct'));
      put(c.gap, num(d.gap_pct) ? `${signed(d.gap_pct)}%` : null, reasonOf(d, 'gap_pct'));
      put(c.pcr, num(d.pcr) ? fmt(d.pcr) : null, reasonOf(d, 'pcr'));
      if (num(d.pcr) && d.pcr_band) setTitle(c.pcr, String(d.pcr_band).toLowerCase().replaceAll('_', ' '));
      put(c.maxpain, fmt(d.max_pain, 0), reasonOf(d, 'max_pain'));
      put(c.support, d.support_wall && num(d.support_wall.strike) ? fmt(d.support_wall.strike, 0) : null, reasonOf(d, 'support_wall'));
      put(c.resistance, d.resistance_wall && num(d.resistance_wall.strike) ? fmt(d.resistance_wall.strike, 0) : null, reasonOf(d, 'resistance_wall'));
    });
    const rg = bd.regime || {}, vx = bd.india_vix || {};
    setText(regimeSpan, `Regime ${rg.canonical ? String(rg.canonical).replaceAll('_', ' ') : '—'}`);
    regimeSpan.classList.toggle('pl-null', !rg.canonical); setTitle(regimeSpan, rg.canonical ? `Native label ${rg.native || '?'} as of ${rg.as_of || '?'}` : reasonOf(rg, 'canonical'));
    setText(vixSpan, `India VIX ${num(vx.value) ? fmt(vx.value) : '—'}`);
    vixSpan.classList.toggle('pl-null', !num(vx.value)); setTitle(vixSpan, num(vx.value) ? '' : reasonOf(vx, 'value'));
    const nifty = (bd.indices || {}).NIFTY || {};
    setText(srcSpan, nifty.source ? `Options data: ${nifty.source}${nifty.stale ? ' (stale)' : ''}` : '');

    const rk = plan.risk || {};
    setText(riskWords, rk.words ? `Personal guardrails (advisory, not enforced by the system): ${rk.words}` : 'Personal guardrails unknown (advisory).');
    put(riskEq, num(rk.equity) ? `Equity ${rs(rk.equity)}` : 'equity unknown', reasonOf(rk, 'equity'));
    riskEq.classList.toggle('pl-null', !num(rk.equity)); if (!num(rk.equity)) { setText(riskEq, 'Equity unknown'); setTitle(riskEq, reasonOf(rk, 'equity')); }
    setText(riskR, num(rk.one_r_rupees) ? `1R = ${rs(rk.one_r_rupees)}${rk.risk_pct_confirmed === false ? ' (risk % not confirmed)' : ''}` : '1R unknown');
    riskR.classList.toggle('pl-null', !num(rk.one_r_rupees)); setTitle(riskR, num(rk.one_r_rupees) ? '' : reasonOf(rk, 'one_r_rupees'));

    const cal = plan.calendar || {};
    const ev = arr(cal.events_today);
    setText(calEvents, ev.length ? `Events today: ${ev.map(e => `${e.kind} ${e.label}${arr(e.symbols).length ? ' (' + e.symbols.join(', ') + ')' : ''}`).join('; ')}` : 'Events today: none listed');
    setTitle(calEvents, ev.length ? '' : cal.events_reason);
    if (cal.fno_ban === null || cal.fno_ban === undefined) { setText(calBan, 'F&O ban list: unknown'); setTitle(calBan, reasonOf(cal, 'fno_ban')); }
    else { setText(calBan, arr(cal.fno_ban).length ? `F&O ban today: ${cal.fno_ban.join(', ')}` : 'F&O ban today: none'); setTitle(calBan, ''); }
    if (cal.holiday_adjacent === null || cal.holiday_adjacent === undefined) { setText(calHol, 'Holiday-adjacent: unknown'); setTitle(calHol, reasonOf(cal, 'holiday_adjacent')); }
    else { setText(calHol, arr(cal.holiday_adjacent).length ? `${cal.holiday_adjacent.join('; ')}` : 'Holiday-adjacent: no'); setTitle(calHol, ''); }

    const y = plan.yesterday || {}, yc = y.counts;
    if (yc) {
      setText(yesLine, `${y.session || 'Last session'}: ${yc.triggered || 0} triggered, ${yc.t1_before_stop || 0} hit target 1, ${yc.stop_first || 0} stopped, ${yc.open || 0} open, ${yc.not_entered || 0} not entered`);
      setText(yesLine2, num(y.total_r) ? `Total ${signed(y.total_r)}R over ${y.r_known} settled trade${y.r_known === 1 ? '' : 's'}` : `R unknown: ${reasonOf(y, 'total_r') || 'not computable'}`);
    } else {
      setText(yesLine, "Last session's outcomes: unknown"); setText(yesLine2, reasonOf(y, 'counts') || '');
    }
    arr(plan.checklist).forEach(item => {
      const row = chkRows[item.id];
      if (!row) return;
      const st = String(item.state || 'UNKNOWN').toLowerCase();
      setClassName(row.li, `pl-chk-row pl-st-${st}`);
      setText(row.mark, {ok: '✓', block: '✗', warn: '!', info: 'i', unknown: '?'}[st] || '?');
      setText(row.name, item.label || item.id); setText(row.detail, item.detail || '');
    });

    const w = plan.watch || {};
    const sides = s => String(s || '');
    const fill = (list, rows, reason, kind) => {
      setText(list.note, rows.length ? '' : (reason || 'none right now'));
      setHidden(list.note, rows.length > 0);
      list.slots.forEach((slot, i) => {
        const r = rows[i];
        setHidden(slot.row, !r);
        if (!r) return;
        setText(slot.sym, r.symbol || '?');
        if (kind === 'picks') {
          setText(slot.side, sides(r.side));
          setText(slot.lv, `entry ${fmt(r.entry) || '—'} · stop ${fmt(r.stop) || '—'} · T1 ${fmt(arr(r.targets)[0]) || '—'}${num(r.rr_t1) ? ' · RR ' + fmt(r.rr_t1, 1) : ''}`);
        } else {
          setText(slot.side, `${num(r.change_pct) ? signed(r.change_pct) + '%' : ''}${r.banned ? ' F&O BAN' : ''}`.trim());
          setText(slot.lv, `LTP ${fmt(r.ltp) || '—'} · PDH ${fmt(r.pdh) || '—'} · PDL ${fmt(r.pdl) || '—'}`);
        }
        setText(slot.tags, arr(r.tags).map(t => String(t).replaceAll('_', ' ').toLowerCase()).join(', '));
        slot.lines.forEach((ln, j) => { const t = arr(r.triggers)[j]; setText(ln, t || ''); setHidden(ln, !t); });
        setTitle(slot.row, arr(r.triggers).slice(1).join(' '));
      });
    };
    fill(lists.picks, arr(w.picks), reasonOf(w, 'picks'), 'picks');
    fill(lists.rising, arr(w.rising), reasonOf(w, 'scanner'), 'scan');
    fill(lists.falling, arr(w.falling), reasonOf(w, 'scanner'), 'scan');
    setText(foot, `${plan.label || 'Decision support - not orders'} · as of ${plan.as_of ? new Date(plan.as_of).toLocaleTimeString('en-IN', {timeZone: 'Asia/Kolkata', hour12: false, hour: '2-digit', minute: '2-digit'}) : '?'} IST`);
  };
  const setClassName = (node, cls) => { if (node.className !== cls) node.className = cls; };

  // -- state line ----------------------------------------------------------------------------------------------------
  const setState = (kind, text, detail) => {
    setClassName(badge, `pl-badge pl-badge-${kind}`);
    setText(badge, text);
    setText(status, detail || '');
    setHidden(status, !detail);
    setHidden(grid, kind === 'missing' || kind === 'error' ? true : false);
    setHidden(foot, kind === 'missing' || kind === 'error');
  };

  // -- load ----------------------------------------------------------------------------------------------------------
  let inflight = false;
  const istMinutes = () => {
    const p = new Intl.DateTimeFormat('en-GB', {timeZone: 'Asia/Kolkata', hour: '2-digit', minute: '2-digit', hourCycle: 'h23', weekday: 'short'}).formatToParts(new Date());
    const g = t => (p.find(x => x.type === t) || {}).value;
    return {mins: Number(g('hour')) * 60 + Number(g('minute')), weekend: ['Sat', 'Sun'].includes(g('weekday'))};
  };
  async function decideInitialOpen() {
    let preOpen = null;
    try {
      const r = await fetch(MODE_API, {cache: 'no-store'});
      if (r.ok) { const m = await r.json(); if (m && typeof m.mode === 'string' && m.mode !== 'UNKNOWN') preOpen = m.mode === 'PRE_OPEN'; }
    } catch { /* clock fallback below */ }
    if (preOpen === null) { const c = istMinutes(); preOpen = !c.weekend && c.mins < 9 * 60 + 15; }
    root.open = preOpen;
  }
  async function load() {
    if (inflight) return;
    inflight = true;
    try {
      const response = await fetch(API, {cache: 'no-store'});
      if (response.status === 404) { setState('missing', 'NOT AVAILABLE', "Game plan not available in this build (the Orchestrator has no /premarket-plan endpoint)."); return; }
      if (!response.ok) throw new Error(String(response.status));
      const plan = await response.json();
      if (!plan || plan.schema !== 'premarket_plan/1') throw new Error('shape');
      patchPlan(plan);
      const unknowns = (plan.checklist || []).filter(c => c.state === 'UNKNOWN' || c.state === 'BLOCK').length;
      setState(unknowns ? 'warn' : 'good', unknowns ? `${unknowns} to check` : 'READY', '');
      setText(meta, plan.session ? `${plan.session} · ${plan.session_mode || 'mode unknown'}` : '');
    } catch {
      setState('error', 'ERROR', 'Game plan could not be loaded. It will retry in a minute.');
    } finally { inflight = false; }
  }
  const tick = async () => { if (document.hidden) return; await load(); };
  setState('na', 'LOADING', '');

  // Mount at the TOP of the desk's left column, above Active trades; until the desk exists it stays where index.html put it.
  function mount() {
    const left = document.querySelector('.desk-left');
    const active = left && left.querySelector('.mon-active');
    if (!left || !active) return false;
    if (active.previousElementSibling !== root) active.before(root);
    return true;
  }
  if (!mount()) {
    let tries = 0;
    const retry = setInterval(() => { tries += 1; if (mount() || tries > 20) clearInterval(retry); }, 500);
  }
  root.hidden = false;
  root.open = false;
  decideInitialOpen();
  tick();
  setInterval(tick, POLL_MS);
  document.addEventListener('visibilitychange', () => { if (!document.hidden) tick(); });
  window.MIA_PLAN = {poll: load};
})();
