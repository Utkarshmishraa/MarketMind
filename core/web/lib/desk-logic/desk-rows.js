"use strict";
// T-905 / T-3266: the index names of the shared desk modules (the Charts evening lists read indexRoot). The rest of the
// old Ideas list's row model (buildDesk, its lanes, rows and alerts) is deleted with the old Desk and the old Charts rail.
(function () {
  // T-905 / SSOT-02: a copy of core/market_contracts/kite_names.py INDEX_SPOT_NAMES (the one home; the desk is a static
  // page with no Python import) and the same alias rule as its INDEX_ROOT_ALIASES: root, spot name, spot with '_', and
  // the exchange-prefixed forms. tests/test_t905_index_names.js fails when this copy and the Python map differ. The old
  // three-entry map missed 'NIFTY FIN SERVICE' (the engine's FINNIFTY name since T-896), 'NIFTY MID SELECT', 'NIFTY_BANK'.
  const INDEX_SPOT_NAMES = Object.freeze({NIFTY: 'NIFTY 50', BANKNIFTY: 'NIFTY BANK', FINNIFTY: 'NIFTY FIN SERVICE',
    MIDCPNIFTY: 'NIFTY MID SELECT', NIFTYNXT50: 'NIFTY NEXT 50', SENSEX: 'SENSEX', BANKEX: 'BANKEX',
    NIFTYFPI: 'NIFTY FPI 150', SENSEX50: 'SNSX50'});
  const INDEX_EXCHANGE = Object.freeze({SENSEX: 'BSE', BANKEX: 'BSE', SENSEX50: 'BSE'});
  const UNDERLYING_ALIAS = Object.freeze(Object.fromEntries(Object.entries(INDEX_SPOT_NAMES).flatMap(([r, spot]) => {
    const ex = INDEX_EXCHANGE[r] || 'NSE';
    return [r, spot, spot.replace(/ /g, '_'), r.replace(/ /g, '_'), `${ex}:${r}`, `${ex}:${spot}`].map(f => [f, r]);
  })));
  const indexRoot = name => (name == null ? null : UNDERLYING_ALIAS[String(name).trim().toUpperCase()] || null);

  module.exports = Object.freeze({INDEX_SPOT_NAMES, INDEX_EXCHANGE, UNDERLYING_ALIAS, indexRoot});
})();
