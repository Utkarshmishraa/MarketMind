// T-1475 (owner 23 Oct 21:20: "when we get a contract details we always have to jump to chart page to see the details"):
// the Desk's way into the app's ONE Contract quick view. The Desk lives in an iframe of the web shell; it does not draw
// a drawer of its own. Its "Quick view" button posts {mm: 'desk-quick-view', v: 1, contract} to the same-origin parent
// (the shell's /orchestrator page opens the shared drawer: chart, price, MIA vs your levels, idea / trade status). When
// the shell closes it, the shell posts {mm: 'shell-quick-view-closed', v: 1} back and the Desk puts focus back on the
// button that opened it. Only plain contract fields cross (symbol, exchange, ids, label); nothing is decided here.
//   window.MIA_DESK_QUICK_VIEW.framed()           -> true when the Desk runs inside the shell (a parent window exists)
//   window.MIA_DESK_QUICK_VIEW.contractOf(row)    -> the message's contract for a Desk row (desk-model baseRow), or null
//   window.MIA_DESK_QUICK_VIEW.request(row, node) -> posts the request; `node` gets focus back when the shell closes it
(function (root) {
  'use strict';
  const OPEN = 'desk-quick-view', CLOSED = 'shell-quick-view-closed';
  const text = (v, n) => (v === null || v === undefined ? null : String(v).slice(0, n) || null);

  /** The contract of one Desk row: its Kite symbol and exchange, the Tracker leg and the idea it belongs to. */
  function contractOf(row) {
    if (!row || !row.symbol) return null;
    const src = row.src || {};
    return {symbol: text(row.symbol, 40), exchange: text(row.exchange, 8), positionId: text(row.positionId, 120), ideaId: text(row.ideaId, 120),
      label: text(src.display_name || src.name || src.contract_display || row.symbol, 120), underlying: text(src.underlying || (row.idea && row.idea.symbol), 40),
      kind: row.segment === 'STOCK' ? 'EQUITY' : row.segment === 'FNO' ? 'OPTION' : null};
  }

  function create(env) {
    const win = env.win;
    let opener = null;
    const framed = () => { try { return Boolean(win.parent) && win.parent !== win; } catch { return false; } };
    function request(row, node) {
      const contract = contractOf(row);
      if (!contract || !framed()) return false;
      opener = node || null;
      win.parent.postMessage({mm: OPEN, v: 1, contract}, win.location.origin);
      return true;
    }
    function onMessage(ev) {
      if (!ev || ev.source !== win.parent || ev.origin !== win.location.origin || !ev.data || ev.data.mm !== CLOSED || ev.data.v !== 1) return;
      const kept = opener;
      opener = null;
      // the case card may have been redrawn while the drawer was open: then its new Quick view button takes the focus
      const node = kept && kept.isConnected !== false ? kept : (win.document && win.document.querySelector('[data-quick-view="desk"]')) || null;
      if (node && typeof node.focus === 'function') node.focus();
    }
    win.addEventListener('message', onMessage);
    return {framed, contractOf, request, get opener() { return opener; }};
  }

  if (typeof module === 'object' && module.exports) { module.exports = {create, contractOf, OPEN, CLOSED}; return; }
  root.MIA_DESK_QUICK_VIEW = create({win: root});
})(typeof window !== 'undefined' ? window : globalThis);
