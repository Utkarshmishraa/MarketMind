// @ts-nocheck T-4123: JSDoc backlog of tsconfig.checkjs.json; delete this line once the file checks clean
"use strict";
// T-2507 / T-2509 W (design 8.1 / 8.4.3 / 8.2 Desk, owner 31 Oct 2026): the Desk's Size card, "Money needed per lot":
// what 1 lot needs, what it risks to the stop, how many lots your cash (or margin) covers and how many today's room
// allows. It states limits only. The app NEVER suggests or sets a size (AI and app rule): the server's at_most, kelly_*,
// alternatives and text are never read here.
// Option buying: cash per lot = premium + buy charges (the idea's server sizing block, risk_budget.idea_sizing:
// cash_per_lot, lots_that_fit_by_cash) with the Kite cash through the one account reader (lib/account-cash.js).
// Option selling, futures and shorts: the margin one lot needs comes from Kite's margin calculation, read for the
// SELECTED idea only (POST /api/ideas/risk-budget/size with exchange, tradingsymbol, kind and side:
// margin_per_lot, margin_as_of, lots_that_fit_by_margin, or null with unavailable.margin); a list row's block never
// carries it, so it says "margin read for the selected idea". Today's room is the server's room_today
// (lib/room-today.ts). Segment-generic: the kind and side come from the idea, never an option-buy default. Pure.
(function () {
  const {accountCash} = require('../account-cash.js');
  const {sentenceMoney} = require('../ui-core/money.js');
  const {istClock} = require('../ist-format.js');
  const num = v => (typeof v === 'number' && Number.isFinite(v) ? v : null);
  const lots = n => `${n} lot${n === 1 ? '' : 's'}`;
  const price2 = v => v.toLocaleString('en-IN', {minimumFractionDigits: 2, maximumFractionDigits: 2});
  /** T-2905: why the server has no charges, in words (its reason names a settings file). */
  const chargesWhy = reason => (/option buying only/.test(String(reason || '')) ? 'charges are worked out for option buying only'
    : reason ? 'the charge rates could not be read' : 'the server sent no charges');
  const NOTE = 'You pick the size; the app never suggests one.';
  const NOT_SELECTED = 'margin read for the selected idea';
  const DERIVATIVES = new Set(['NFO', 'BFO', 'MCX', 'CDS', 'BCD']);

  /**
   * The body of the selected idea's margin read, or null when none is needed (an option buy needs cash, not margin).
   * subject = {option, side 'BUY'|'SELL', exchange, tradingsymbol, lotSize, entry, stop}.
   */
  function marginRequest(subject) {
    const s = subject && typeof subject === 'object' ? subject : null;
    if (!s) return null;
    const side = String(s.side || '').toUpperCase() === 'SELL' ? 'SELL' : 'BUY';
    const symbol = String(s.tradingsymbol || '').toUpperCase();
    const exchange = String(s.exchange || '').toUpperCase();
    const kind = s.option ? 'OPTION' : DERIVATIVES.has(exchange) || /FUT$/.test(symbol) ? 'FUTURE' : 'EQUITY';
    if (kind === 'OPTION' && side === 'BUY') return null;
    const lot = num(s.lotSize) && s.lotSize > 0 ? s.lotSize : kind === 'EQUITY' ? 1 : null;
    return {exchange: exchange || null, tradingsymbol: symbol || null, kind, side, lot_size: lot, entry: num(s.entry), stop: num(s.stop)};
  }

  /**
   * sizing = the idea's server sizing block (or null); budget = GET /risk-budget (Kite cash); room = roomToday() result;
   * margin = the selected idea's margin read {data, error, loading} (undefined: not read for this row; only for an idea
   * whose marginRequest is not null).
   * -> {rows: [{key, label, value, tone}], note, margin: boolean}
   */
  function sizeView(sizing, {budget = null, room = null, margin = undefined} = {}) {
    const s = sizing && typeof sizing === 'object' ? sizing : null;
    const un = (s && s.unavailable && typeof s.unavailable === 'object') ? s.unavailable : {};
    const cash = accountCash(budget, {missing: 'Kite cash not read'});
    if (!s) return {rows: [{key: 'need', label: '1 lot needs', value: 'Not available: the idea has no sizing yet', tone: 'act'}], note: NOTE, margin: false};
    if (un.levels) return {rows: [{key: 'need', label: '1 lot needs', value: `Not available: ${un.levels}`, tone: 'act'}], note: NOTE, margin: false};
    const isMargin = margin !== undefined && margin !== null || (num(s.cash_per_lot) === null && Boolean(un.margin));
    const rows = [];
    // the selected idea's margin answer and, when it has no figure, why (one sentence for both margin rows)
    const m = margin || {};
    const md = isMargin && m.data && typeof m.data === 'object' ? m.data : null;
    const mWhy = margin === undefined || margin === null ? NOT_SELECTED : m.loading ? "reading Kite's margin for this idea…"
      : m.error ? `the margin read failed (${m.error})` : (md && md.unavailable && md.unavailable.margin) || 'Kite did not send a margin';
    if (isMargin) {
      const per = md ? num(md.margin_per_lot) : null;
      const at = md && md.margin_as_of ? istClock(md.margin_as_of) : '';
      rows.push({key: 'need', label: '1 lot needs (margin)', value: per !== null ? `${sentenceMoney(per)}${at ? ` (Kite, ${at})` : ' (Kite)'}` : `Not available: ${mWhy}`,
        tone: per !== null ? '' : m.loading ? 'mute' : 'act'});
    } else {
      const perLot = num(s.cash_per_lot);
      rows.push({key: 'need', label: '1 lot needs (cash)', value: perLot !== null ? sentenceMoney(perLot) : `Not available: ${un.cash || 'cash per lot not served'}`,
        tone: perLot !== null ? '' : 'act'});
    }
    const allIn = num(s.loss_per_lot_all_in), atStop = num(s.loss_per_lot_at_stop);
    const risk = allIn !== null ? allIn : atStop;
    rows.push({key: 'risk', label: 'Risks to the stop', value: risk === null ? 'Not available' : `${sentenceMoney(risk)} per lot${allIn !== null ? ' with charges' : ' before charges'}`,
      tone: risk === null ? 'act' : 'crit'});
    // T-2905 (T-373 acceptance; live 5 Nov: the card said 'with charges' but no charges figure and no break-even): the
    // server's round trip entry -> stop of 1 lot and, for an option, the premium at which the trade nets zero after
    // every charge (risk_budget.idea_sizing costs_per_lot, break_even_premium); nothing is computed here
    const costs = num(s.costs_per_lot);
    rows.push({key: 'charges', label: 'Round-trip charges', value: costs !== null ? `${sentenceMoney(costs)} per lot, in and out` : `Not available: ${chargesWhy(un.costs)}`,
      tone: costs !== null ? '' : 'mute'});
    if (Object.prototype.hasOwnProperty.call(s, 'break_even_premium')) {
      const be = num(s.break_even_premium);
      rows.push({key: 'breakeven', label: 'Break-even premium', value: be !== null ? `${price2(be)} (no gain or loss after charges)` : `Not available: ${chargesWhy(un.costs)}`,
        tone: be !== null ? '' : 'mute'});
    }
    if (isMargin) {
      const covers = md ? num(md.lots_that_fit_by_margin) : null;
      rows.push({key: 'covers', label: 'Margin covers', value: covers !== null ? `${lots(covers)}${cash.cash !== null ? ` (Kite cash ${sentenceMoney(cash.cash)})` : ''}` : `Not available: ${mWhy}`,
        tone: covers === null ? 'act' : covers < 1 ? 'crit' : ''});
    } else {
      const covers = num(s.lots_that_fit_by_cash);
      const why = cash.cash === null ? cash.cashReason : un.cash || 'not served';
      rows.push({key: 'covers', label: 'Cash covers', value: covers !== null ? `${lots(covers)}${cash.cash !== null ? ` (Kite cash ${sentenceMoney(cash.cash)})` : ''}` : `Not available: ${why}`,
        tone: covers === null ? 'act' : covers < 1 ? 'crit' : ''});
    }
    rows.push(roomRow(room, risk));
    return {rows, note: NOTE, margin: isMargin};
  }

  /** "Today's room allows N lots" from the served room_today (advisory, D-006); never a room figure when UNKNOWN. */
  function roomRow(room, risk) {
    const r = room && typeof room === 'object' ? room : null;
    const label = "Today's room allows";
    if (!r || r.state === 'NOT_SERVED' || r.state === 'UNKNOWN') return {key: 'room', label, value: `Not known${r && r.reason ? `: ${r.reason.replace(/^Not known: /, '')}` : ''}`, tone: 'mute'};
    if (r.state === 'NO_LIMIT') return {key: 'room', label, value: 'No limit set', tone: 'mute'};
    const left = num(r.left);
    const n = left !== null && risk !== null && risk > 0 ? Math.max(0, Math.floor(left / risk)) : null;
    return {key: 'room', label, value: n !== null ? lots(n) : 'Not known: the risk per lot is not known', tone: n === 0 ? 'crit' : n === null ? 'mute' : r.state === 'NEAR' ? 'act' : ''};
  }

  module.exports = Object.freeze({sizeView, marginRequest});
})();
