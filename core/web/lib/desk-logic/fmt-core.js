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
  const MIA_FMT_CORE = Object.freeze({num, price, TEST_LABEL, testGate});
  module.exports = MIA_FMT_CORE;
})();
