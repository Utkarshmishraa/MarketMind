// T-1510 (owner 23 Oct 22:05: "chart should always show underlying and option charts together... maybe build a generic
// component for that"; 22:10: "the charts level and timeframe are not getting synced properly"): the pure pairing model of
// the ONE paired chart (PairedChart.jsx), used by the Charts page and the Contract quick view. No DOM, no network.
// - resolvePair: any symbol (a Kite option / future symbol, a Tracker leg, an option idea, a plain stock or index) -> the
//   pair it is shown with: option or future -> its underlying index or stock on top, the contract below; anything else ->
//   one pane.
// - alignedTimes / withWhitespace: lightweight-charts places bars by their index, not their time, so a sparse option
//   series (minutes without a trade) drew wider bars than its underlying and the candles of one time were not under each
//   other. Both panes get the union of both panes' candle times; a time a pane has no candle for is a whitespace bar.
// - paneLevels: the idea and trade lines of a pane from ONE rule for every pane and every timeframe (MIA levels vs YOUR
//   GTT / own stop on the contract, the idea's invalidation / trigger and your invalidation on the underlying).
// Read-only research display: nothing here places, changes or suggests an order.
import {ideaLevelsFor} from '@/lib/chart-history';
import {INDEX_SYMBOLS, contractLabel, isOptionTrade, tradeLines} from './model';
import {INDICES} from './quick-contract';

const MONTHS = 'JAN|FEB|MAR|APR|MAY|JUN|JUL|AUG|SEP|OCT|NOV|DEC';
// The Kite tradingsymbol shapes the Tracker, the ideas and the server already carry (e.g. NIFTY26OCT25200CE,
// NIFTY26O1325200CE, NIFTY26OCTFUT): monthly option NAME YY MON STRIKE CE|PE, weekly option NAME YY M DD STRIKE CE|PE
// (M = 1-9, O, N, D), future NAME YY MON FUT. The name is never guessed beyond that: an unknown shape is one pane.
const MONTHLY_OPTION = new RegExp(`^([A-Z0-9&-]+?)(\\d{2})(${MONTHS})(\\d+(?:\\.\\d+)?)(CE|PE)$`);
const WEEKLY_OPTION = /^([A-Z0-9&-]+?)(\d{2})([1-9OND])(\d{2})(\d+(?:\.\d+)?)(CE|PE)$/;
const FUTURE = new RegExp(`^([A-Z0-9&-]+?)(\\d{2})(${MONTHS})FUT$`);
export const BSE_INDICES = ['SENSEX', 'BANKEX'];
const clean = v => String(v ?? '').trim().toUpperCase().replace(/^(NSE|NFO|BSE|BFO):/, '');

/** A Kite option / future symbol -> {kind: 'option' | 'future', underlying, strike?, optionType?}; null for anything else. */
export function parseKiteSymbol(symbol) {
  const s = clean(symbol);
  let m = MONTHLY_OPTION.exec(s) || WEEKLY_OPTION.exec(s);
  if (m) return {kind: 'option', underlying: m[1], strike: Number(m.at(-2)), optionType: m.at(-1)};
  m = FUTURE.exec(s);
  return m ? {kind: 'future', underlying: m[1]} : null;
}

/** The chart identity of an underlying: an index by its name (BSE indices on BSE), a stock on NSE (no exchange sent). */
export function underlyingIdentity(name) {
  const symbol = clean(name);
  if (!symbol) return null;
  const index = INDEX_SYMBOLS.includes(symbol) || BSE_INDICES.includes(symbol);
  return {symbol, exchange: BSE_INDICES.includes(symbol) ? 'BSE' : null, label: INDICES.find(i => i.symbol === symbol)?.label || symbol,
    index, freezeKind: index ? 'index' : 'cas'};
}

/**
 * The pair of anything a chart is opened on. `input`: {symbol | tradingsymbol, exchange, kind, underlying, label |
 * display_name}. Returns {mode: 'pair', underlying, contract} (contract.kind 'option' | 'future') or {mode: 'single',
 * single} (a plain stock or index, or a derivative whose underlying cannot be told: never guessed).
 */
