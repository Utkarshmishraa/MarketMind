"use strict";
// T-1724: the few formatters the alert rules (alerts-fx.js) and the test-mode gate (web hooks/useTestMode) need, split out
// of desk-format.js so the shell's alert code and the Trades / Options pages no longer download the whole Desk formatting
// file (~45 KB) for three helpers. desk-format.js reads these bindings from here (never a copy) and re-exports them, so its
// API is unchanged. Pure functions only: no DOM, fetch, storage or clock of their own. Decision support only.
(function () {
  // the formatters are built once (Intl objects are costly to create); same locales and options as desk-format.js had
  const NF_PRICE = new Intl.NumberFormat('en-IN', {minimumFractionDigits: 2, maximumFractionDigits: 2});
  const DT_HHMM = new Intl.DateTimeFormat('en-IN', {timeZone: 'Asia/Kolkata', hour: '2-digit', minute: '2-digit', hourCycle: 'h23'});
  const num = v => typeof v === 'number' && Number.isFinite(v);
  const dateOf = value => {
    if (value === null || value === undefined || value === '') return null;
    const date = value instanceof Date ? value : new Date(value);
    return Number.isFinite(date.getTime()) ? date : null;
  };
  const price = v => num(v) ? NF_PRICE.format(v) : '—';
  // T-1607: HH:MM of an instant is kept (the same answer, one Intl format per instant)
  const HHMM_MEMO = new Map();
  const hhmm = iso => {
    const date = dateOf(iso);
    if (!date) return '—';
    const ms = date.getTime();
    let v = HHMM_MEMO.get(ms);
    if (v === undefined) { if (HHMM_MEMO.size > 4000) HHMM_MEMO.clear(); v = DT_HHMM.format(date); HHMM_MEMO.set(ms, v); }
    return v;
  };
  // 8 Oct (live-demo rule): ONE answer to "may this screen show TEST / replay data now?", from GET /api/orchestrator/test-mode
  // (the server's session engine + holiday calendar). Missing status, or a live / unverified session: NOT available, and
  // the reason is shown on the disabled TEST switch. Fails closed: no status means live data only.
  const TEST_TITLE = 'REPLAY / TEST DATA: recorded sessions only, never forwarded, never approvable. Only outside market hours. Not remembered across reloads.';
  // T-1607: THE test-mode gate of the whole client: {available, enabled, marketLive, label, reason}.
  const TEST_LABEL = 'TEST / HISTORICAL REPLAY';
  function testGate(status) {
    if (!status || typeof status !== 'object') return {available: false, enabled: false, marketLive: null, reason: 'TEST data is off: the Orchestrator has not reported the test-mode status (live data only).', label: TEST_LABEL};
    const available = status.available === undefined ? status.active === true : status.available === true;
    const why = String(status.reason || 'UNKNOWN').toLowerCase().replace(/_/g, ' ');
    return {available, enabled: status.enabled === true, marketLive: typeof status.market_live === 'boolean' ? status.market_live : null,
      label: status.label || TEST_LABEL, reason: available ? '' : (status.disabled_reason || `TEST data is off: ${why}.`)};
  }
  // T-1529 / T-2376: THE money of a level measured from an entry: (level - entry) x size x sign (sign -1 = a short /
  // SELL side). Size is a lot size (per lot) or a quantity (the whole position). null when any input is unknown. The Desk
  // (desk-model levelFacts, desk-format key cards), Trades (personal/model, plain) and Charts read this one function.
  function moneyFromEntry(level, entry, size, sign = 1) {
    const n = v => (v === null || v === undefined || v === '' ? NaN : Number(v));   // a number or a numeric string
    const l = n(level), e = n(entry), s = n(size);
    return Number.isFinite(l) && Number.isFinite(e) && Number.isFinite(s) ? sign * (l - e) * s : null;
  }
  const MIA_FMT_CORE = Object.freeze({num, dateOf, price, hhmm, TEST_TITLE, TEST_LABEL, testGate, moneyFromEntry});
  module.exports = MIA_FMT_CORE;
})();
