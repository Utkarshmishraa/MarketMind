"use strict";
// T-905 / T-3266: the index names of the shared desk modules (the Charts evening lists read indexRoot). The rest of the
// old Ideas list's row model (buildDesk, its lanes, rows and alerts) is deleted with the old Desk and the old Charts rail.
(function () {
  // T-905 / SSOT-02 / T-3660: core/shared/contracts/kite_names.py INDEX_SPOT_NAMES and INDEX_EXCHANGE (the one home),
  // read through the generated ../index-list.js (scripts/ui_tokens.py; no hand copy), with its INDEX_ROOT_ALIASES
  // (root, spot name, spot with '_', the exchange-prefixed forms) as generated, so no alias rule is re-implemented here.
  // tests/test_t905_index_names.js fails when this and the Python map differ.
  const DATA = require('../index-list.js').INDEX_DATA;
  const INDEX_SPOT_NAMES = Object.freeze(Object.fromEntries(DATA.indices.map(i => [i.symbol, i.spot])));
  const INDEX_EXCHANGE = Object.freeze(Object.fromEntries(DATA.indices.filter(i => i.exchange !== 'NSE').map(i => [i.symbol, i.exchange])));
  const UNDERLYING_ALIAS = Object.freeze({...DATA.aliases});
  const indexRoot = name => (name == null ? null : UNDERLYING_ALIAS[String(name).trim().toUpperCase()] || null);

  module.exports = Object.freeze({INDEX_SPOT_NAMES, INDEX_EXCHANGE, UNDERLYING_ALIAS, indexRoot});
})();