export function resolvePair(input) {
  if (!input || typeof input !== 'object') return null;
  const symbol = clean(input.tradingsymbol || input.symbol);
  if (!symbol) return null;
  const kindIn = String(input.kind || '').toUpperCase();
  const parsed = parseKiteSymbol(symbol);
  const kind = kindIn === 'OPTION' || ['CE', 'PE'].includes(String(input.option_type || input.optionType || '').toUpperCase()) ? 'option'
    : kindIn === 'FUTURE' ? 'future' : kindIn === 'EQUITY' ? null : parsed?.kind || null;
  const exchangeIn = clean(input.exchange);
  const label = String(input.label || input.display_name || input.name || '').trim() || symbol;
  const underlying = kind ? underlyingIdentity(input.underlying || parsed?.underlying) : null;
  if (!kind || !underlying || underlying.symbol === symbol) {
    const index = INDEX_SYMBOLS.includes(symbol) || BSE_INDICES.includes(symbol);
    return {mode: 'single', single: {symbol, exchange: index ? (BSE_INDICES.includes(symbol) ? 'BSE' : null) : exchangeIn || null,
      label: index ? underlyingIdentity(symbol).label : label, index, freezeKind: index ? 'index' : kind ? null : 'cas'}};
  }
  const exchange = exchangeIn || (BSE_INDICES.includes(underlying.symbol) ? 'BFO' : 'NFO');
  return {mode: 'pair', underlying, contract: {symbol, exchange, label, kind, freezeKind: null}};
}

/** A Tracker leg's pair (its option / future contract with its underlying; an equity leg is one pane). */
export function pairForTrade(trade) {
  if (!trade) return null;
  return resolvePair({tradingsymbol: trade.tradingsymbol, exchange: trade.exchange, underlying: trade.underlying,
    kind: isOptionTrade(trade) ? 'OPTION' : trade.kind, label: contractLabel(trade)});
}

/** An option idea's pair (its exact contract; a missing contract symbol stays unavailable, never guessed). */
export function pairForIdea(idea) {
  if (String(idea?.kind || '').toUpperCase() !== 'OPTION') return null;
  const c = idea.contract && typeof idea.contract === 'object' ? idea.contract : {};
  const symbol = clean(c.tradingsymbol || idea.tradingsymbol);
  if (!symbol) return null;
  const pair = resolvePair({symbol, exchange: c.exchange || idea.option_exchange, underlying: idea.underlying || idea.symbol, kind: 'OPTION',
    label: c.display_name || c.label || symbol});
  return pair?.mode === 'pair' ? pair : null;
}

// ── aligned bars ───────────────────────────────────────────────────────────────────────────────────────────────

/** Every candle time of the given candle lists, ascending, once each. */
export function alignedTimes(...lists) {
  const set = new Set();
  for (const list of lists) for (const c of Array.isArray(list) ? list : []) if (Number.isFinite(c?.time)) set.add(c.time);
  return [...set].sort((a, b) => a - b);
}

/** `candles` plus a whitespace bar {time, whitespace: true} at each of `times` it has no candle for, in time order.
 * T-2161: a pane with no candles yet draws nothing, never a whitespace-only series. lightweight-charts 5.2 then drops
 * the whitespace points on the next repaints (time scale 6 points instead of 9), so a sparse option's candles stood
 * under the underlying's candles of other times and the shared crosshair named the wrong bar. */
export function withWhitespace(candles, times) {
  const list = Array.isArray(candles) ? candles : [];
  if (!list.length || !Array.isArray(times) || !times.length) return list;
  const have = new Set(list.map(c => c.time));
  const gaps = times.filter(t => !have.has(t)).map(time => ({time, whitespace: true}));
  return gaps.length ? [...list, ...gaps].sort((a, b) => a.time - b.time) : list;
}

/** A stable string of a time list (equal lists, equal strings), so a pane re-renders only when its bars change. */
export const timesSignature = times => (Array.isArray(times) && times.length ? `${times.length}:${times[0]}:${times.at(-1)}:${times.reduce((s, t) => (s + t) % 1e9, 0)}` : '');

// ── levels ─────────────────────────────────────────────────────────────────────────────────────────────────────

/**
 * The idea and trade lines of one pane. role 'contract' (or 'single'): the ideas priced on this contract (entry, stop,
 * targets) and your leg's MIA levels vs YOUR GTT / own stop (model.tradeLines, T-1311); role 'underlying': the ideas'
 * underlying invalidation and trigger, an equity idea's levels, and your leg's underlying invalidation. The same rule on
 * every pane and every timeframe: price levels never depend on the candle interval.
 */
export function paneLevels({role, symbol, trade = null, fills = [], journalOk = true, ideas = []}) {
  const idea = ideaLevelsFor(symbol, ideas);
  const mine = trade ? tradeLines(trade, fills, {basis: role === 'underlying' ? 'underlying' : 'premium', journalOk}) : {lines: [], notes: []};
  return {lines: [...idea, ...mine.lines], notes: mine.notes};
}

/** "TITLE@price|..." of the lines a pane draws, for the page's data attributes and the tests (one entry per line). */
export const levelKeys = lines => (lines || []).map(l => `${l.title}@${l.price}`).sort().join('|');
