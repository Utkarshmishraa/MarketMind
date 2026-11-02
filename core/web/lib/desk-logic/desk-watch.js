"use strict";
// Desk watch (user 9 Oct 2026, live client demo). PRESENTATION ONLY: it reads GET /api/ideas/desk/watch
// (orchestrator/desk_watch.py) and fills the mount point desk-v2.js creates:
//   #dv-watchslot  - one fixed-height chip in the header row: "NIFTY bias: calls side since 10:05" + why? + details popover
//                    (the staged rule's contract, Market Insight cross-check, truth checks, 1-lot risk in R)
// T-1348 (owner 22 Oct ~15:00): the morning watchlist panel and "Options to watch" are gone from the Desk: their contracts
// are To decide rows (trigger set, approvable) and Waiting for entry rows (desk-model.js entryWaitRows).
// Context, not a signal: the staged ideas engine is the alert source. Nothing here approves, sizes, orders or sounds (the
// APPROACHING flash + chime belongs to alerts-fx.js). Unverified data is shown greyed with "not verified: reason" and
// never as live. Server text is written with textContent only.
(function () {
  const F = require('./desk-format.js');
  const {rText} = require('../r-format.js');   // T-2155: the one R text
  const str = v => (v === null || v === undefined ? '' : String(v));
  const fin = v => typeof v === 'number' && Number.isFinite(v);
  const {exactMoney} = require('../ui-core/money.js');   // T-2507: the shared rupee format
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
    const prem = verified ? `premium ${exactMoney(p.ltp)} · age ${ageText(p.age_seconds)}` : `not verified: ${str(t.reason) || 'checks failed'}`;
    const r = rc.risk || {};
    const risk = verified && r.available ? `1 lot (${r.lot_size}) risks ${exactMoney(r.risk_per_lot)} at the rule's stop ${exactMoney(r.stop)}${fin(r.r) ? ` = ${rText(r.r, {signed: false})}` : ` (R unavailable: ${str(r.r_reason)})`}`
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
  // T-2686 (user review 2 Nov 2026): the scanner shortlist line (GET /desk/watch `scanner`, the ideas service's stage 1).
  // In session: "Scanner: 12 stocks picked" with each stock's reasons in plain words; outside it the server's
  // "Closed - last scan 15:29" and the last list muted (never shown as live). null = nothing read yet (no line).
  function scannerView(s) {
    if (!s || typeof s !== 'object') return null;
    const picked = Array.isArray(s.picked) ? s.picked : [];
    const n = picked.length;
    const live = s.state === 'LIVE';
    const text = live ? `Scanner: ${n} stock${n === 1 ? '' : 's'} picked`
      : s.state === 'CLOSED' ? `Scanner: ${str(s.label) || 'Closed'}` : `Scanner: ${str(s.label) || 'no scan yet'}`;
    const items = picked.map(p => ({symbol: str(p && p.symbol), why: (Array.isArray(p && p.reasons) ? p.reasons : []).map(str).filter(Boolean).join(', ')}))
      .filter(i => i.symbol);
    const universe = fin(s.universe) ? s.universe : null;
    const title = universe ? `Picked from ${universe} F&O stocks each minute in session by cheap filters (gap, volume, yesterday's high / low, strength vs NIFTY, VWAP side); these are analysed first. Information only: nothing here is an alert or an order.` : '';
    return {text, live, tone: live ? '' : 'mute', items, title};
  }
  // T-1601: the bias block of the NIFTY drawer for a failed read with no earlier answer (both Desks say the same)
  const errorView = error => ({bias: {text: `NIFTY bias unavailable (${error})`, tone: 'mute', state: 'ERROR', why: 'The Desk watch could not be read; nothing is inferred.', sub: ''}, contract: null, checks: ''});
  // T-1607: a failed refresh after an earlier answer keeps that answer, marked (both Desks say the same); no earlier answer
  // = errorView. Pure: returns the payload to draw.
  const afterFailure = (payload, error) => (payload && typeof payload === 'object'
    ? {...payload, bias: {...(payload.bias || {}), state: 'STALE', text: 'NIFTY bias: last answer (refresh failed)', reason: error || 'unavailable'}} : null);
  const WATCH_NOTE = 'Read-only: the NIFTY bias from the Desk watch. Nothing here places an order, raises an alert or changes an idea.';
  const api = {view, errorView, afterFailure, biasView, contractView, insightView, checksLine, chipChecksText, indexNoneView, scannerView, WATCH_NOTE};
  module.exports = api;
})();
