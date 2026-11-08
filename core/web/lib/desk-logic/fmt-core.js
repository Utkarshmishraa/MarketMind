"use strict";
// T-1724: the few formatters the alert rules (alerts-fx.js, the alert box), the test-mode gate (web hooks/useTestMode)
// and Trades' per-lot money read (T-3266: desk-format.js, which re-exported them, is deleted with the old Desk). Pure
// functions only: no DOM, fetch, storage or clock of their own. Decision support only.
(function () {
  // the formatters are built once (Intl objects are costly to create)
  const NF_PRICE = new Intl.NumberFormat('en-IN', {minimumFractionDigits: 2, maximumFractionDigits: 2});
  const num = v => typeof v === 'number' && Number.isFinite(v);
  const price = v => num(v) ? NF_PRICE.format(v) : '—';
  // T-1607: THE test-mode gate of the whole client: {available, enabled, marketLive, label, reason}.
  const TEST_LABEL = 'TEST / HISTORICAL REPLAY';
  function testGate(status) {
    if (!status || typeof status !== 'object') return {available: false, enabled: false, marketLive: null, reason: 'TEST data is off: the ideas service has not reported the test-mode status (live data only).', label: TEST_LABEL};
    const available = status.available === undefined ? status.active === true : status.available === true;
    const why = String(status.reason || 'UNKNOWN').toLowerCase().replace(/_/g, ' ');
    return {available, enabled: status.enabled === true, marketLive: typeof status.market_live === 'boolean' ? status.market_live : null,
      label: status.label || TEST_LABEL, reason: available ? '' : (status.disabled_reason || `TEST data is off: ${why}.`)};
  }
  // T-1529 / T-2376: THE money of a level measured from an entry: (level - entry) x size x sign (sign -1 = a short /
  // SELL side). Size is a lot size (per lot) or a quantity (the whole position). null when any input is unknown. Trades
  // (personal/model, plain) read this one function.
  function moneyFromEntry(level, entry, size, sign = 1) {
    const n = v => (v === null || v === undefined || v === '' ? NaN : Number(v));   // a number or a numeric string
    const l = n(level), e = n(entry), s = n(size);
    return Number.isFinite(l) && Number.isFinite(e) && Number.isFinite(s) ? sign * (l - e) * s : null;
  }
  const MIA_FMT_CORE = Object.freeze({num, price, TEST_LABEL, testGate, moneyFromEntry});
  module.exports = MIA_FMT_CORE;
})();
