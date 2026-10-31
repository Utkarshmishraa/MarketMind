"use strict";
// T-2507 (design 8.1 / 8.4.3 / 8.2 Desk, owner 31 Oct 2026): the Desk's Size card, "Money needed per lot": what 1 lot needs,
// what it risks to the stop, how many lots your cash (or margin) covers and how many today's room allows. It states limits
// only. The app NEVER suggests or sets a size (AI and app rule): the server's at_most, kelly_*, alternatives and text are
// never read here.
// Reads the idea's server sizing block (risk_budget.idea_sizing, the case detail's `sizing`) and the Kite cash through the
// one account reader (lib/account-cash.js). Option buying: cash per lot = premium + buy charges (cash_per_lot) and the lots
// the cash covers (lots_that_fit_by_cash). Option selling and futures need SPAN + exposure margin, which the server does not
// serve yet (T-2509 adds margin_per_lot and lots_that_fit_by_margin; until then it says "not available yet" with the
// server's reason). Today's room comes from lib/room-today.js (no limit set until T-2509 serves room_today). Pure.
(function () {
  const {accountCash} = require('../account-cash.js');
  const {sentenceMoney} = require('../ui-core/money.js');
  const num = v => (typeof v === 'number' && Number.isFinite(v) ? v : null);
  const lots = n => `${n} lot${n === 1 ? '' : 's'}`;
  const NOTE = 'You pick the size; the app never suggests one.';

  /**
   * sizing = the idea's server sizing block (or null); budget = GET /risk-budget (Kite cash); room = roomToday() result.
   * -> {rows: [{key, label, value, tone}], note, margin: boolean}
   */
  function sizeView(sizing, {budget = null, room = null} = {}) {
    const s = sizing && typeof sizing === 'object' ? sizing : null;
    const un = (s && s.unavailable && typeof s.unavailable === 'object') ? s.unavailable : {};
    const cash = accountCash(budget, {missing: 'Kite cash not read'});
    if (!s) return {rows: [{key: 'need', label: '1 lot needs', value: 'Not available: the idea has no sizing yet', tone: 'act'}], note: NOTE, margin: false};
    if (un.levels) return {rows: [{key: 'need', label: '1 lot needs', value: `Not available: ${un.levels}`, tone: 'act'}], note: NOTE, margin: false};
    const margin = num(s.cash_per_lot) === null && (Boolean(un.margin) || num(s.margin_per_lot) !== null);
    const perLot = margin ? num(s.margin_per_lot) : num(s.cash_per_lot);
    const rows = [];
    rows.push({key: 'need', label: margin ? '1 lot needs (margin)' : '1 lot needs (cash)',
      value: perLot !== null ? sentenceMoney(perLot) : margin ? `Not available yet: ${un.margin || 'margin not served'}` : `Not available: ${un.cash || 'cash per lot not served'}`,
      tone: perLot !== null ? '' : 'act'});
    const allIn = num(s.loss_per_lot_all_in), atStop = num(s.loss_per_lot_at_stop);
    const risk = allIn !== null ? allIn : atStop;
    rows.push({key: 'risk', label: 'Risks to the stop', value: risk === null ? 'Not available' : `${sentenceMoney(risk)} per lot${allIn !== null ? ' with charges' : ' before charges'}`,
      tone: risk === null ? 'act' : 'crit'});
    const covers = margin ? num(s.lots_that_fit_by_margin) : num(s.lots_that_fit_by_cash);
    const coversWhy = cash.cash === null ? cash.cashReason : un.cash || un.margin || 'not served';
    rows.push({key: 'covers', label: margin ? 'Margin covers' : 'Cash covers',
      value: covers !== null ? `${lots(covers)}${!margin && cash.cash !== null ? ` (Kite cash ${sentenceMoney(cash.cash)})` : ''}` : margin ? 'Not available yet' : `Not available: ${coversWhy}`,
      tone: covers === null ? 'act' : covers < 1 ? 'crit' : ''});
    const left = room && num(room.left);
    const roomLots = left !== null && risk !== null && risk > 0 ? Math.max(0, Math.floor(left / risk)) : null;
    rows.push({key: 'room', label: "Today's room allows", value: roomLots !== null ? lots(roomLots) : 'No limit set',
      tone: roomLots === 0 ? 'crit' : roomLots === null ? 'mute' : ''});
    return {rows, note: NOTE, margin};
  }

  module.exports = Object.freeze({sizeView});
})();
