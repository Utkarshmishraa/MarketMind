"use strict";
// Desk watch (user 9 Oct 2026, live client demo). PRESENTATION ONLY: it reads GET /api/orchestrator/desk/watch
// (orchestrator/desk_watch.py) and fills the mount point desk-v2.js creates:
//   #dv-watchslot  - one fixed-height chip in the header row: "NIFTY bias: calls side since 10:05" + why? + details popover
//                    (the staged rule's contract, Market Insight cross-check, truth checks, 1-lot risk in R)
// T-1348 (owner 22 Oct ~15:00): the morning watchlist panel and "Options to watch" are gone from the Desk: their contracts
// are To decide rows (trigger set, approvable) and Waiting for entry rows (desk-model.js entryWaitRows).
// Context, not a signal: the staged ideas engine is the alert source. Nothing here approves, sizes, orders or sounds (the
// APPROACHING flash + chime belongs to alerts-fx.js). Unverified data is shown greyed with "not verified: reason" and
// never as live. Server text is written with textContent only.
(function (root) {
  const F = (typeof module !== 'undefined' && module.exports) ? require('./desk-format.js') : root.MIA_FMT;
  const str = v => (v === null || v === undefined ? '' : String(v));
  const fin = v => typeof v === 'number' && Number.isFinite(v);
  const money = v => (fin(v) ? `₹${v.toLocaleString('en-IN', {minimumFractionDigits: 2, maximumFractionDigits: 2})}` : '—');
  const ageText = s => (!fin(s) ? 'age unknown' : F.ageLabel(s));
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
  // T-540 (T-538 D-A, user 9 Oct): why there is no index idea today, from the staged rule's own previous-day levels
  // (GET /desk/watch index_why_none). Only an inside day / no close beyond renders; a breakout, an idea or unknown says
  // nothing. T-1348: shown on the bias chip (its title) and in its details (the watchlist panel that held it is gone).
  function indexNoneView(x) {
    if (!x || typeof x !== 'object' || !['INSIDE', 'NO_CLOSE_BEYOND'].includes(x.state) || !str(x.text)) return null;
    const t = Date.parse(str(x.as_of)), asOf = Number.isFinite(t) ? ` (to ${new Date(t).toLocaleTimeString('en-GB', {timeZone: 'Asia/Kolkata', hour: '2-digit', minute: '2-digit', hour12: false})} IST)` : '';
    return {text: str(x.text), title: `${str(x.rule)}. Read from today's closed index 1-minute bars (staged.index_targets)${asOf}; previous day ${str(x.prev_session) || 'unknown'}. Information only.`};
  }
  function view(payload) {
    const p = payload && typeof payload === 'object' ? payload : {};
    const cv = contractView(p.rule_contract);
    return {bias: biasView(p.bias), contract: cv, checks: checksLine(cv), indexNone: indexNoneView(p.index_why_none)};
  }
  // T-531 D7: the chip shows the checks without the failed names (they stay in the title and the details popover)
  const chipChecksText = s => str(s).replace(/ failed \([^)]*\)/, ' failed');
  const api = {view, biasView, contractView, insightView, checksLine, chipChecksText, indexNoneView};
  if (typeof module === 'object' && module.exports) { module.exports = api; return; }
  if (typeof document === 'undefined') return;

  // ── browser layer ──────────────────────────────────────────────────────────────────────────────────────────────────
  const URL_WATCH = '/api/orchestrator/desk/watch', POLL_MS = 15000;
  const el = (tag, cls, text) => { const n = document.createElement(tag); if (cls) n.className = cls; if (text !== undefined) n.textContent = text; return n; };
  const css = document.createElement('link'); css.rel = 'stylesheet'; css.href = '/desk-watch.css'; document.head.appendChild(css);
  // T-883: the desk stays hidden until this sheet has loaded too (cards laid out unstyled moved the desk when it landed)
  if (root.MIA_DESK_V2 && root.MIA_DESK_V2.holdForCss) root.MIA_DESK_V2.holdForCss(css);
  let slot = null, payload = null, error = null, sig = '', openPop = false;
  const chip = el('button', 'dw-chip'); chip.type = 'button'; chip.setAttribute('aria-expanded', 'false'); chip.setAttribute('aria-haspopup', 'dialog');
  const chipText = el('span', 'dw-chiptext', 'NIFTY bias: loading…'), chipChecks = el('span', 'dw-chipchecks');
  chip.append(chipText, chipChecks);
  const whyBtn = el('button', 'dw-why', 'why?'); whyBtn.type = 'button'; whyBtn.title = 'What this is and is not';
  const pop = el('div', 'dw-pop'); pop.hidden = true; pop.setAttribute('role', 'dialog'); pop.setAttribute('aria-label', 'NIFTY bias details');
  chip.addEventListener('click', () => { openPop = !openPop; sig = ''; paint(); });
  whyBtn.addEventListener('click', () => { openPop = true; sig = ''; paint(); const w = pop.querySelector('.dw-whytext'); if (w) w.scrollIntoView({block: 'nearest'}); });
  document.addEventListener('keydown', ev => { if (ev.key === 'Escape' && openPop) { openPop = false; paint(); } });

  function mount() {
    slot = document.getElementById('dv-watchslot');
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
    if (v.indexNone) { const n = el('p', 'dw-indexnone', v.indexNone.text); n.title = v.indexNone.title; pop.append(n); }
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
  function paint() {
    if (!mount()) return;
    const v = error && !payload ? {bias: {text: `NIFTY bias unavailable (${error})`, tone: 'mute', state: 'ERROR', why: 'GET /api/orchestrator/desk/watch failed; nothing is inferred.', sub: ''}, contract: null, checks: ''}
      : view(payload);
    const s = JSON.stringify([v, openPop]);
    if (s === sig) return;
    sig = s;
    chipText.textContent = v.bias.text;
    chipChecks.textContent = v.checks ? `· ${chipChecksText(v.checks)}` : '';
    chip.dataset.tone = v.bias.tone;
    chip.title = `${v.bias.text}${v.contract ? ` · ${v.contract.line}` : ''}${v.checks ? ` · ${v.checks}` : ''}${v.indexNone ? ` · ${v.indexNone.text}` : ''} · click for the rule's contract and checks (context, not a signal)`;
    chip.setAttribute('aria-expanded', String(openPop));
    pop.hidden = !openPop;
    if (openPop) paintPop(v);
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
  if (!start()) { let tries = 0; const t = setInterval(() => { if (start() || ++tries > 40) clearInterval(t); }, 250); }
})(typeof window !== 'undefined' ? window : globalThis);
