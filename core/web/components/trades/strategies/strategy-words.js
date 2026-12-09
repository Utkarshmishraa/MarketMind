// T-3527 (owner 14 Nov 2026, multi-leg strategies Phase 2): the plain words of a strategy card (pure; the card and its
// test read them). Every figure comes from the trades service's workbench read (GET /api/trades/personal/strategy-workbench);
// nothing is computed here but its wording. Unknown is said as unknown with its reason, never 0; an unlimited loss or
// profit is said in words. These are descriptions of a structure, never an instruction to trade.
import {NO_VALUE, exactMoney, fixed, signedNumber} from '@/lib/ui-core/money.js';
import {kiteDisplayName} from '@/lib/personal-trades';
import {shortContract} from '../trades-words';

export const UNLIMITED = 'UNLIMITED';
export const UNKNOWN = 'Unknown';

const isNum = v => typeof v === 'number' && Number.isFinite(v);

/** Rupees, "Unlimited" for UNLIMITED, "Unknown" for anything not a number. */
export function moneyOrWord(value, opts = {}) {
  if (value === UNLIMITED) return 'Unlimited';
  return isNum(value) ? exactMoney(value, opts) : UNKNOWN;
}

/** "Net debit ₹4,500.00 paid at entry" / "Net credit ₹1,200.00 received at entry" / "No net premium". */
export function netWords(payoff) {
  if (!payoff || payoff.state !== 'ok' || !isNum(payoff.net_premium)) return UNKNOWN;
  if (payoff.net === 'DEBIT') return `Net debit ${exactMoney(payoff.net_premium)} paid at entry`;
  if (payoff.net === 'CREDIT') return `Net credit ${exactMoney(-payoff.net_premium)} received at entry`;
  return 'No net premium';
}

const KIND = {OPTION: null, FUTURE: 'FUT', EQUITY: 'EQ'};
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

/** "24 Nov 2026" from "2026-11-24" (a date, no clock). */
export function dayWords(iso) {
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(iso || ''));
  return m ? `${Number(m[3])} ${MONTHS[Number(m[2]) - 1]} ${m[1]}` : NO_VALUE;
}

/** One leg's facts in the card's table: side, kind (CE / PE / FUT / EQ), strike, expiry, quantity. */
export function legFacts(leg) {
  const kind = leg?.instrument_type === 'OPTION' ? leg.option_right : KIND[leg?.instrument_type] || NO_VALUE;
  const qty = isNum(leg?.quantity) ? leg.quantity : null;
  return {side: leg?.transaction_side || NO_VALUE, kind, strike: isNum(leg?.strike) ? leg.strike.toLocaleString('en-IN') : NO_VALUE,
    expiry: leg?.expiry ? dayWords(leg.expiry) : NO_VALUE, qty: qty === null ? NO_VALUE : qty.toLocaleString('en-IN'),
    symbol: leg?.tradingsymbol || NO_VALUE};
}

/** The breakevens in words: "25,060" / "24,800 and 25,400" / "None in range" / Unknown. T-3931 (live 17 Nov:
 *  "Breakeven 25,377.3"): a level that is not a whole number is a price, said with two decimals ("25,377.30"). */
export function breakevenWords(payoff) {
  if (!payoff || payoff.state !== 'ok' || !Array.isArray(payoff.breakevens)) return UNKNOWN;
  if (!payoff.breakevens.length) return 'None (the result never crosses zero)';
  return payoff.breakevens.map(b => (Number.isInteger(Number(b)) ? Number(b).toLocaleString('en-IN') : fixed(Number(b)))).join(' and ');
}

/** One leg's contract in the page's short words ("NIFTY Nov 25150 Call", "BANKNIFTY Jan future"; a share: its
 *  symbol), from its Kite trading symbol; '' when the leg names none. */
export function legName(leg) {
  const symbol = String(leg?.tradingsymbol || '').trim();
  return symbol ? shortContract(kiteDisplayName({tradingsymbol: symbol, underlying: leg?.underlying || undefined})) : '';
}

// the quality of the inputs, in words (strategy_math QUALITY_ORDER)
export const QUALITY_WORDS = Object.freeze({
  LIVE: 'Live prices',
  STALE: 'Stale prices',
  OFF_MARKET: 'Market closed: last prices',
  MISSING: 'No price',
});

/** The input labels a card shows beside its figures: MODELLED Greeks, STALE / OFF_MARKET / MISSING prices. */
export function inputLabels(math) {
  const out = [];
  const q = math?.mark?.quality;
  if (q && q !== 'LIVE') out.push({key: q, words: QUALITY_WORDS[q] || q, tone: q === 'OFF_MARKET' ? 'info' : 'act'});
  if (math?.mark?.state === 'ok' && math.mark.totals && math.mark.totals.delta !== undefined) {
    out.push({key: 'MODELLED', words: 'Greeks modelled', tone: 'info'});
  }
  return out;
}

