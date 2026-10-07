"use strict";
// T-389.12 Review view of desk v2 (docs/designs/T-389-orchestrator-desk-redesign.md sections 4 and 16). Desk | Review in the
// strip switches to it. Everything the old layout offers outside the desk lanes lives here, built on the EXISTING endpoints
// and panels: session outcomes, your closed trades (what happened, what to learn), alert history + CSV, day replay, TEST
// runs, paper ideas, scanner, markets (manual watch), diagnostics and operations. A section is built when first opened and
// its sources poll only while it is shown (shared desk-poll.js keys, so a source another panel already polls costs nothing).
// Charts open only on demand. Decision support only: nothing here approves, orders or hides anything. Server text is
// written with textContent only. Loaded after desk-v2.js; it does nothing unless desk v2 calls show().
(function (root) {
  const SECTIONS = Object.freeze([
    {id: 'outcomes', title: 'Session outcomes', blurb: 'Every idea MIA triggered on a session and how it ended (paper, 1 lot, after costs where known).'},
    {id: 'closed', title: 'Your closed trades', blurb: 'What happened and what to learn, from your own fills and rules. Not advice.'},
    {id: 'alerts', title: 'Alert history', blurb: 'Every alert today, including grouped, capped and snoozed ones. CSV for study.'},
    {id: 'replay', title: 'Day replay', blurb: 'NIFTY day replay from Kite candles against the recorded decisions. The chart opens when you load a session.'},
    {id: 'test', title: 'TEST runs', blurb: 'Historical replay of recorded sessions: TEST data, never forwarded, never approvable.'},
    {id: 'paper', title: 'Paper ideas', blurb: 'MIA\'s recorded rule ideas (paper), the watchlist and the daily scan. Not your trades.'},
    {id: 'scanner', title: 'Scanner', blurb: 'Rising / falling stocks and price-action tags; per-stock indicators. UNPROVEN, observe-only, not alerts.'},
    {id: 'markets', title: 'Markets (watch)', blurb: 'Manual watch charts for an index, a stock or a listed contract. Watching is never approval.'},
    {id: 'diagnostics', title: 'Diagnostics', blurb: 'Signal engine, the decision engine\'s evidence cards and the decision audit trail.'},
    {id: 'operations', title: 'Operations', blurb: 'Release readiness, service health, after-close batches and service performance.'},
    {id: 'map', title: 'Where things moved', blurb: 'Every part of the old layout and its place in desk v2.'},
  ]);
  // Old layout -> desk v2. `where` is a Review section id or 'desk' (lanes, case file, strip, banner, ? menu).
  const MAP = Object.freeze([
    ['Brand "Orchestrator" and the two-row top bar', 'desk', 'strip (one row); tab title "Orchestrator desk"'],
    ['Tabs Triggered / Markets / Replay / Evidence / Operations', 'desk', 'Desk | Review switch in the strip'],
    ['NIFTY, BANKNIFTY, session mode, IST clock', 'desk', 'strip (spot greyed "frozen" in the closing auction; VIX added)'],
    ['Refresh button, refreshed-ago, countdown', 'desk', 'strip ↻ and its time'],
    ['Risk meter (loss / trades)', 'desk', 'strip: Day P&L (fills, gross) and realised net · open risk · daily budget used (GET /risk-day)'],
    ['Provider badges Zerodha / Insight', 'desk', 'strip: Kite quote age · Insight status'],
    ['SHADOW mode badge', 'desk', 'strip: SHADOW · forwarding · no orders'],
    ['Learn menu, Learn mode, tour, discipline sheet', 'desk', '? menu (Learn mode, Take the tour, glossary); discipline facts in steps 4 and 6'],
    ['Sound, density, Alerts/day cap', 'desk', '? menu (the same controls, moved)'],
    ['Demo / SIMULATED banner', 'desk', 'banner slot, hatched'],
    ['Stale-price banner', 'desk', 'banner slot, amber; step 6 "as of"'],
    ['Trade monitor heading, segment F&O / Stocks', 'desk', 'list header segment F&O | Stocks | All'],
    ['Live / Test data toggle', 'desk', 'strip Live | TEST data'],
    ['Active trades table (name, side, qty, LTP, P&L, stop, T1, verdict, last alert)', 'desk', 'lane My trades + case file step 6'],
    ['Closed today', 'desk', 'lane Done today; step 7 and Review › Your closed trades'],
    ['Approved, waiting (I took this / Skip)', 'desk', 'lane Approved · waiting; step 6'],
    ['Approval queue rows, chips, Blocked, Held, show more', 'desk', 'lane To approve (chips; "+N more (older)")'],
    ['Approval card (quote, sizing, gate, backtest, Insight, reasons, invalidation, notification text, override)', 'desk', 'case header and steps 2-5; side card market context'],
    ['TEST backlog in the queue', 'desk', 'TEST data mode (hatched rows, never approvable)'],
    ['Queue history (decided today)', 'desk', 'lane Done today'],
    ['Early-exit warning text', 'desk', 'steps 1 and 6'],
    ['Alerts feed rows, info summary, Ack, snooze menu', 'desk', 'row marks, "this row\'s events", Info filter; Acknowledge / Snooze in step 1; a, s keys'],
    ['Acknowledge all', 'desk', 'Shift+A (ACTION only; CRITICAL one by one)'],
    ['Flood-mode note and grouping', 'desk', 'flood line above the lanes (ACTION grouped by type)'],
    ['"N more alerts today (cap reached)" line', 'desk', 'To approve: "+N more today (cap reached)"'],
    ['Alert load meter', 'desk', 'strip Load pill'],
    ['Chart dock', 'desk', 'chart overlay on demand (F / Open chart)'],
    ['Game plan (pre-market plan)', 'desk', 'Watching: Today\'s plan'],
    ['Today\'s picks', 'desk', 'Watching: picks (5 fixed slots)'],
    ['Observed signals', 'desk', 'Watching: observed'],
    ['Market context (Insight)', 'desk', 'case file side card'],
    ['Session outcomes panel', 'outcomes', 'date picker, totals, by family, failures by reason, rows with detail'],
    ['Alert history + Download CSV', 'alerts', 'same table and the same CSV export'],
    ['Replay tab: NIFTY day replay, timeframe, slider, Download report', 'replay', 'the same panel; loads on your click only'],
    ['Run test replay and the replay report', 'test', 'Run, report, then TEST data on the desk'],
    ['MIA ideas (paper): live, history, Untracked, Short stock ideas, sector / cap chips', 'paper', 'tables with the same toggles; chart on demand'],
    ['Watchlist & pending setups, daily-scan approaching', 'paper', 'pending and daily-scan lists'],
    ['Scanner + indicators', 'scanner', 'rising / falling lists, filters, indicators on click'],
    ['Markets tab: watch controls, sample charts, option-alert workspace, personal and related charts', 'markets', 'the same panel; charts on your click only'],
    ['Signal engine strip + "Signals today"', 'diagnostics', 'engine health and today\'s signals with their conditions'],
    ['Evidence tab: regime, direction, technical snapshot, breadth, trade setup', 'diagnostics', 'the same cards'],
    ['Decision audit trail', 'diagnostics', 'the same table'],
    ['Session testing & alert release (release readiness)', 'operations', 'the same panel'],
    ['Service health bar', 'operations', 'the same chips'],
    ['Service performance, after-close batch health, Run performance batch, recent records', 'operations', 'the same panel and button'],
  ]);
  if (typeof module !== 'undefined' && module.exports) { module.exports = {SECTIONS, MAP}; return; }
  if (!root) return;

  const KEY = 'mia.desk.review';   // last opened section: a per-viewer convenience only
  const el = (tag, cls, text) => { const n = document.createElement(tag); if (cls) n.className = cls; if (text !== undefined && text !== null) n.textContent = text; return n; };
  const btn = (text, cls, onClick, title) => { const b = el('button', `dv-btn ${cls || ''}`.trim(), text); b.type = 'button'; if (title) b.title = title; if (onClick) b.addEventListener('click', onClick); return b; };
  const tag = (text, tone) => el('span', `dv-tag t-${tone || 'mute'}`, text);
  const num = v => typeof v === 'number' && Number.isFinite(v);
  const pref = () => { try { return localStorage.getItem(KEY); } catch { return null; } };
  const setPref = v => { try { localStorage.setItem(KEY, v); } catch { /* preference only */ } };
  function kvList(pairs) {
    const dl = el('dl', 'dv-kv');
    pairs.forEach(p => { const d = el('div'); const dd = el('dd', null, p.v); dd.dataset.tone = p.tone || ''; d.append(el('dt', null, p.k), dd); dl.appendChild(d); });
    return dl;
  }
  function table(headers, rows, cls) {
    const wrap = el('div', 'dv-rtablewrap'), t = el('table', `dv-rtable ${cls || ''}`.trim()), th = el('thead'), tr = el('tr');
    headers.forEach(h => tr.appendChild(el('th', null, h)));
    th.appendChild(tr);
    const tb = el('tbody');
    rows.forEach(r => { const row = el('tr'); r.forEach(c => { const td = el('td'); if (c instanceof Node) td.appendChild(c); else td.textContent = c == null ? '—' : String(c); row.appendChild(td); }); tb.appendChild(row); });
    t.append(th, tb); wrap.appendChild(t);
    return wrap;
  }
  const head = (pane, title, blurb) => { pane.append(el('h2', 'dv-rh', title), el('p', 'dv-note', blurb)); };
  // Old panels are reused as they are: moved into Review (its scripts keep running and keep their element ids), or copied
  // without ids for the read-only cards (the scripts keep filling the originals; the copy refreshes while shown).
  function copyOf(node) {
    if (!node) return null;
    const c = node.cloneNode(true);
    c.hidden = false; c.removeAttribute('id');
    c.querySelectorAll('[id]').forEach(n => n.removeAttribute('id'));
    return c;
  }

  let host = null, api = null, nav = null, pane = null, current = null, stopCurrent = null;
  function show(h, a) {
    api = a;
    if (host !== h) build(h);
    open(current || pref() || 'outcomes');
  }
  function hide() { if (stopCurrent) { try { stopCurrent(); } catch { /* ignore */ } stopCurrent = null; } }
  function build(h) {
    host = h;
    nav = el('nav', 'dv-rnav'); nav.setAttribute('aria-label', 'Review sections');
    SECTIONS.forEach(s => { const b = btn(s.title, 'dv-rnavbtn', () => open(s.id), s.blurb); b.dataset.section = s.id; nav.appendChild(b); });
    pane = el('div', 'dv-rpane'); pane.tabIndex = -1;
    host.replaceChildren(nav, pane);
  }
  const BUILDERS = {};
  function open(id) {
    if (!SECTIONS.some(s => s.id === id)) id = 'outcomes';
    hide();
    current = id; setPref(id);
    [...nav.children].forEach(b => b.setAttribute('aria-pressed', String(b.dataset.section === id)));
    const s = SECTIONS.find(x => x.id === id);
    const box = el('section', 'dv-rsec'); box.dataset.section = id;
    head(box, s.title, s.blurb);
    pane.replaceChildren(box);
    pane.scrollTop = 0;
    try { stopCurrent = BUILDERS[id](box, api) || null; } catch (e) { box.appendChild(el('p', 'dv-empty', `This section could not be built (${e.message}).`)); }
  }

  // ── Session outcomes (outcomes-panel.js endpoint: GET /session-outcomes?date=) ────────────────────────────────────────
  const OUTCOME = {T1_BEFORE_STOP: ['T1 before stop', 'info'], STOP_FIRST: ['Stop first', 'crit'], EXPIRED: ['Expired', 'act'], OPEN: ['Open', 'mute'], NOT_ENTERED: ['Not entered', 'mute']};
  BUILDERS.outcomes = (box, a) => {
    const {F} = a;
    const tools = el('div', 'dv-rtools'), date = el('input'); date.type = 'date'; date.value = F.todayIst(); date.setAttribute('aria-label', 'Session date');
    const status = el('p', 'dv-note'); status.setAttribute('role', 'status');
    const body = el('div');
    let stop = null, url = null;
    const signed = (v, d, u) => (num(v) ? `${v > 0 ? '+' : v < 0 ? '−' : ''}${Math.abs(v).toLocaleString('en-IN', {minimumFractionDigits: d, maximumFractionDigits: d})}${u || ''}` : '—');
    const paint = d => {
      const s = d.summary || {}, k = s.counts || {};
      const ex = Object.entries(s.excluded_from_live || {});
      const kids = [];
      if (ex.length) kids.push(el('p', 'dv-banner is-test', `${ex.map(([p, n]) => `${n} ${p}`).join(' · ')} row(s) below are NOT live and are excluded from the totals.`));
      kids.push(kvList([{k: 'Triggered', v: String(k.triggered || 0)}, {k: 'T1 before stop', v: String(k.t1_before_stop || 0)}, {k: 'Stop first', v: String(k.stop_first || 0)},
        {k: 'Expired', v: String(k.expired || 0)}, {k: 'Open', v: String(k.open || 0)}, {k: 'Not entered', v: String(k.not_entered || 0)},
        {k: 'Win rate', v: num(s.win_rate) ? `${Math.round(s.win_rate * 100)}%` : '—'},
        {k: 'Net ₹ 1 lot (after costs)', v: num(s.net_rupees_1_lot) ? `${signed(s.net_rupees_1_lot, 0)} (known for ${s.rupees_known ?? '?'} of ${k.entered ?? '?'})` : '—'}]));
      const fam = Object.entries(s.by_family || {}), why = Object.entries(s.by_reason || {});
      kids.push(kvList([{k: 'By family', v: fam.length ? fam.map(([f, b]) => `${F.words(f)}: ${b.t1} T1 · ${b.stop_first} stop · ${b.expired} expired · ${b.open} open`).join(' | ') : 'none yet'},
        {k: 'Failures by reason', v: why.length ? why.map(([c, n]) => `${F.words(c)}: ${n}`).join(' · ') : 'none'}]));
      const items = Array.isArray(d.items) ? d.items : [];
      if (!items.length) kids.push(el('p', 'dv-empty', 'No ideas triggered on this session.'));
      const list = el('div', 'dv-rlist');
      items.forEach(r => {
        const det = el('details', 'dv-ritem'); const sum = el('summary');
        const out = OUTCOME[r.outcome] || [F.words(r.outcome), 'mute'];
        sum.append(el('span', 'num', F.hhmm(r.entry_at || r.triggered_at)), el('strong', null, r.tradingsymbol || r.symbol || '—'), el('span', null, F.words(r.family) || '—'),
          el('span', 'num', `${F.price(r.entry)} / ${F.price(r.stop)} / ${F.price((r.targets || [])[0])}`), tag(out[0], out[1]), el('span', 'num', signed(r.r_multiple, 2, ' R')),
          el('span', 'num', num(r.net_rupees_1_lot) ? `₹ ${signed(r.net_rupees_1_lot, 0)}` : '₹ —'));
        if (r.provenance && r.provenance !== 'LIVE') sum.appendChild(tag(r.provenance, 'test'));
        det.appendChild(sum);
        const g = r.gates || {};
        det.appendChild(kvList([{k: 'Regime', v: F.words(r.regime_label || r.regime?.market_regime) || 'not recorded'},
          {k: 'Backtest gate', v: g.backtest ? [g.backtest.verdict, g.backtest.code, g.backtest.mode && `(${g.backtest.mode})`].filter(Boolean).join(' ') : 'not recorded'},
          {k: 'Risk gate at entry', v: g.risk ? [g.risk.verdict, (g.risk.failed || []).length ? `failed ${g.risk.failed.join(', ')}` : null].filter(Boolean).join(' · ') : 'not recorded'},
          {k: 'Targets · lot', v: `${(r.targets || []).map(F.price).join(' / ') || '—'} · lot ${num(r.lot_size) ? r.lot_size : '—'}`},
          {k: 'Excursion (paper)', v: `best ${signed(r.mfe_r, 2, ' R')} · worst ${signed(r.mae_r, 2, ' R')}`},
          ...(r.failure_code ? [{k: 'Why it failed', v: `${F.words(r.failure_code)}: ${r.failure_reason || ''}`, tone: 'act'}] : []),
          {k: 'Rupees, 1 lot', v: num(r.net_rupees_1_lot) ? `gross ${signed(r.gross_rupees_1_lot, 2)} − costs ${F.price(r.costs_rupees_1_lot)} = ${signed(r.net_rupees_1_lot, 2)}` : 'not computable from the stored evidence'}]));
        list.appendChild(det);
      });
      kids.push(list);
      body.replaceChildren(...kids);
      status.textContent = `Session ${d.session || date.value} · updated ${F.hhmm(d.as_of)} IST · ${d.note || ''} Decision support · outcome record · not orders.`;
    };
    const fail = e => { status.textContent = /404/.test(String(e?.message)) ? 'Session outcomes not available in this build.' : `Could not refresh session outcomes (${e?.message || 'network'}); the last data stays shown.`; };
    const sub = () => { if (stop) stop(); url = `${a.API}/session-outcomes?date=${encodeURIComponent(date.value || F.todayIst())}`; stop = a.POLL.subscribe(url, 30000, paint, fail); };
    date.addEventListener('change', sub);
    tools.append(el('label', null, 'Session '), date, btn('Refresh', 'dv-btn-small', () => a.POLL.refreshNow(url)));
    box.append(tools, status, body);
    sub();
    return () => { if (stop) stop(); };
  };

  // ── Your closed trades: "what happened, what to learn" (desk-model closedReview, from the desk's own data) ──────────────
  BUILDERS.closed = (box, a) => {
    const list = el('div', 'dv-rlist');
    box.appendChild(el('p', 'dv-note', 'Only checks MarketMind can measure from your own Kite fills and your rules. A check whose input is missing says UNAVAILABLE with the reason. No generic tips, no advice.'));
    box.appendChild(list);
    let sig = '';
    const paint = () => {
      const rows = a.closedRows(), src = a.src(), now = Date.now();
      const reviews = rows.map(r => ({r, rv: a.M.closedReview(r, src, {now})}));
      const s = JSON.stringify(reviews.map(({r, rv}) => [r.key, rv.lines]));
      if (s === sig) return;
      sig = s;
      if (!rows.length) { list.replaceChildren(el('p', 'dv-empty', 'No trade of yours closed today (from your Kite fills).')); return; }
      list.replaceChildren(...reviews.map(({r, rv}) => {
        const det = el('details', 'dv-ritem'); det.open = rows.length <= 3;
        const sum = el('summary');
        sum.append(el('strong', null, r.name), el('span', 'num', r.sub), el('span', 'num', r.metric), tag(rv.badge.text, rv.badge.tone));
        det.append(sum, kvList(rv.lines), el('p', 'dv-note', rv.note));
        det.appendChild(btn('Open on the desk', 'dv-btn-small', () => a.select(r.key), 'Select this trade in Done today (its case file has the same review in step 7)'));
        return det;
      }));
    };
    paint();
    const t = setInterval(() => { if (!document.hidden) paint(); }, 5000);
    return () => clearInterval(t);
  };

  // ── Alert history (alert-acks.js endpoint and CSV; the same source key, so no second poll) ─────────────────────────────
  BUILDERS.alerts = (box, a) => {
    const {F} = a;
    const day = F.todayIst();
    const csv = el('a', 'dv-btn dv-btn-small', 'Download CSV'); csv.href = `${a.API}/alerts/history.csv?date=${encodeURIComponent(day)}`; csv.setAttribute('download', '');
    const cap = el('span', 'dv-note');
    const status = el('p', 'dv-note'); status.setAttribute('role', 'status');
    const body = el('div');
    const tools = el('div', 'dv-rtools'); tools.append(csv, cap);
    box.append(tools, status, body);
    const shownAs = r => [r.shown && 'shown', r.collapsed && 'collapsed', r.capped && 'capped', r.acked && 'acked', r.snoozed && 'snoozed'].filter(Boolean).join(' · ') || 'recorded';
    const paint = d => {
      const items = d?.items || [];
      const c = a.alertCap();
      cap.textContent = `Alerts/day cap: ${c ? c : 'no cap'} (change it in the ? menu; your own-trade alerts are never capped)`;
      status.textContent = `Today: ${d?.count ?? items.length} · critical ${d?.by_tier?.critical ?? 0} · action ${d?.by_tier?.action ?? 0} · info ${d?.by_tier?.info ?? 0}. Study data: every alert generated today.`;
      body.replaceChildren(items.length ? table(['Time', 'Tier', 'Type', 'Symbol', 'Shown as', 'Summary'],
        items.map(r => [F.hhmm(r.event_at), r.tier, F.words(r.event_type).toLowerCase(), r.name || r.tradingsymbol || r.symbol || '—', shownAs(r), r.summary || ''])) : el('p', 'dv-empty', 'No alerts recorded today yet.'));
    };
    const load = async () => {
      const r = await fetch(`${a.API}/alerts/history?date=${encodeURIComponent(F.todayIst())}`, {cache: 'no-store', headers: {Accept: 'application/json'}});
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      return r.json();
    };
    const stop = a.POLL.subscribe(`${a.API}/alerts/history`, 60000, paint, e => { status.textContent = `Alert history unavailable (${e?.message || 'network'}).`; }, {load});
    a.POLL.refreshNow(`${a.API}/alerts/history`);
    return stop;
  };

  // ── Day replay (replay-view.js: the same panel, moved; loads only when you press Load) ─────────────────────────────────
  BUILDERS.replay = box => {
    const panel = document.querySelector('.replay-panel');
    if (!panel) { box.appendChild(el('p', 'dv-empty', 'Day replay is not available in this build.')); return null; }
    if (!panel.dataset.dvMoved) {
      panel.dataset.dvMoved = '1';
      const summary = document.getElementById('replay-summary'), date = document.getElementById('replay-date');
      if (summary && /first open this tab/.test(summary.textContent)) summary.textContent = 'Pick a session date and press "Load session from Kite". The chart opens then (on demand); nothing loads by itself.';
      if (date && !date.value) {
        const d = new Date(Date.now() - 86400000);
        while ([0, 6].includes(d.getUTCDay())) d.setUTCDate(d.getUTCDate() - 1);
        date.value = d.toISOString().slice(0, 10);
      }
    }
    panel.hidden = false;
    panel.classList.add('dv-moved');
    box.appendChild(panel);
    return () => { panel.hidden = true; document.getElementById('app')?.appendChild(panel); };   // back to its home, kept for the next visit
  };

  // ── TEST runs (ideas-view.js endpoints: /test-mode, POST /replay/ideas, /replay/ideas/report) ───────────────────────────
  BUILDERS.test = (box, a) => {
    const info = el('div'), report = el('div'), state = el('p', 'dv-note'); state.setAttribute('role', 'status');
    const run = btn('▶ Run test replay', 'dv-btn-pri dv-btn-small', null, 'Replays the recorded sessions (TEST data, never forwarded, never approvable), then shows them on the desk');
    const showBtn = btn('Show TEST data on the desk', 'dv-btn-small', () => { a.setTest(true); a.showView('desk'); });
    const paintInfo = () => {
      const t = a.data().testMode;
      info.replaceChildren(kvList([{k: 'Test mode', v: t ? `${t.enabled ? 'enabled' : 'disabled'}${t.active ? ' · active' : ''} · ${t.label || ''}` : 'UNAVAILABLE (/test-mode not loaded)'},
        {k: 'Sessions', v: (t?.replay?.default_sessions || []).join(', ') || '—'}]));
      const ro = a.readOnly();
      run.disabled = ro || !t?.enabled || !t?.active;
      run.title = ro ? 'Read-only here: run it on the desk PC' : !t?.enabled ? 'Test mode is disabled on this machine' : !t?.active ? 'Test mode is not active (replay data not ready)' : run.title;
      showBtn.disabled = !t?.enabled;
    };
    const loadReport = async () => {
      try {
        const r = await fetch(`${a.API}/replay/ideas/report`, {cache: 'no-store'});
        if (r.status === 404) { report.replaceChildren(el('p', 'dv-empty', 'No replay report yet. Run the test replay.')); return; }
        if (!r.ok) throw new Error(`HTTP ${r.status}`);
        const d = await r.json(), v = d.validation || {};
        const fmt = o => Object.entries(o || {}).sort(([x], [y]) => x.localeCompare(y)).map(([k, n]) => `${a.F.words(k).toLowerCase()} ${n}`).join(' · ') || '—';
        const total = Object.values(d.new_ideas_per_session || {}).reduce((x, y) => x + y, 0);
        const ref = d.reference_comparison || [];
        report.replaceChildren(el('h3', 'dv-rh3', 'Last replay report (TEST DATA)'), kvList([{k: 'Sessions', v: (d.sessions || []).join(', ')}, {k: 'Stocks with data', v: String(d.symbols_with_data ?? '—')},
          {k: 'Ideas', v: String(total)}, {k: 'Reference alerts reproduced', v: `${ref.filter(x => x.reproduced).length} / ${ref.length}`},
          {k: 'Missed triggers', v: String((v.missed_triggers || []).length)}, {k: 'New ideas per session', v: fmt(d.new_ideas_per_session)}, {k: 'Outcomes', v: fmt(d.outcomes)},
          {k: 'Point-in-time problems · duplicates', v: `${(v.point_in_time_and_ordering_problems || []).length} · ${(v.duplicate_ideas || []).length}`}]));
      } catch (e) { report.replaceChildren(el('p', 'dv-empty', `Replay report unavailable (${e.message}).`)); }
    };
    run.addEventListener('click', async () => {
      if (run.disabled) return;
      run.disabled = true; state.textContent = 'Running the replay…';
      try {
        const r = await fetch(`${a.API}/replay/ideas`, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({sessions: a.data().testMode?.replay?.default_sessions || []})});
        let d = {}; try { d = await r.json(); } catch { /* empty */ }
        if (!r.ok) throw new Error(typeof d.detail === 'string' ? d.detail : `HTTP ${r.status}`);
        state.textContent = 'Replay finished: TEST data only, never forwarded. Press "Show TEST data on the desk".';
        loadReport();
      } catch (e) { state.textContent = `Replay failed: ${e.message}`; } finally { paintInfo(); }
    });
    const tools = el('div', 'dv-rtools'); tools.append(run, showBtn);
    box.append(info, tools, state, report);
    paintInfo(); loadReport();
    const t = setInterval(paintInfo, 5000);
    return () => clearInterval(t);
  };

  // ── Paper ideas (ideas-view.js endpoints: /ideas, /ideas/top, /ideas/stock-profiles) ──────────────────────────────────
  BUILDERS.paper = (box, a) => {
    const {F} = a;
    const st = {segment: 'FNO', untracked: false, shorts: false, history: false, ideas: null, top: null, profiles: new Map(), err: null};
    try { st.shorts = localStorage.getItem('ideas-show-shorts') === '1'; } catch { /* preference only */ }
    const tools = el('div', 'dv-rtools'), body = el('div');
    const seg = el('span', 'dv-seg');
    [['FNO', 'F&O'], ['STOCK', 'Stocks']].forEach(([id, label]) => { const b = el('button', null, label); b.type = 'button'; b.dataset.id = id; b.addEventListener('click', () => { st.segment = id; paint(); }); seg.appendChild(b); });
    const check = (label, title, key, onChange) => { const l = el('label', 'dv-check'); const i = el('input'); i.type = 'checkbox'; i.checked = st[key]; i.addEventListener('change', () => { st[key] = i.checked; onChange(); }); l.title = title; l.append(i, document.createTextNode(` ${label}`)); return l; };
    tools.append(seg, check('Untracked', 'Also show MIA paper ideas not yet sent to the Trade Tracker', 'untracked', () => resub()),
      check('Short stock ideas', 'SELL ideas on stocks mean short selling (intraday only, unlimited risk if the price rises). Hidden by default.', 'shorts', () => { try { localStorage.setItem('ideas-show-shorts', st.shorts ? '1' : '0'); } catch { /* preference only */ } paint(); }),
      check('History', 'Closed, target, stop, expired and invalid-contract ideas, with the reason', 'history', () => paint()));
    box.append(tools, body);
    const seg0 = i => i.segment || (i.kind === 'OPTION' ? 'FNO' : 'STOCK');
    const triggered = i => (i.events || []).some(e => e.type === 'ACTIVATED' || e.type === 'NEW_IDEA');
    const shortStock = i => i.kind !== 'OPTION' && String(i.side || '').toUpperCase() === 'SELL';
    const nameOf = i => a.M.displayName(i.contract, i.symbol);
    const chartBtn = i => btn('Chart', 'dv-btn-small', () => a.openChart({key: `paper:${i.idea_id}`, kind: 'paper', name: nameOf(i), ideaId: i.idea_id, symbol: i.contract?.tradingsymbol || i.symbol,
      exchange: i.contract ? 'NFO' : 'NSE', src: i, test: false}), 'Reference only: opens the chart overlay (on demand)');
    async function profiles(symbols) {
      const want = [...new Set(symbols)].filter(s => s && !st.profiles.has(s)).slice(0, 150);
      if (!want.length) return;
      try { const r = await fetch(`${a.API}/ideas/stock-profiles?symbols=${encodeURIComponent(want.join(','))}`); if (r.ok) { const d = await r.json(); Object.entries(d.profiles || {}).forEach(([s, p]) => st.profiles.set(s, p)); want.forEach(s => { if (!st.profiles.has(s)) st.profiles.set(s, null); }); paint(); } } catch { /* chips say unknown */ }
    }
    function paint() {
      [...seg.children].forEach(b => b.setAttribute('aria-pressed', String(b.dataset.id === st.segment)));
      if (st.err && !st.ideas) { body.replaceChildren(el('p', 'dv-empty', `Paper ideas unavailable (${st.err}).`)); return; }
      if (!st.ideas) { body.replaceChildren(el('p', 'dv-empty', 'Loading…')); return; }
      const all = st.ideas.filter(i => seg0(i) === st.segment && (st.shorts || !shortStock(i)));
      const trig = all.filter(triggered), pend = all.filter(i => !triggered(i));
      const live = trig.filter(i => i.status === 'ACTIVE'), hist = trig.filter(i => i.status !== 'ACTIVE');
      const hiddenShorts = st.ideas.filter(i => seg0(i) === st.segment && shortStock(i)).length;
      const row = i => {
        const p = st.profiles.get(String(i.symbol || '').toUpperCase());
        return [F.hhmm(i.entry_at || i.events?.[0]?.at), nameOf(i), i.kind === 'OPTION' ? 'BUY' : (i.side || '—'), F.words(i.status), `${F.price(i.entry)} / ${F.price(i.stop)} / ${F.price((i.targets || [])[0])}`,
          F.words(i.family) || '—', st.segment === 'STOCK' ? `${p?.industry || 'sector —'} · ${p?.cap_bucket ? `${p.cap_bucket} cap` : 'cap bucket unknown'}` : (i.contract_reason || F.words(i.events?.at(-1)?.type) || '—'), chartBtn(i)];
      };
      const headers = ['Time', 'Instrument', 'Side', 'Status', 'Entry / Stop / T1', 'Family', st.segment === 'STOCK' ? 'Sector · cap' : 'Last event', ''];
      const kids = [el('p', 'dv-note', 'Recorded ideas, not broker executions and not your trades. UNPROVEN rule matches.'),
        el('h3', 'dv-rh3', `Triggered (paper) · ${live.length} open`), live.length ? table(headers, live.map(row)) : el('p', 'dv-empty', 'No open paper ideas in this segment.')];
      if (st.history) kids.push(el('h3', 'dv-rh3', `History (paper) · ${hist.length}`), hist.length ? table(headers, hist.map(row)) : el('p', 'dv-empty', 'No paper ideas in history.'));
      kids.push(el('h3', 'dv-rh3', `Watchlist & pending (paper) · ${pend.length}`), pend.length ? table(headers, pend.map(row)) : el('p', 'dv-empty', 'Nothing pending on watch.'));
      const appr = ['buy', 'sell'].flatMap(k => (st.top?.stocks?.[k] || []).filter(r => r.status === 'APPROACHING'));
      if (st.segment === 'STOCK') kids.push(el('h3', 'dv-rh3', `Daily scan: approaching · ${appr.length}${st.top?.scan?.as_of ? ` (scan ${F.stamp(st.top.scan.as_of)})` : ''}`),
        appr.length ? table(['Symbol', 'Side', 'Status', 'Level', 'Why'], appr.map(r => [r.symbol, r.side || '—', F.words(r.status), F.price(r.trigger ?? r.level ?? r.entry), (r.reasons || []).slice(0, 2).join(' · ')])) : el('p', 'dv-empty', st.top ? 'No approaching setups in the last daily scan.' : 'Daily scan unavailable.'));
      if (hiddenShorts && !st.shorts) kids.push(el('p', 'dv-note', `${hiddenShorts} short (SELL) stock idea(s) hidden: tick "Short stock ideas" to show.`));
      body.replaceChildren(...kids);
      if (st.segment === 'STOCK') profiles(all.map(i => String(i.symbol || '').toUpperCase()));
    }
    let stopIdeas = null;
    function resub() {
      if (stopIdeas) stopIdeas();
      st.ideas = null; paint();
      // with Untracked off this is the SAME source key the desk already polls (no extra request)
      stopIdeas = a.POLL.subscribe(`${a.API}/ideas?mode=live&limit=400&notified_only=${!st.untracked}`, 60000, d => { st.ideas = d?.items || []; st.err = null; paint(); }, e => { st.err = e?.message || 'network'; paint(); });
    }
    const stopTop = a.POLL.subscribe(`${a.API}/ideas/top?n=10`, 60000, d => { st.top = d; paint(); }, () => { st.top = null; });
    resub();
    return () => { if (stopIdeas) stopIdeas(); stopTop(); };
  };

  // ── Scanner (scanner-panel.js endpoints: /scanner, /indicators/{symbol}) ──────────────────────────────────────────────
  BUILDERS.scanner = (box, a) => {
    const {F} = a;
    const TAG = {BREAKOUT_PDH: 'Breakout PDH', BREAKDOWN_PDL: 'Breakdown PDL', ORB_UP: 'ORB up', ORB_DOWN: 'ORB down', INSIDE: 'Inside day', GAP_UP: 'Gap up', GAP_DOWN: 'Gap down'};
    const tagsOf = r => (Array.isArray(r.tags) ? r.tags : r.tag ? [r.tag] : []);
    const FILTERS = [['all', 'All', () => true], ['breakouts', 'Breakouts', r => tagsOf(r).some(t => t === 'BREAKOUT_PDH' || t === 'ORB_UP')],
      ['breakdowns', 'Breakdowns', r => tagsOf(r).some(t => t === 'BREAKDOWN_PDL' || t === 'ORB_DOWN')], ['gapup', 'Gap up', r => tagsOf(r).includes('GAP_UP')], ['gapdown', 'Gap down', r => tagsOf(r).includes('GAP_DOWN')]];
    let filter = 'all', data = null, sym = null, stopInd = null;
    const pct = (v, d = 2) => (num(v) ? `${v > 0 ? '+' : v < 0 ? '−' : ''}${Math.abs(v).toFixed(d)}%` : '—');
    const status = el('p', 'dv-note'); status.setAttribute('role', 'status');
    const chips = el('div', 'dv-rtools'), lists = el('div', 'dv-rcols'), ind = el('div'), note = el('p', 'dv-note');
    FILTERS.forEach(([id, label]) => { const b = el('button', 'dv-chip', label); b.type = 'button'; b.dataset.id = id; b.addEventListener('click', () => { filter = id; paint(); }); chips.appendChild(b); });
    box.append(el('p', 'dv-note', 'UNPROVEN · observe-only · not alerts. Rising / falling = change from the previous close; thresholds are UNCALIBRATED configuration values.'), status, chips, lists, note, ind);
    function paint() {
      [...chips.children].forEach(b => b.setAttribute('aria-pressed', String(b.dataset.id === filter)));
      if (!data) return;
      const test = FILTERS.find(f => f[0] === filter)[2];
      const c = data.counts || {};
      status.textContent = data.engine === 'UNREACHABLE' ? 'Signal engine unreachable: no scan is running; nothing below is live.'
        : `${data.stale ? 'STALE · ' : data.session_open === false ? 'MARKET CLOSED · ' : ''}as of ${F.hhmm(data.as_of)} IST · ${data.ticking ?? '—'} of ${data.universe ?? '—'} stocks ticking · rising ${c.rising ?? '—'} · falling ${c.falling ?? '—'} · breakouts ${c.breakout ?? '—'} · breakdowns ${c.breakdown ?? '—'}`;
      const side = key => {
        const rows = (data[key] || []).filter(r => r && r.symbol && test(r));
        const sec = el('section'); sec.appendChild(el('h3', 'dv-rh3', `${key === 'rising' ? 'Rising' : 'Falling'} · ${rows.length}`));
        sec.appendChild(rows.length ? table(['Symbol', 'LTP', '% chg', 'Gap', 'vs PDH / PDL', 'Tag', 'Rel vol', ''], rows.map(r => [r.symbol, F.price(r.ltp), pct(r.change_pct), pct(r.gap_pct, 1),
          num(r.ltp) && num(r.pdh) && r.ltp > r.pdh ? `▲ PDH ${pct((r.ltp / r.pdh - 1) * 100, 1)}` : num(r.ltp) && num(r.pdl) && r.ltp < r.pdl ? `▼ PDL ${pct((r.ltp / r.pdl - 1) * 100, 1)}` : num(r.pdh) ? 'inside range' : '—',
          r.tag ? (TAG[r.tag] || F.words(r.tag)) : '—', num(r.rel_volume) ? `${r.rel_volume.toFixed(1)}×` : '—', btn('Indicators', 'dv-btn-small', () => pick(r.symbol))])) : el('p', 'dv-empty', `No ${key} stock matches.`));
        return sec;
      };
      lists.replaceChildren(side('rising'), side('falling'));
      const t = data.thresholds;
      note.textContent = t ? `Rising ≥ +${t.min_move_pct}% / falling ≤ −${t.min_move_pct}% · strong ≥ ${t.strong_move_pct}% · gap ≥ ${t.gap_min_pct}% · opening range ${t.orb_minutes} min · top ${t.top_n} each side. UNCALIBRATED defaults, not alerts.` : '';
    }
    function paintInd(d) {
      const tfs = ['5m', '15m', '60m'], rowsDef = [['Close', 'close'], ['EMA 9', 'ema9'], ['EMA 21', 'ema21'], ['EMA 44', 'ema44'], ['EMA 200', 'ema200'], ['RSI 14', 'rsi14'], ['ATR 14', 'atr14'], ['VWAP (session)', 'vwap']];
      const p = d.price || {};
      const rules = ['ce', 'pe'].map(s => { const r = (d.rules || {})[s] || {}; return {k: `${s.toUpperCase()} rule ${r.state ? F.words(r.state) : '—'}`, v: (r.conditions || []).map(c => `${c.ok === true ? '✓' : c.ok === false ? '✗' : '?'} ${c.label || c.id}`).join(' · ') || 'no conditions reported'}; });
      ind.replaceChildren(el('h3', 'dv-rh3', `Indicators · ${d.symbol || sym} · as of ${F.hhmm(d.as_of)} IST`),
        kvList([{k: 'LTP · PDC · PDH · PDL', v: `${F.price(p.ltp)} · ${F.price(p.pdc)} · ${F.price(p.pdh)} · ${F.price(p.pdl)}`}, {k: '% chg · gap', v: `${pct(p.change_pct)} · ${pct(p.gap_pct, 1)}`}, ...rules]),
        table(['', ...tfs.map(tf => ((d.warm || {})[tf] === false ? `${tf} · warming up` : tf))], rowsDef.map(([label, key]) => [label, ...tfs.map(tf => { const v = ((d.tf || {})[tf] || {})[key]; return num(v) ? (key === 'rsi14' ? v.toFixed(1) : F.price(v)) : '—'; })])),
        el('p', 'dv-note', 'Values from closed bars only. Display only: the rule conditions are the signal engine\'s.'));
    }
    function pick(s) {
      sym = s; if (stopInd) stopInd();
      ind.replaceChildren(el('p', 'dv-note', `Loading indicators for ${s}…`));
      stopInd = a.POLL.subscribe(`${a.API}/indicators/${encodeURIComponent(s)}`, 15000, paintInd, e => { ind.replaceChildren(el('p', 'dv-empty', `No indicator data for ${s} (${e?.message || 'network'}).`)); });
    }
    const stop = a.POLL.subscribe(`${a.API}/scanner`, 15000, d => { data = d; paint(); }, e => { status.textContent = /404|501/.test(String(e?.message)) ? 'Scanner not available in this build.' : `The Orchestrator could not be reached (${e?.message}); the last data, if any, is not current.`; });
    paint();
    return () => { stop(); if (stopInd) stopInd(); };
  };

  // ── Markets (workspace.js / option-alerts.js / related-charts.js: the same panel, moved; charts on your click) ───────────
  BUILDERS.markets = box => {
    const panel = document.querySelector('.markets-panel');
    if (!panel) { box.appendChild(el('p', 'dv-empty', 'Markets (watch) is not available in this build.')); return null; }
    root.MIA_DV_WATCH = true;   // index.html lets "Watch chart" / "Add contract" through from now on (they were held back at load)
    panel.hidden = false; panel.classList.add('dv-moved');
    box.append(el('p', 'dv-note', 'WATCH ONLY: a watched chart is never a trade approval. Charts open when you press Watch chart / Add contract or open a panel below.'), panel);
    return () => { panel.hidden = true; document.getElementById('app')?.appendChild(panel); };
  };

  // ── Diagnostics: signal engine (engine-strip.js source), evidence cards and audit trail (dashboard.js keeps filling them) ─
  BUILDERS.diagnostics = (box, a) => {
    const {F} = a;
    const eng = el('div'), cards = el('div', 'dv-rcopy');
    box.append(el('h3', 'dv-rh3', 'Signal engine'), eng, el('h3', 'dv-rh3', 'Decision engine evidence and audit trail'), cards);
    const paintEngine = d => {
      const h = d?.health || {}, s = h.signals_today || {}, sig = d?.signals || {};
      const observe = (h.mode || sig.mode) !== 'submit';
      const rows = (sig.signals || []).map(r => {
        const det = el('details', 'dv-ritem'), sum = el('summary', null, `${F.hhmm(r.bar_open)} · ${r.symbol} ${r.side} · ${String(r.status).toUpperCase()} · trigger ${F.price(r.trigger_close)} · invalidation ${F.price(r.invalidation)}`);
        det.append(sum, kvList([...(r.reason ? [{k: 'Reason', v: r.reason}] : []), ...(r.would_be ? [{k: 'If submit were on', v: `${r.would_be.status}${r.would_be.reason ? `: ${r.would_be.reason}` : ''}`}] : []),
          ...(r.conditions || []).map(c => ({k: c.label || c.id, v: `${c.ok === true ? '✓ met' : c.ok === false ? '✗ not met' : '? unknown'}${c.value != null ? ` (value ${c.value}, threshold ${c.threshold})` : ''}`, tone: c.ok === false ? 'crit' : c.ok === true ? 'ok' : 'act'})),
          {k: 'Config · signal', v: `${r.config_hash || '—'} · ${r.signal_id}`}]));
        return det;
      });
      eng.replaceChildren(kvList([{k: 'Status', v: `${h.status || 'DISABLED'}${h.reason ? ` · ${h.reason}` : ''}`, tone: h.status === 'READY' ? '' : 'act'},
        {k: 'Last tick · symbols', v: `${num(h.last_tick_age_s) ? `${h.last_tick_age_s.toFixed(1)} s` : '—'} · ${h.symbols?.ticking ?? 0}/${h.symbols?.subscribed ?? 0}`},
        {k: 'Signals today', v: `${s.observed ?? 0} observed · ${s.submitted ?? 0} submitted · mode ${observe ? 'OBSERVE' : 'SUBMIT'} · ${observe ? 'UNPROVEN · observe-only' : 'UNPROVEN · UNCALIBRATED'}`}]),
      ...(rows.length ? rows : [el('p', 'dv-empty', 'No signals yet today. No alert is better than a false alarm.')]));
    };
    const stopEng = a.POLL.subscribe('/api/orchestrator/signal-engine', 30000, paintEngine, () => paintEngine({health: {status: 'DISABLED', reason: 'ORCHESTRATOR_UNREACHABLE'}}));
    const copy = () => {
      const app = document.getElementById('app');
      const nodes = [app?.querySelector('.intel-grid'), app?.querySelector('.setup-panel'), app?.querySelector('.audit-section')].map(copyOf).filter(Boolean);
      cards.replaceChildren(...(nodes.length ? nodes : [el('p', 'dv-empty', 'Evidence cards are not available in this build.')]));
    };
    copy();
    const t = setInterval(() => { if (!document.hidden) copy(); }, 10000);
    return () => { stopEng(); clearInterval(t); };
  };

  // ── Operations: release readiness, health, batches, performance (release-ui.js, dashboard.js, operations.js) ─────────────
  BUILDERS.operations = (box, a) => {
    const cards = el('div', 'dv-rcopy');
    box.appendChild(cards);
    const copy = () => {
      const app = document.getElementById('app');
      const open = new Map([...cards.querySelectorAll('details')].map((d, i) => [i, d.open]));
      const src = [document.getElementById('release-readiness'), app?.querySelector('.health-bar'), app?.querySelector('.operations-report')];
      const nodes = src.map(n => {
        const c = copyOf(n);
        if (!c) return null;
        const b = c.querySelector('button');
        if (n.classList.contains('operations-report') && b) {   // the copy's button presses the original (operations.js owns it)
          if (a.readOnly()) b.remove();
          else b.addEventListener('click', () => { const o = n.querySelector('button'); if (o && !o.disabled) { o.click(); b.disabled = true; b.textContent = 'Running…'; setTimeout(copy, 3000); } });
        }
        return c;
      }).filter(Boolean);
      cards.replaceChildren(...(nodes.length ? nodes : [el('p', 'dv-empty', 'Operations panels are not available in this build.')]));
      [...cards.querySelectorAll('details')].forEach((d, i) => { if (open.get(i)) d.open = true; });
    };
    copy();
    const t = setInterval(() => { if (!document.hidden && !cards.querySelector('details[open]:hover')) copy(); }, 5000);
    return () => clearInterval(t);
  };

  // ── Where things moved (the mapping table) ───────────────────────────────────────────────────────────────────────────
  BUILDERS.map = box => {
    const title = id => (id === 'desk' ? 'Desk' : `Review › ${SECTIONS.find(s => s.id === id)?.title || id}`);
    box.appendChild(table(['Old layout', 'Desk v2', 'How'], MAP.map(([old, where, how]) => {
      const go = where === 'desk' ? title(where) : btn(title(where), 'dv-btn-small dv-link', () => open(where));
      return [old, go, how];
    })));
    box.appendChild(el('p', 'dv-note', 'The old layout stays one click away in the ? menu ("Old layout") until desk v2 is accepted after live sessions (T-389.17).'));
    return null;
  };

  root.MIA_DESK_REVIEW = {show, hide, open: id => open(id), SECTIONS, MAP};
})(typeof window !== 'undefined' ? window : null);
