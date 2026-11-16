// T-1697: the light half of the Contract quick view's rules: the one clean contract shape every opener passes through
// (quickContract) and the small value readers it shares with ./quick-view-model.js. The app shell imports it on every page
// (./quick-view-context.jsx: the provider and <ContractLink>), so it imports nothing; the full view model (with the
// Charts model and the candle-history rules, ~14 KB gzip) loads only with the quick view's drawer or the Charts page.
// Pure, no DOM, no network. T-3660: the index lists are lib/indices.js (the one list, from kite_names.py), never a copy.
import {CHAIN_INDEX_LIST, INDEX_LIST, INDEX_ROOTS} from '../../lib/indices.js';
/** Every recorded index's F&O root (NIFTY ... SENSEX50). */
const INDEX_SYMBOLS = INDEX_ROOTS;
/** Every recorded index with its plain name (the Charts rail, the News page's index filter). */
export const ALL_INDICES = INDEX_LIST;
/** The indices whose option chain market-data serves (the Option chain's index row and its OI reads). */
export const INDICES = CHAIN_INDEX_LIST;
export const CHAIN_INDEX_SYMBOLS = Object.freeze(CHAIN_INDEX_LIST.map(i => i.symbol));
/** An index whose option chain (and its OI) market-data serves. */
export const isChainIndex = s => CHAIN_INDEX_SYMBOLS.includes(String(s || '').trim().toUpperCase().replace(/^(NSE|BSE):/, ''));
/** Any recorded index's F&O root (an NSE: / BSE: prefix and case ignored). */
export const isIndexSymbol = s => INDEX_SYMBOLS.includes(String(s || '').trim().toUpperCase().replace(/^(NSE|BSE):/, ''));
const SYMBOL = /^[A-Z0-9&_.-]{1,40}$/;
const EXCHANGES = new Set(['NSE', 'BSE', 'NFO', 'BFO', 'MCX', 'CDS']);
export const num = v => (v === null || v === undefined || v === '' || !Number.isFinite(Number(v)) ? null : Number(v));
export const str = v => (typeof v === 'string' ? v.trim() : v === null || v === undefined ? '' : String(v).trim());
export const toMs = v => { const t = typeof v === 'number' ? (v < 1e11 ? v * 1000 : v) : Date.parse(v || ''); return Number.isFinite(t) ? t : null; };

/**
 * What an opener passes (a Tracker leg, a monitor row, a chain row, a news ticker or the Desk's message), cleaned into one
 * shape; null when there is no readable symbol. Untrusted input (the Desk frame's message) passes through here too, so
 * only a plain Kite-style symbol, a known exchange and plain-text fields survive.
 */
export function quickContract(input) {
  if (!input || typeof input !== 'object') return null;
  const symbol = str(input.symbol || input.tradingsymbol).toUpperCase().replace(/^(NSE|NFO|BSE|BFO):/, '');
  if (!SYMBOL.test(symbol)) return null;
  const exchangeRaw = str(input.exchange).toUpperCase();
  // No exchange given (an alert names only the Kite symbol): a Kite F&O symbol (digits, then CE / PE / FUT) is on NFO, or
  // BFO for the BSE indices; anything else stays unknown (the candle read then sends none).
  const exchange = EXCHANGES.has(exchangeRaw) ? exchangeRaw
    : /\d.*(CE|PE|FUT)$/.test(symbol) ? (/^(SENSEX|BANKEX)/.test(symbol) ? 'BFO' : 'NFO') : null;
  const facts = input.facts && typeof input.facts === 'object' ? input.facts : {};
  const optionType = ['CE', 'PE'].includes(str(input.optionType || input.option_type).toUpperCase()) ? str(input.optionType || input.option_type).toUpperCase() : null;
  const clean = (v, n = 80) => str(v).slice(0, n) || null;
  const positionId = clean(input.positionId ?? input.position_id, 120);
  return {
    key: positionId ? `pos:${positionId}` : `${exchange || ''}:${symbol}`,
    symbol, exchange, positionId,
    ideaId: clean(input.ideaId ?? input.idea_id, 120),
    label: clean(input.label || input.display_name || input.name, 120) || symbol,
    kind: clean(input.kind, 20),
    underlying: clean(input.underlying, 40),
    strike: num(input.strike), optionType,
    expiry: /^\d{4}-\d{2}-\d{2}/.test(str(input.expiry)) ? str(input.expiry).slice(0, 10) : null,
    note: clean(input.note, 240),   // T-2018: one plain line the opener adds (a paper-only idea's reason)
    facts: {
      ltp: num(facts.ltp), ltpAt: toMs(facts.ltpAt), ltpSource: clean(facts.ltpSource, 80),
      oi: num(facts.oi), iv: num(facts.iv), bid: num(facts.bid), ask: num(facts.ask), spreadPct: num(facts.spreadPct),
      liquidity: clean(facts.liquidity, 40), volume: num(facts.volume),
    },
  };
}
