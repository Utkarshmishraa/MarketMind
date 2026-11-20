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
// T-3923 (live 17 Nov 2026: a cash stock idea read "1 lot needs (margin) Not available ...", "Break-even premium" and
// "per lot"): a stock is sized in shares. The server's sizing says so (`unit: 'shares'`, lot size 1) and serves the
// share's own facts (`entry_facts`, risk_budget.entry_facts: the price with buy charges, the charges, the shares the
// Kite cash covers); a cash stock buy pays the price, so it reads no margin and has no premium rows.
(function () {
  const {accountCash} = require('../account-cash.js');
  const {sentenceMoney} = require('../ui-core/money.js');
  const {istClock} = require('../ist-format.js');
  const num = v => (typeof v === 'number' && Number.isFinite(v) ? v : null);
  const lots = n => `${n} lot${n === 1 ? '' : 's'}`;
  const shares = n => `${n} share${n === 1 ? '' : 's'}`;
  /** A stock idea's sizing (the server's own word: sized in shares, never lots). */
  const inShares = s => Boolean(s && s.unit === 'shares');
  const price2 = v => v.toLocaleString('en-IN', {minimumFractionDigits: 2, maximumFractionDigits: 2});
  /** T-2905: why the server has no charges, in words (its reason names a settings file). */
  const chargesWhy = reason => (/option buying only/.test(String(reason || '')) ? 'charges are worked out for option buying only'
    : reason ? 'the charge rates could not be read' : 'the server sent no charges');
  const NOTE = 'You pick the size; the app never suggests one.';
  const NOT_SELECTED = 'margin read for the selected idea';
  const DERIVATIVES = new Set(['NFO', 'BFO', 'MCX', 'CDS', 'BCD']);

  /**
   * The body of the selected idea's margin read, or null when none is needed (an option buy and a cash stock buy need
   * cash, not margin).
   * subject = {option, side 'BUY'|'SELL', exchange, tradingsymbol, lotSize, entry, stop}.
   */
  function marginRequest(subject) {
    const s = subject && typeof subject === 'object' ? subject : null;
    if (!s) return null;
    const side = String(s.side || '').toUpperCase() === 'SELL' ? 'SELL' : 'BUY';
    const symbol = String(s.tradingsymbol || '').toUpperCase();
    const exchange = String(s.exchange || '').toUpperCase();
    const kind = s.option ? 'OPTION' : DERIVATIVES.has(exchange) || /FUT$/.test(symbol) ? 'FUTURE' : 'EQUITY';
    if ((kind === 'OPTION' || kind === 'EQUITY') && side === 'BUY') return null;
    const lot = num(s.lotSize) && s.lotSize > 0 ? s.lotSize : kind === 'EQUITY' ? 1 : null;
    return {exchange: exchange || null, tradingsymbol: symbol || null, kind, side, lot_size: lot, entry: num(s.entry), stop: num(s.stop)};
  }

  /**
   * sizing = the idea's server sizing block (or null); budget = GET /risk-budget (Kite cash); room = roomToday() result;
   * margin = the selected idea's margin read {data, error, loading} (undefined: not read for this row; only for an idea
   * whose marginRequest is not null).
   * -> {rows: [{key, label, value, tone}], note, margin: boolean, unit: 'lot' | 'share'}
   */
  function sizeView(sizing, {budget = null, room = null, margin = undefined} = {}) {
    const s = sizing && typeof sizing === 'object' ? sizing : null;
    const un = (s && s.unavailable && typeof s.unavailable === 'object') ? s.unavailable : {};
    const cash = accountCash(budget, {missing: 'Kite cash not read'});
    const share = inShares(s);
    const unit = share ? 'share' : 'lot', count = share ? shares : lots;
    if (!s) return {rows: [{key: 'need', label: '1 lot needs', value: 'Not available: the idea has no sizing yet', tone: 'act'}], note: NOTE, margin: false, unit};
    if (un.levels) return {rows: [{key: 'need', label: `1 ${unit} needs`, value: `Not available: ${un.levels}`, tone: 'act'}], note: NOTE, margin: false, unit};
    // a stock reads margin only when its margin was asked for (a short); a stock buy is cash
    const isMargin = margin !== undefined && margin !== null || (!share && num(s.cash_per_lot) === null && Boolean(un.margin));
    const ef = share && s.entry_facts && typeof s.entry_facts === 'object' ? s.entry_facts : {};
    const efWhy = key => (ef.unknown && typeof ef.unknown === 'object' && typeof ef.unknown[key] === 'string' ? ef.unknown[key] : '');
    // the server works a share's charges out at the intraday rates (its charges_basis says so): said beside each figure
    const intraday = share && /intraday/i.test(String(ef.charges_basis || ''));
    const rows = [];
    // the selected idea's margin answer and, when it has no figure, why (one sentence for both margin rows)
    const m = margin || {};
    const md = isMargin && m.data && typeof m.data === 'object' ? m.data : null;
    const mWhy = margin === undefined || margin === null ? NOT_SELECTED : m.loading ? "reading Kite's margin for this idea…"
      : m.error ? `the margin read failed (${m.error})` : (md && md.unavailable && md.unavailable.margin) || 'Kite did not send a margin';
    if (isMargin) {
      const per = md ? num(md.margin_per_lot) : null;
      const at = md && md.margin_as_of ? istClock(md.margin_as_of) : '';
      rows.push({key: 'need', label: `1 ${unit} needs (margin)`, value: per !== null ? `${sentenceMoney(per)}${at ? ` (Kite, ${at})` : ' (Kite)'}` : `Not available: ${mWhy}`,
        tone: per !== null ? '' : m.loading ? 'mute' : 'act'});
    } else if (share) {
      const withCharges = num(ef.worst_case_per_lot), price = num(ef.one_lot_cost);
      rows.push({key: 'need', label: '1 share needs (cash)', value: withCharges !== null ? `${sentenceMoney(withCharges)} (the price and buy charges${intraday ? ', intraday rates' : ''})`
        : price !== null ? `${sentenceMoney(price)} (the price, before charges)` : 'Not available: the share price was not served',
        tone: withCharges !== null || price !== null ? '' : 'act'});
    } else {
      const perLot = num(s.cash_per_lot);
      rows.push({key: 'need', label: '1 lot needs (cash)', value: perLot !== null ? sentenceMoney(perLot) : `Not available: ${un.cash || 'cash per lot not served'}`,
        tone: perLot !== null ? '' : 'act'});
    }
    const allIn = num(s.loss_per_lot_all_in), atStop = num(s.loss_per_lot_at_stop);
    const risk = allIn !== null ? allIn : atStop;
    rows.push({key: 'risk', label: 'Risks to the stop', value: risk === null ? 'Not available' : `${sentenceMoney(risk)} per ${unit}${allIn !== null ? ' with charges' : ' before charges'}`,
      tone: risk === null ? 'act' : 'crit'});
    // T-3742: what the paper capital would do with one lot of this card, the server's own sentence (ideas/paper_capital.py
    // card_sizing: the paper replay's sizing functions); SIMULATED and UNCALIBRATED, said in the label; a fact, never advice
    const paper = s.paper_capital && typeof s.paper_capital === 'object' && typeof s.paper_capital.text === 'string' ? s.paper_capital : null;
    if (paper) rows.push({key: 'paper', label: 'On paper capital (simulated, uncalibrated)', value: paper.text, tone: paper.status === 'FITS' ? '' : 'act'});
    // T-2905 (T-373 acceptance; live 5 Nov: the card said 'with charges' but no charges figure and no break-even): the
    // server's round trip entry -> stop of 1 lot and, for an option, the premium at which the trade nets zero after
    // every charge (risk_budget.idea_sizing costs_per_lot, break_even_premium); nothing is computed here
    const costs = share ? num(ef.charges_per_lot) : num(s.costs_per_lot);
    rows.push({key: 'charges', label: 'Round-trip charges', value: costs !== null ? `${sentenceMoney(costs)} per ${unit}, in and out${intraday ? ' (intraday rates)' : ''}`
      : `Not available: ${share ? 'the charge rates could not be read' : chargesWhy(un.costs)}`,
      tone: costs !== null ? '' : 'mute'});
    if (!share && Object.prototype.hasOwnProperty.call(s, 'break_even_premium')) {   // a premium belongs to an option
      const be = num(s.break_even_premium);
      rows.push({key: 'breakeven', label: 'Break-even premium', value: be !== null ? `${price2(be)} (no gain or loss after charges)` : `Not available: ${chargesWhy(un.costs)}`,
        tone: be !== null ? '' : 'mute'});
    }
    if (isMargin) {
      const covers = md ? num(md.lots_that_fit_by_margin) : null;
      rows.push({key: 'covers', label: 'Margin covers', value: covers !== null ? `${count(covers)}${cash.cash !== null ? ` (Kite cash ${sentenceMoney(cash.cash)})` : ''}` : `Not available: ${mWhy}`,
        tone: covers === null ? 'act' : covers < 1 ? 'crit' : ''});
    } else {
      const covers = share ? num(ef.lots_cash_covers) : num(s.lots_that_fit_by_cash);
      const why = cash.cash === null ? cash.cashReason : (share ? efWhy('lots_cash_covers') : un.cash) || 'not served';
      rows.push({key: 'covers', label: 'Cash covers', value: covers !== null ? `${count(covers)}${cash.cash !== null ? ` (Kite cash ${sentenceMoney(cash.cash)})` : ''}` : `Not available: ${why}`,
        tone: covers === null ? 'act' : covers < 1 ? 'crit' : ''});
    }
    rows.push(roomRow(room, risk, unit, count));
    return {rows, note: NOTE, margin: isMargin, unit};
  }

  /** "Today's room allows N lots" (N shares for a stock) from the served room_today (advisory, D-006); never a room
   *  figure when UNKNOWN. */
  function roomRow(room, risk, unit = 'lot', count = lots) {
    const r = room && typeof room === 'object' ? room : null;
    const label = "Today's room allows";
    if (!r || r.state === 'NOT_SERVED' || r.state === 'UNKNOWN') return {key: 'room', label, value: `Not known${r && r.reason ? `: ${r.reason.replace(/^Not known: /, '')}` : ''}`, tone: 'mute'};
    if (r.state === 'NO_LIMIT') return {key: 'room', label, value: 'No limit set', tone: 'mute'};
    const left = num(r.left);
    const n = left !== null && risk !== null && risk > 0 ? Math.max(0, Math.floor(left / risk)) : null;
    return {key: 'room', label, value: n !== null ? count(n) : `Not known: the risk per ${unit} is not known`, tone: n === 0 ? 'crit' : n === null ? 'mute' : r.state === 'NEAR' ? 'act' : ''};
  }

  module.exports = Object.freeze({sizeView, marginRequest});
})();
