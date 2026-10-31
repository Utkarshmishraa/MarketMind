"use strict";
// T-2507 (B2 / Z): where an alert on the trader's own trade opens: its row on Trades, or Trades sorted by risk when the
// alert names no position. The ONE rule, read by the Desk (desk-model.js tradeFocusHref) and the shell's alert rail
// (components/alerts-global/alert-box.js); small so the rail does not pull the Desk model into every page. Pure.
(function () {
  const TRADES_BY_RISK = '/personal-trades?sort=risk';
  const OWN_CATEGORIES = Object.freeze(['PERSONAL_TRADE', 'TRADE']);

  /** True when an alert record names a position or is in a personal-trade category. */
  function alertOnOwnTrade(alert) {
    return Boolean(alert && (alert.position_id || OWN_CATEGORIES.includes(alert.category)));
  }

  /** /personal-trades?trade=<id>, or Trades by risk without an id. */
  function tradeHref(positionId) {
    return positionId ? `/personal-trades?trade=${encodeURIComponent(String(positionId))}` : TRADES_BY_RISK;
  }

  module.exports = Object.freeze({TRADES_BY_RISK, alertOnOwnTrade, tradeHref});
})();
