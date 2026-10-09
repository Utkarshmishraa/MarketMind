"use strict";
// Desk watch (user 9 Oct 2026, live client demo). PRESENTATION ONLY: it reads GET /api/orchestrator/desk/watch
// (orchestrator/desk_watch.py) and fills two mount points that desk-v2.js creates:
//   #dv-watchslot  - one fixed-height chip in the header row: "NIFTY bias: calls side since 10:05" + why? + details popover
//                    (the staged rule's contract, Market Insight cross-check, truth checks, 1-lot risk in R)
//   #dv-watchpanel - the morning watchlist: today's staged rows with trigger, distance, entry window, live price + age and
//                    a plain "Check: ..." line. Fixed height while shown (rows scroll inside), so polls never move the desk.
// Context, not a signal: the staged ideas engine is the alert source. Nothing here approves, sizes, orders or sounds (the
// APPROACHING flash + chime belongs to alerts-fx.js). Unverified data is shown greyed with "not verified: reason" and
// never as live. Server text is written with textContent only.
(function (root) {
  const str = v => (v === null || v === undefined ? '' : String(v));
  const fin = v => typeof v === 'number' && Number.isFinite(v);
  const money = v => (fin(v) ? `₹${v.toLocaleString('en-IN', {minimumFractionDigits: 2, maximumFractionDigits: 2})}` : '—');
  const ageText = s => (!fin(s) ? 'age unknown' : s < 90 ? `${Math.max(0, Math.round(s))} s` : `${Math.round(s / 60)} min`);
  const SIDE_TONE = {CALLS: 'up', PUTS: 'down', NONE: 'mute'};
  const STATUS_TONE = {AGREES: 'up', DISAGREES: 'down', NEUTRAL: 'mute', UNAVAILABLE: 'mute', PASS: 'up', FAIL: 'down'};

  // ── pure view model (node-tested: tests/test_desk_watch.js) ─────────────────────────────────────────────────────────
  function biasView(b) {
    if (!b || typeof b !== 'object') return {text: 'NIFTY bias: loading…', tone: 'mute', state: 'LOADING', why: '', sub: ''};
    const tone = b.state === 'OK' ? SIDE_TONE[b.side] || 'mute' : b.state === 'STALE' ? 'warn' : 'mute';
    const reason = b.reason ? ` (${b.reason})` : '';
    return {text: `${str(b.text) || 'NIFTY bias unavailable'}${b.state === 'OK' ? '' : reason}`, tone, state: str(b.state), side: b.side || null,
      why: `${str(b.why)}.${b.constants ? ` Confirmation: ${b.constants.confirm_bars} closed ${b.constants.bar_minutes}-minute bars and a move of ${b.constants.band_atr} × ATR(5m) beyond where the shown side was set (${b.constants.status}).` : ''}`,
      sub: str(b.pending_text)};
  }
  function contractView(rc) {
    if (!rc || typeof rc !== 'object') return null;
    if (!rc.available) return {line: str(rc.reason) || 'No contract', verified: false, tone: 'mute', label: str(rc.label), risk: '', checks: [], insight: null};
    const p = rc.premium || {}, t = rc.truth || {verified: false, checks: []};
    const verified = Boolean(t.verified);
    const prem = verified ? `premium ${money(p.ltp)} · age ${ageText(p.age_seconds)}` : `not verified: ${str(t.reason) || 'checks failed'}`;
    const r = rc.risk || {};
    const risk = verified && r.available ? `1 lot (${r.lot_size}) risks ${money(r.risk_per_lot)} at the rule's stop ${money(r.stop)}${fin(r.r) ? ` = ${r.r.toFixed(2)} R` : ` (R unavailable: ${str(r.r_reason)})`}`
      : verified ? `R not computed: ${str(r.reason)}` : 'no R figure (not verified)';
    return {line: `${str(rc.text)} · ${prem}`, verified, tone: verified ? '' : 'mute', label: str(rc.label), risk, lot: rc.lot_size,
      checks: (t.checks || []).map(c => ({name: str(c.name), status: str(c.status), detail: str(c.detail), tone: STATUS_TONE[c.status] || 'mute'})),
      insight: insightView(rc.insight)};
  }
  function insightView(ins) {
    if (!ins || typeof ins !== 'object') return null;
    const items = (ins.items || []).map(i => ({name: str(i.name), status: str(i.status), tone: STATUS_TONE[i.status] || 'mute',
      text: `${str(i.value)} · ${i.status === 'UNAVAILABLE' ? 'unavailable' : str(i.why)}`}));
    const head = items.length ? `Market Insight: ${['AGREES', 'DISAGREES', 'NEUTRAL', 'UNAVAILABLE'].map(k => [k, items.filter(i => i.status === k).length]).filter(([, n]) => n).map(([k, n]) => `${n} ${k.toLowerCase()}`).join(' · ')}`
      : `Market Insight: ${str(ins.reason) || 'unavailable'}`;
    return {head, items, label: str(ins.label)};
  }
  // Compact one-line "Checks" summary next to the bias (truth checks first: any failure is what the user must see).
  function checksLine(cv) {
    if (!cv || !cv.checks) return '';
    const failed = cv.checks.filter(c => c.status === 'FAIL');
    const truth = !cv.checks.length ? '' : failed.length ? `Checks: ${failed.length} failed (${failed.map(c => c.name).join(', ')})` : `Checks: ${cv.checks.length}/${cv.checks.length} pass`;
    return [truth, cv.insight ? cv.insight.head : ''].filter(Boolean).join(' · ');
  }
  const STAGE = {PENDING: 'IDEA', WATCHLIST: 'WATCHLIST', APPROACHING: 'APPROACHING', PLAN: 'PLAN'};
  function rowView(r) {
    const d = r.distance || {}, p = r.price || {};
    const dist = fin(d.pct) ? (d.reached ? `beyond by ${Math.abs(d.pct).toFixed(2)}% (${money(Math.abs(d.rupees))})` : `${d.pct.toFixed(2)}% (${money(d.rupees)}) to go`) : 'distance —';
    const price = fin(p.value) ? `${money(p.value)} · ${ageText(p.age_seconds)} old · ${str(p.basis)}` : `price UNAVAILABLE${p.reason ? ` (${p.reason})` : ''}`;
    const w = r.window || {};
    const win = w.state === 'BEFORE' ? `window opens ${w.earliest}` : w.state === 'OPEN' ? `window open until ${w.closes}` : `window closed ${w.closes}`;
    const near = fin(d.pct) && !d.reached && d.pct <= 0.5 && w.state !== 'CLOSED';
    return {key: str(r.key), idea: str(r.idea_id), stage: STAGE[r.stage] || str(r.stage), title: `${str(r.contract) || str(r.symbol)}`,
      trigger: str(r.trigger_text), dist, price, win, instruction: str(r.instruction), tone: w.state === 'CLOSED' ? 'mute' : near || d.reached ? 'act' : ''};
  }
  function watchView(wl) {
    if (!wl || typeof wl !== 'object' || !wl.available || !wl.shown) return {shown: false, rows: [], title: '', empty: '', note: ''};
    const w = wl.window || {};
    return {shown: true, title: str(wl.title) || 'Morning watchlist', rows: (wl.rows || []).map(rowView), empty: str(wl.empty),
      note: `Entry window ${w.earliest}–${w.latest_watch} (ideas expire ${w.idea_expiry}) from ideas.yaml staged. Check the price yourself before acting; the staged engine posts the alert.`};
  }
  function view(payload) {
    const p = payload && typeof payload === 'object' ? payload : {};
    const cv = contractView(p.rule_contract);
    return {bias: biasView(p.bias), contract: cv, checks: checksLine(cv), watch: watchView(p.watchlist)};
  }
  const api = {view, biasView, contractView, insightView, checksLine, rowView, watchView};
  if (typeof module === 'object' && module.exports) { module.exports = api; return; }
  if (typeof document === 'undefined') return;

  // ── browser layer ──────────────────────────────────────────────────────────────────────────────────────────────────
  const URL_WATCH = '/api/orchestrator/desk/watch', POLL_MS = 15000;
  const el = (tag, cls, text) => { const n = document.createElement(tag); if (cls) n.className = cls; if (text !== undefined) n.textContent = text; return n; };
  const css = document.createElement('link'); css.rel = 'stylesheet'; css.href = '/desk-watch.css'; document.head.appendChild(css);
  // The panel starts collapsed (one 30 px line) on short screens, the phone and the Athena frame, so the desk list keeps its
  // room; the user's own choice is remembered on this device (UI preference only).
  const PREF = 'mia-dw-collapsed';
  const savedCollapsed = (() => { try { const v = root.localStorage.getItem(PREF); return v === null ? null : v === '1'; } catch { return null; } })();
  const shortScreen = () => (root.innerHeight || 0) < 900 || document.body.classList.contains('desk-v2-phone') || document.body.classList.contains('embedded-workspace');
  let slot = null, panel = null, payload = null, error = null, sig = '', openPop = false, collapsed = savedCollapsed === null ? shortScreen() : savedCollapsed;
  const chip = el('button', 'dw-chip'); chip.type = 'button'; chip.setAttribute('aria-expanded', 'false'); chip.setAttribute('aria-haspopup', 'dialog');
  const chipText = el('span', 'dw-chiptext', 'NIFTY bias: loading…'), chipChecks = el('span', 'dw-chipchecks');
  chip.append(chipText, chipChecks);
  const whyBtn = el('button', 'dw-why', 'why?'); whyBtn.type = 'button'; whyBtn.title = 'What this is and is not';
  const pop = el('div', 'dw-pop'); pop.hidden = true; pop.setAttribute('role', 'dialog'); pop.setAttribute('aria-label', 'NIFTY bias details');
  chip.addEventListener('click', () => { openPop = !openPop; sig = ''; paint(); });
  whyBtn.addEventListener('click', () => { openPop = true; sig = ''; paint(); const w = pop.querySelector('.dw-whytext'); if (w) w.scrollIntoView({block: 'nearest'}); });
  document.addEventListener('keydown', ev => { if (ev.key === 'Escape' && openPop) { openPop = false; paint(); } });

  function mount() {
    slot = document.getElementById('dv-watchslot'); panel = document.getElementById('dv-watchpanel');
    if (!slot || slot.dataset.dw) return Boolean(slot);
    slot.dataset.dw = '1';
    slot.append(chip, whyBtn, pop);
    return true;
  }
  function kv(list, rows) {
    for (const [k, v, tone] of rows) { const dd = el('dd', null, v); if (tone) dd.dataset.tone = tone; list.append(el('dt', null, k), dd); }
  }
  function paintPop(v) {
    pop.replaceChildren();
    const b = v.bias;
    pop.append(el('h4', null, b.text));
    if (b.sub) pop.append(el('p', 'dw-sub', b.sub));
    const c = v.contract;
    if (c) {
      const box = el('div', `dw-contract${c.verified ? '' : ' is-unverified'}`);
      box.append(el('p', 'dw-cline', c.line), el('p', 'dw-risk', c.risk), el('p', 'dw-label', c.label));
      if (c.checks.length) { const dl = el('dl', 'dw-kv'); kv(dl, c.checks.map(x => [`${x.name} ${x.status}`, x.detail, x.tone])); box.append(el('h5', null, 'Truth checks (fail closed)'), dl); }
      if (c.insight) {
        box.append(el('h5', null, c.insight.head));
        const dl = el('dl', 'dw-kv'); kv(dl, c.insight.items.map(x => [`${x.name} ${x.status}`, x.text, x.tone])); box.append(dl, el('p', 'dw-label', c.insight.label));
      }
      pop.append(box);
    }
    pop.append(el('p', 'dw-whytext', b.why), el('p', 'dw-label', 'Read-only: GET /api/orchestrator/desk/watch. Nothing here places an order, raises an alert or changes an idea.'));
  }
  function paintPanel(w) {
    if (!panel) return;
    const want = w.shown;
    if (panel.hidden === want) panel.hidden = !want;   // toggles only at the window edges (08:00 / idea_expiry) or on the first answer
    if (!want) return;
    panel.replaceChildren();
    const head = el('div', 'dw-head');
    const toggle = el('button', 'dw-collapse', collapsed ? '▸' : '▾'); toggle.type = 'button'; toggle.setAttribute('aria-expanded', String(!collapsed));
    toggle.title = collapsed ? 'Show the watchlist' : 'Hide the watchlist rows';
    toggle.addEventListener('click', () => { collapsed = !collapsed; try { root.localStorage.setItem(PREF, collapsed ? '1' : '0'); } catch { /* preference only */ } sig = ''; paint(); });
    head.append(toggle, el('strong', null, w.title), el('span', 'dw-count num', `${w.rows.length}`), el('span', 'dw-note', w.note));
    panel.append(head);
    panel.classList.toggle('is-collapsed', collapsed);
    if (collapsed) { holdHeight(); return; }
    const list = el('div', 'dw-rows'); list.setAttribute('role', 'list');
    if (!w.rows.length) list.append(el('p', 'dw-empty', w.empty || 'No staged watchlist rows yet today.'));
    for (const r of w.rows) {
      const row = el('div', 'dw-row'); row.setAttribute('role', 'listitem'); row.dataset.key = r.key; if (r.idea) row.dataset.idea = r.idea; if (r.tone) row.dataset.tone = r.tone;
      const top = el('div', 'dw-rtop');
      top.append(el('span', 'dw-stage', r.stage), el('b', null, r.title), el('span', 'dw-trig', r.trigger));
      const mid = el('div', 'dw-rmid num'); mid.append(el('span', null, r.dist), el('span', null, r.price), el('span', null, r.win));
      row.append(top, mid, el('div', 'dw-instr', r.instruction));
      row.title = [r.stage, r.title, r.trigger, [r.dist, r.price, r.win].filter(Boolean).join(' · '), r.instruction].filter(Boolean).join(' | ');   // T-520: full text on hover (cards clip)
      list.append(row);
    }
    panel.append(list);
    holdHeight();
  }
  // T-520: on the wide desk (#desk-v2.dv-3col) the card grid shows every row; its height only grows while shown (high-water
  // mark), so a poll that drops a row never pulls the case file up and down (CLS 0). Reset on collapse and on resize.
  let highWater = 0;
  function holdHeight() {
    const wide = panel && panel.parentNode && panel.parentNode.classList && panel.parentNode.classList.contains('dv-3col');
    if (!wide || collapsed || panel.hidden) { highWater = 0; if (panel && panel.style.minHeight) panel.style.minHeight = ''; return; }
    panel.style.minHeight = '';
    highWater = Math.max(highWater, Math.ceil(panel.getBoundingClientRect().height));
    panel.style.minHeight = `${highWater}px`;
  }
  if (root.addEventListener) root.addEventListener('resize', () => { clearTimeout(holdHeight.t); holdHeight.t = setTimeout(() => { highWater = 0; sig = ''; paint(); }, 250); });
  function paint() {
    if (!mount()) return;
    const v = error && !payload ? {bias: {text: `NIFTY bias unavailable (${error})`, tone: 'mute', state: 'ERROR', why: 'GET /api/orchestrator/desk/watch failed; nothing is inferred.', sub: ''}, contract: null, checks: '', watch: {shown: false, rows: []}}
      : view(payload);
    const s = JSON.stringify([v, openPop, collapsed]);
    if (s === sig) return;
    sig = s;
    chipText.textContent = v.bias.text;
    chipChecks.textContent = v.checks ? `· ${v.checks}` : '';
    chip.dataset.tone = v.bias.tone;
    chip.title = `${v.bias.text}${v.contract ? ` · ${v.contract.line}` : ''}${v.checks ? ` · ${v.checks}` : ''} · click for the rule's contract and checks (context, not a signal)`;
    chip.setAttribute('aria-expanded', String(openPop));
    pop.hidden = !openPop;
    if (openPop) paintPop(v);
    paintPanel(v.watch);
  }
  const onData = d => { payload = d && typeof d === 'object' ? d : null; error = null; paint(); };
  const onErr = e => { error = (e && e.message) || 'unavailable'; if (payload) payload = {...payload, bias: {...(payload.bias || {}), state: 'STALE', text: 'NIFTY bias: last answer (refresh failed)', reason: error}}; paint(); };
  function start() {
    if (!mount()) return false;
    const POLL = root.MIA_DESK_POLL;
    if (POLL && POLL.subscribe) POLL.subscribe(URL_WATCH, POLL_MS, onData, onErr);
    else {
      const get = async () => { try { const r = await fetch(URL_WATCH, {cache: 'no-store', headers: {Accept: 'application/json'}}); if (!r.ok) throw new Error(`HTTP ${r.status}`); onData(await r.json()); } catch (e) { onErr(e); } };
      get(); setInterval(get, POLL_MS);
    }
    paint();
    return true;
  }
  root.MIA_DESK_WATCH = {view, payload: () => payload, refresh: () => root.MIA_DESK_POLL && root.MIA_DESK_POLL.refreshNow(URL_WATCH)};
  if (!start()) { let tries = 0; const t = setInterval(() => { if (start() || ++tries > 40) clearInterval(t); }, 250); }
})(typeof window !== 'undefined' ? window : globalThis);
