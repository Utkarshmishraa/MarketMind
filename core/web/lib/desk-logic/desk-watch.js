"use strict";
// Desk watch (user 9 Oct 2026, live client demo). PRESENTATION ONLY: it reads GET /api/ideas/desk/watch
// (orchestrator/desk_watch.py) and fills the mount point desk-v2.js creates:
//   the NIFTY drawer's bias: "NIFTY bias: calls side since 10:05" + why
// T-1348 (owner 22 Oct ~15:00): the morning watchlist panel and "Options to watch" are gone from the Desk: their contracts
// are To decide rows (trigger set, approvable) and Waiting for entry rows (desk-model.js entryWaitRows).
// Context, not a signal. Nothing here approves, sizes, orders or sounds. Server text is written with textContent only.
(function () {
  const str = v => (v === null || v === undefined ? '' : String(v));
  const SIDE_TONE = {CALLS: 'up', PUTS: 'down', NONE: 'mute'};

  // ── pure view model (node-tested: tests/test_desk_watch.js) ─────────────────────────────────────────────────────────
  function biasView(b) {
    if (!b || typeof b !== 'object') return {text: 'NIFTY bias: loading…', tone: 'mute', state: 'LOADING', why: '', sub: ''};
    const tone = b.state === 'OK' ? SIDE_TONE[b.side] || 'mute' : b.state === 'STALE' ? 'warn' : 'mute';
    const reason = b.reason ? ` (${b.reason})` : '';
    return {text: `${str(b.text) || 'NIFTY bias unavailable'}${b.state === 'OK' ? '' : reason}`, tone, state: str(b.state), side: b.side || null,
      why: `${str(b.why)}.${b.constants ? ` Confirmation: ${b.constants.confirm_bars} closed ${b.constants.bar_minutes}-minute bars and a move of ${b.constants.band_atr} × ATR(5m) beyond where the shown side was set (${b.constants.status}).` : ''}`,
      sub: str(b.pending_text)};
  }
  function view(payload) {
    const p = payload && typeof payload === 'object' ? payload : {};
    return {bias: biasView(p.bias)};
  }
  // T-1601: the bias block of the NIFTY drawer for a failed read with no earlier answer (both Desks say the same)
  const errorView = error => ({bias: {text: `NIFTY bias unavailable (${error})`, tone: 'mute', state: 'ERROR', why: 'The Desk watch could not be read; nothing is inferred.', sub: ''}});
  // T-1607: a failed refresh after an earlier answer keeps that answer, marked (both Desks say the same); no earlier answer
  // = errorView. Pure: returns the payload to draw.
  const afterFailure = (payload, error) => (payload && typeof payload === 'object'
    ? {...payload, bias: {...(payload.bias || {}), state: 'STALE', text: 'NIFTY bias: last answer (refresh failed)', reason: error || 'unavailable'}} : null);
  const WATCH_NOTE = 'Read-only: the NIFTY bias from the Desk watch. Nothing here places an order, raises an alert or changes an idea.';
  const api = {view, errorView, afterFailure, biasView, WATCH_NOTE};
  module.exports = api;
})();
