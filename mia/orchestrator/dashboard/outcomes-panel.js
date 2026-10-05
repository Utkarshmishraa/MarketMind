"use strict";
// T-236 (R-082): "Session outcomes" on the Orchestrator page. Every idea MIA triggered on a session, how it ended
// (T1 before stop / stop first / expired / open), R and rupees after costs for 1 lot where the evidence allows, family,
// regime, gate verdicts and the reason for a failure. Display only: nothing here is an alert, an approval or an order.
// Data: same-origin GET /api/orchestrator/session-outcomes?date=. Server text is written with textContent only; rows are
// keyed by idea id and patched in place. SIMULATED / REPLAY / DEMO rows are marked and are not in the live totals.
// The only thing stored in the browser is the open/closed preference.
(() => {
  const root = document.getElementById('outcomes-panel');
  if (!root) return;
  const POLL_MS = 30000;
  const API = '/api/orchestrator/session-outcomes';

  const el = (tag, cls, text) => { const n = document.createElement(tag); if (cls) n.className = cls; if (text !== undefined) n.textContent = text; return n; };
  const setText = (node, text, title) => {
    if (node.textContent !== text) node.textContent = text;
    if (title !== undefined && node.title !== title) node.title = title;
  };
  const setClass = (node, cls) => { if (node.className !== cls) node.className = cls; };
  const num = v => typeof v === 'number' && Number.isFinite(v);
  const price = v => num(v) ? v.toLocaleString('en-IN', {minimumFractionDigits: 2, maximumFractionDigits: 2}) : '—';
  const signed = (v, digits, unit) => num(v) ? `${v > 0 ? '+' : v < 0 ? '−' : ''}${Math.abs(v).toLocaleString('en-IN', {minimumFractionDigits: digits, maximumFractionDigits: digits})}${unit}` : '—';
  const tone = v => num(v) ? (v > 0 ? 'up' : v < 0 ? 'down' : 'flat') : 'na';
  const clock = iso => (iso && !Number.isNaN(Date.parse(iso)))
    ? new Date(iso).toLocaleTimeString('en-IN', {timeZone: 'Asia/Kolkata', hour12: false, hour: '2-digit', minute: '2-digit'}) : '—';
  const words = s => String(s || '').replaceAll('_', ' ');
  const today = () => new Date().toLocaleDateString('en-CA', {timeZone: 'Asia/Kolkata'});
  const pref = (key, fallback) => { try { const v = localStorage.getItem(key); return v === null ? fallback : v === '1'; } catch { return fallback; } };
  const setPref = (key, on) => { try { localStorage.setItem(key, on ? '1' : '0'); } catch {} };

  const OUTCOME = {T1_BEFORE_STOP: ['T1 before stop', 'good'], STOP_FIRST: ['Stop first', 'bad'], EXPIRED: ['Expired', 'warn'],
    OPEN: ['Open', 'info'], NOT_ENTERED: ['Not entered', 'na']};
  const PROV_HELP = {SIMULATED: 'SIMULATED data: not a live recommendation, excluded from the live totals',
    REPLAY: 'REPLAY data: not live, excluded from the live totals', DEMO: 'DEMO data: not live, excluded from the live totals'};

  // ── DOM ──────────────────────────────────────────────────────────────────────────────────────────────────────────
  root.className = 'mon-section oc-panel';
  root.setAttribute('aria-label', 'Session outcomes');
  root.hidden = false;
  root.open = pref('outcomes-open', false);
  const summary = el('summary', 'oc-summary');
  const title = el('span', 'oc-title', 'Session outcomes');
  const note = el('span', 'oc-unproven', 'Decision support · not orders · outcome record');
  const headline = el('span', 'oc-count', 'loading…');
  summary.append(title, note, headline);
  const body = el('div', 'oc-body');
  root.addEventListener('toggle', () => { setPref('outcomes-open', root.open); if (root.open) refresh(); });

  const tools = el('div', 'oc-tools');
  const dateLabel = el('label', 'oc-date', 'Session ');
  const dateInput = el('input'); dateInput.type = 'date'; dateInput.value = today(); dateInput.setAttribute('aria-label', 'Session date');
  dateLabel.append(dateInput);
  const refreshBtn = el('button', 'oc-refresh', 'Refresh'); refreshBtn.type = 'button';
  tools.append(dateLabel, refreshBtn);
  const status = el('p', 'oc-status'); status.setAttribute('role', 'status');
  const simBanner = el('p', 'oc-sim'); simBanner.hidden = true;
  const totals = el('div', 'oc-totals'); totals.setAttribute('aria-label', 'Live totals');
  const breakdown = el('div', 'oc-breakdown');
  const famBox = el('div', 'oc-fam'); const reasonBox = el('div', 'oc-reasons');
  breakdown.append(famBox, reasonBox);
  const head = el('div', 'oc-row oc-headrow'); head.setAttribute('role', 'row');
  ['Time', 'Instrument', 'Family', 'Entry / Stop / T1', 'Outcome', 'R', '₹ 1 lot'].forEach(t => head.append(el('span', 'oc-c', t)));
  const list = el('div', 'oc-rows'); list.setAttribute('role', 'table');
  const empty = el('p', 'oc-empty', 'No ideas triggered on this session.');
  body.append(tools, status, simBanner, totals, breakdown, head, list, empty);
  root.append(summary, body);

  // ── rows ─────────────────────────────────────────────────────────────────────────────────────────────────────────
  const rows = new Map();
  const mkRow = id => {
    const item = el('div', 'oc-item');
    const data = el('div', 'oc-row oc-data'); data.setAttribute('role', 'row'); data.tabIndex = 0; data.setAttribute('aria-expanded', 'false');
    const c = {};
    [['time', 'oc-time'], ['sym', 'oc-sym'], ['fam', 'oc-fam-c'], ['lv', 'oc-lv'], ['out', 'oc-out'], ['r', 'oc-r'], ['rs', 'oc-rs']].forEach(([k, cls]) => { c[k] = el('span', `oc-c ${cls}`); data.append(c[k]); });
    c.chip = el('span', 'oc-chip'); c.prov = el('span', 'oc-prov'); c.prov.hidden = true;
    c.out.append(c.chip); c.sym.append(el('span', 'oc-symt'), c.prov);
    const detail = el('div', 'oc-detail'); detail.hidden = true;
    const toggle = () => { const open = data.getAttribute('aria-expanded') !== 'true'; data.setAttribute('aria-expanded', String(open)); detail.hidden = !open; };
    data.addEventListener('click', toggle);
    data.addEventListener('keydown', e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); toggle(); } });
    item.append(data, detail);
    return {id, item, data, c, detail};
  };
  const gateText = g => g ? [g.verdict, g.code && g.code !== g.verdict ? words(g.code) : null, g.mode ? `(${g.mode})` : null].filter(Boolean).join(' ') : 'not recorded';
  const regimeText = r => (r.regime_label || (r.regime && r.regime.market_regime)) ? words(r.regime_label || r.regime.market_regime) : 'not recorded';
  const detailLines = r => {
    const lines = [`Regime: ${regimeText(r)}`,
      `Backtest gate: ${gateText(r.gates && r.gates.backtest)}`,
      `Risk gate at entry: ${r.gates && r.gates.risk ? [r.gates.risk.verdict, (r.gates.risk.failed || []).length ? 'failed ' + r.gates.risk.failed.join(', ') : null].filter(Boolean).join(' · ') : 'not recorded'}`,
      `Targets: ${(r.targets || []).map(price).join(' / ') || '—'} · lot ${num(r.lot_size) ? r.lot_size : '—'}`,
      `Excursion: best ${signed(r.mfe_r, 2, 'R')} · worst ${signed(r.mae_r, 2, 'R')}`];
    if (r.failure_code) lines.push(`Why it failed: ${words(r.failure_code)} — ${r.failure_reason || ''}`);
    if (num(r.net_rupees_1_lot)) lines.push(`Rupees: gross ${signed(r.gross_rupees_1_lot, 2, '')} − costs ${price(r.costs_rupees_1_lot)} = ${signed(r.net_rupees_1_lot, 2, '')}`);
    else if (r.outcome !== 'OPEN' && r.outcome !== 'NOT_ENTERED') lines.push('Rupees: not computable from the stored evidence');
    if (r.provenance !== 'LIVE') lines.push(PROV_HELP[r.provenance] || 'Not live data');
    return lines;
  };
  const patchRow = (row, r) => {
    const c = row.c, sim = r.provenance !== 'LIVE', out = OUTCOME[r.outcome] || [words(r.outcome), 'na'];
    setText(c.time, clock(r.entry_at || r.triggered_at));
    setText(c.sym.firstChild, r.tradingsymbol || r.symbol || '—', `${r.symbol || ''} ${r.side || ''}`.trim());
    c.prov.hidden = !sim; setText(c.prov, sim ? r.provenance : '', sim ? (PROV_HELP[r.provenance] || 'Not live data') : '');
    setText(c.fam, words(r.family) || '—');
    setText(c.lv, `${price(r.entry)} / ${price(r.stop)} / ${price((r.targets || [])[0])}`);
    setText(c.chip, out[0], r.failure_reason || ''); setClass(c.chip, `oc-chip oc-${out[1]}`);
    setText(c.r, signed(r.r_multiple, 2, 'R')); setClass(c.r, `oc-c oc-r ${tone(r.r_multiple)}`);
    setText(c.rs, signed(r.net_rupees_1_lot, 0, ''), num(r.net_rupees_1_lot) ? 'after costs, 1 lot' : 'not computable from the stored evidence');
    setClass(c.rs, `oc-c oc-rs ${tone(r.net_rupees_1_lot)}`);
    setClass(row.item, `oc-item${sim ? ' oc-simrow' : ''}`);
    const lines = detailLines(r), kids = row.detail.children;
    lines.forEach((t, i) => { if (!kids[i]) row.detail.append(el('p', 'oc-dl')); setText(kids[i], t); });
    while (row.detail.children.length > lines.length) row.detail.lastChild.remove();
  };

  const stat = (label, value, cls) => { const n = el('span', `oc-stat ${cls || ''}`); n.append(el('b', '', String(value)), document.createTextNode(' ' + label)); return n; };
  const patchSummary = d => {
    const s = d.summary || {}, k = s.counts || {};
    const wanted = [['triggered', k.triggered || 0], ['T1 before stop', k.t1_before_stop || 0, 'good'], ['stop first', k.stop_first || 0, 'bad'],
      ['expired', k.expired || 0, 'warn'], ['open', k.open || 0, 'info'], ['not entered', k.not_entered || 0, 'na'],
      ['win rate', num(s.win_rate) ? `${Math.round(s.win_rate * 100)}%` : '—'], ['net ₹ 1 lot', num(s.net_rupees_1_lot) ? signed(s.net_rupees_1_lot, 0, '') : '—']];
    totals.replaceChildren(...wanted.map(([l, v, c]) => stat(l, v, c)));
    totals.title = num(s.net_rupees_1_lot) ? `Net rupees known for ${s.rupees_known} of ${k.entered || 0} entered ideas` : 'No rupee figure could be computed';
    const fam = Object.entries(s.by_family || {});
    famBox.replaceChildren(el('h4', 'oc-h', 'By family'), ...(fam.length ? fam.map(([f, b]) => el('p', 'oc-line',
      `${words(f)}: ${b.t1} T1 · ${b.stop_first} stop · ${b.expired} expired · ${b.open} open${num(b.net_rupees_1_lot) && b.rupees_known ? ' · ' + signed(b.net_rupees_1_lot, 0, '') : ''}`))
      : [el('p', 'oc-line', 'none yet')]));
    const why = Object.entries(s.by_reason || {});
    reasonBox.replaceChildren(el('h4', 'oc-h', 'Failures by reason'), ...(why.length ? why.map(([c, n]) => el('p', 'oc-line', `${words(c)}: ${n}`)) : [el('p', 'oc-line', 'none')]));
    const ex = s.excluded_from_live || {}, exn = Object.entries(ex);
    simBanner.hidden = !exn.length;
    setText(simBanner, exn.length ? `${exn.map(([p, n]) => `${n} ${p}`).join(' · ')} row(s) listed below are NOT live and are excluded from the totals above.` : '');
    setText(headline, `${k.triggered || 0} triggered · ${k.t1_before_stop || 0} T1 · ${k.stop_first || 0} stop · ${k.open || 0} open`);
  };

  const setStatus = (text, cls) => { setText(status, text); setClass(status, `oc-status ${cls || ''}`); };
  let inflight = false, missing = false;
  const render = d => {
    missing = false; root.classList.remove('oc-missing');
    patchSummary(d);
    const items = Array.isArray(d.items) ? d.items : [];
    const seen = new Set();
    items.forEach((r, i) => {
      let row = rows.get(r.idea_id);
      if (!row) { row = mkRow(r.idea_id); rows.set(r.idea_id, row); }
      patchRow(row, r); seen.add(r.idea_id);
      if (list.children[i] !== row.item) list.insertBefore(row.item, list.children[i] || null);
    });
    for (const [id, row] of rows) if (!seen.has(id)) { row.item.remove(); rows.delete(id); }
    empty.hidden = items.length > 0;
    setStatus(`Session ${d.session} · updated ${clock(d.as_of)} IST · ${d.note || ''}`);
  };
  async function refresh() {
    if (inflight) return;
    inflight = true;
    try {
      const date = dateInput.value || today();
      const res = await fetch(`${API}?date=${encodeURIComponent(date)}`, {headers: {accept: 'application/json'}});
      if (res.status === 404) { missing = true; root.classList.add('oc-missing'); setText(headline, 'not available'); setStatus('Session outcomes not available in this build.', 'is-warn'); return; }
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      render(await res.json());
    } catch (e) {
      setStatus(`Could not refresh session outcomes (${e.message || 'network'}); showing the last data.`, 'is-bad');
    } finally { inflight = false; }
  }
  dateInput.addEventListener('change', refresh);
  refreshBtn.addEventListener('click', refresh);
  const tick = () => { if (!document.hidden) refresh(); };   // also while collapsed: the summary line is live
  setInterval(tick, POLL_MS);
  document.addEventListener('visibilitychange', () => { if (!document.hidden) tick(); });
  // workspace.js appends the tab views to #app; this panel goes last and shows on the Triggered and Operations tabs only.
  const app = document.getElementById('app');
  if (app) app.appendChild(root);
  window.addEventListener('workspace-visible', e => { root.hidden = !['Triggered', 'Operations'].includes(e.detail); });
  window.MIA_OUTCOMES = {poll: refresh};
  refresh();
})();
