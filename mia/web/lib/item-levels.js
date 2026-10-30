"use strict";
// T-2383 (owner 30 Oct 07:08: "phone: glance AND decide"): the ONE reading of a queue card's levels (entry, stop,
// targets, trigger, spot, reward:risk as served), moved out of desk-logic/desk-rows.js (never a copy) so the shell's Alert box can
// show a new idea's entry, stop and risk without downloading the whole Desk row model. desk-rows.js reads it from here
// and re-exports it. Pure: no DOM, fetch, storage or clock. Decision support only.
(function () {
  const {num} = require('./desk-logic/fmt-core.js');

  function levelsOfItem(item, idea) {
    const pay = (item && item.payload) || {};
    const c = pay.contract || idea?.contract || null;
    const d = pay.detail || {};
    // T-863: an APPROACHING idea has no entry or stop yet (staged.py stores 0.0): a level <= 0 is unset, never "0.00",
    // and the event's price is then the SPOT, never an entry
    const approaching = /^APPROACHING$/i.test(String(pay.event_type || idea?.status || ''));
    const set = v => (num(v) && v > 0 ? v : null);
    const entry = approaching ? null : set(idea?.entry ?? pay.price);
    const stop = approaching ? null : set(d.stop ?? idea?.stop);
    const targets = d.targets ?? idea?.targets ?? [];
    // T-349 / T-1522: the server's reward_risk on the gate's basis, as served (the router attaches it on every path);
    // no reward:risk is worked out in the browser
    const rr = num(item?.reward_risk) ? item.reward_risk : null;
    return {pay, c, d, entry, stop, targets, rr, approaching, trigger: set(d.level), spot: set(d.spot ?? (approaching ? pay.price : null)), rrUsed: rr !== null ? (item?.rr_used || 'gate basis') : null};
  }
  // T-2111: the server's risk for one lot of a card (desk_action.py risk_1_lot.text, "Risk 1 lot: ₹2,380 (...)"), or ''
  const riskText = item => (item && item.risk_1_lot && typeof item.risk_1_lot.text === 'string' ? item.risk_1_lot.text : '');

  module.exports = Object.freeze({levelsOfItem, riskText});
})();