/** The combined P&L: the legs' booked figure when known, else the modelled mark (labelled), else unknown with why. */
export function pnlWords(strategy) {
  const booked = strategy?.pnl;
  if (booked && isNum(booked.total)) return {value: exactMoney(booked.total, {sign: true}), note: 'from your legs (realised + open)'};
  const modelled = strategy?.math?.mark?.totals?.pnl;
  if (isNum(modelled)) return {value: exactMoney(modelled, {sign: true}), note: 'modelled from prices now against entry prices'};
  return {value: UNKNOWN, note: booked?.reason || strategy?.math?.mark?.incomplete?.value || strategy?.math?.reason || 'no figure for a leg'};
}

const GREEKS = [['delta', 'Delta', 2], ['gamma', 'Gamma', 4], ['vega', 'Vega', 2], ['theta_session', 'Theta / session', 2]];

export const NOT_LIVE = 'Not live';

/** T-3578: off-market the underlying has no live price, only its last close: the Greeks are not live and the card names
 * that close ("Live Greeks unavailable while the market is closed · last close 25,050 13 Nov 2026"). Null in session or
 * when the mark is not read. The old close is named as the last close, never shown as a price now. */
export function closedGreeksWords(mark) {
  if (!mark || mark.state !== 'ok' || mark.underlying?.quality !== 'OFF_MARKET') return null;
  const px = mark.underlying.price;
  const close = isNum(px) ? px.toLocaleString('en-IN', {maximumFractionDigits: 2}) : UNKNOWN.toLowerCase();
  const day = mark.underlying.at ? ` ${dayWords(mark.underlying.at)}` : '';
  return `Live Greeks unavailable while the market is closed · last close ${close}${day}`;
}

/** The summed Greeks [{key, label, value}] (Unknown with the reason when a leg has none; Not live off-market). */
export function greekRows(mark) {
  if (!mark || mark.state !== 'ok') return GREEKS.map(([key, label]) => ({key, label, value: UNKNOWN}));
  if (closedGreeksWords(mark)) return GREEKS.map(([key, label]) => ({key, label, value: NOT_LIVE}));
  return GREEKS.map(([key, label, digits]) => {
    const v = mark.totals?.[key];
    return {key, label, value: isNum(v) ? v.toLocaleString('en-IN', {maximumFractionDigits: digits}) : UNKNOWN};
  });
}

/** Why a part is unknown, in one line (its own reason, else the strategy's). */
export function whyUnknown(part, math) {
  return part?.reason || (part?.unavailable && Object.values(part.unavailable).join('; ')) || math?.reason
    || (part?.incomplete && Object.values(part.incomplete).join('; ')) || 'not available';
}

/** Kite's margin calculation in words; never presented as a loss. */
export function marginWords(margin) {
  if (margin?.state === 'ok' && isNum(margin.final)) {
    const benefit = isNum(margin.benefit) && margin.benefit > 0 ? `; the legs together save ${exactMoney(margin.benefit)}` : '';
    // T-4271: the card prices each leg at its entry price; "Margin now" at the top is Kite's figure at the market price now
    return {value: exactMoney(margin.final), note: `Kite's margin calculation with each leg at its entry price${benefit}`};
  }
  return {value: 'Not read', note: margin?.reason || 'not read'};
}

/** T-3551: the legs' charges at their entry prices: Kite's charges calculation where it answered, else the modelled
 * charges said as modelled; a total that cannot be stated is "Not stated" with the reason, never 0. */
export function chargesWords(charges) {
  if (charges?.state === 'ok' && isNum(charges.total)) {
    const kite = charges.source === 'KITE';
    return {value: exactMoney(charges.total),
      note: kite ? "Kite's charges calculation, entry side (the exit is charged again)"
        : 'modelled (Kite did not price it), entry side (the exit is charged again)'};
  }
  if (charges?.state === 'ok') {
    const missing = Array.isArray(charges.unpriced) && charges.unpriced.length ? charges.unpriced.join(', ') : 'a leg';
    return {value: 'Not stated', note: `${missing} could not be priced`};
  }
  return {value: 'Not read', note: charges?.reason || 'not read'};
}

/** The stress grid as rows: one per underlying move, a column per IV shift (rupee change of the model value). */
export function stressTable(stress) {
  if (!stress || stress.state !== 'ok' || !Array.isArray(stress.grid)) return null;
  const shifts = [...new Set(stress.grid.map(g => g.iv_shift_points))].sort((a, b) => a - b);
  const moves = [...new Set(stress.grid.map(g => g.move_pct))].sort((a, b) => a - b);
  const at = (m, s) => stress.grid.find(g => g.move_pct === m && g.iv_shift_points === s)?.change;
  return {shifts, rows: moves.map(m => ({move: m, cells: shifts.map(s => at(m, s))}))};
}

export const movePct = v => signedNumber(v, 0, '%');   // the shared signed formatter (lib/ui-core/money.js)
export const points = v => (v === 0 ? 'IV as now' : `IV ${v > 0 ? '+' : '−'}${Math.abs(v)} pts`);
