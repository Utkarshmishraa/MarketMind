// T-1475: the contract of one Desk row for the app's ONE Contract quick view (the React Desk opens the shared drawer
// with it: chart, price, MIA vs your levels, idea / trade status). Only plain contract fields (symbol, exchange, ids,
// label); nothing is decided here. T-1758: the framed Desk's postMessage request / focus-return bridge is gone with the
// old Desk (T-1645).
(function () {
  'use strict';
  const text = (v, n) => (v === null || v === undefined ? null : String(v).slice(0, n) || null);

  /** The contract of one Desk row: its Kite symbol and exchange, the Tracker leg and the idea it belongs to. */
  function contractOf(row) {
    if (!row || !row.symbol) return null;
    const src = row.src || {};
    const note = text(row.paperOnly && row.paperOnly.reason, 240);   // T-2018: a paper-only idea's reason, one plain line
    return {symbol: text(row.symbol, 40), exchange: text(row.exchange, 8), positionId: text(row.positionId, 120), ideaId: text(row.ideaId, 120),
      label: text(src.display_name || src.name || src.contract_display || row.symbol, 120), underlying: text(src.underlying || (row.idea && row.idea.symbol), 40),
      kind: row.segment === 'STOCK' ? 'EQUITY' : row.segment === 'FNO' ? 'OPTION' : null, ...(note ? {note} : {})};
  }

  module.exports = {contractOf};
})();
