// T-3660 (owner 16 Nov 2026: "FINNIFTY, MIDCPNIFTY, SENSEX and the other recorded indices are nowhere visible"): the
// ONE web reader of the index list. Every page that lists indices (the header strip, Home, the Charts rail, News, the
// Ideas index filter, System data collection) reads it here, never its own NIFTY / BANKNIFTY pair. The list is
// core/shared/contracts/kite_names.py (the one home of index names) through the generated ./index-list.js
// (scripts/ui_tokens.py), with kite_names' own alias map (no alias rule re-implemented in the web).
// An index with no data yet says NOT_RECORDED in plain words, never a 0. Pure, no DOM, no network; tiny (the shell
// reads it on every page through components/chart/quick-contract.js).
import {INDEX_DATA as LIST} from './index-list.js';
import {LAYOUT} from './ui-layout.js';

/** Every recorded index, in kite_names order: {symbol (F&O root), spot (Kite spot name), exchange, label, chain}. */
export const INDEX_LIST = Object.freeze(LIST.indices.map(i => Object.freeze({...i})));
export const INDEX_ROOTS = Object.freeze(INDEX_LIST.map(i => i.symbol));
/** The indices whose option chain market-data serves (instruments.yaml rows naming an F&O root, T-3662): the pickers. */
export const CHAIN_INDEX_LIST = Object.freeze(INDEX_LIST.filter(i => i.chain));
export const NOT_RECORDED = 'not recorded';

/** The F&O root of an index in any alias form ('NIFTY 50', 'NSE:NIFTY BANK', 'SNSX50', 'sensex'); null otherwise. */
export const indexRoot = name => (name == null ? null : LIST.aliases[String(name).trim().toUpperCase()] || null);
export const isIndex = name => indexRoot(name) !== null;
/** The list entry of an index in any alias form; null for a stock. */
export const indexEntry = name => {
  const root = indexRoot(name);
  return root ? INDEX_LIST.find(i => i.symbol === root) || null : null;
};
/**
 * T-3813 (owner 17 Nov 2026: "BANK NIFTY", "Bank NIFTY", "Bank Nifty", "MIDCAP", "BSE SENSEX", raw "NIFTYNXT50" on one
 * screen): ONE display name per index, its list label (kite_names, the one home: "Bank NIFTY", "SENSEX 50"), for any alias
 * form; a name that is not an index keeps `fallback` (else itself).
 */
export const indexName = (name, fallback) => indexEntry(name)?.label || (fallback ?? String(name ?? ''));
/**
 * T-3915 (live 19 Nov 2026: 'Buy MIDCPNIFTY NOV 14375 CE', 'NIFTYNXT50 ...' beside 'Midcap NIFTY'): the root Kite files an
 * index's options under is an exchange code, not a name a trader says. A contract's display name with that root said as
 * the index's plain name ('MIDCPNIFTY NOV 14375 CE' -> 'Midcap NIFTY NOV 14375 CE'); NIFTY, SENSEX and BANKEX already are
 * the names, and anything that is not an index root is returned as it is. Mirrors shared.contracts.kite_names.trader_name.
 * Display only: never for a name pasted into Kite's own search (lib/kite-find).
 */
export function traderName(name) {
  const text = String(name ?? '');
  const [root, ...rest] = text.split(' ');
  const entry = INDEX_LIST.find(i => i.symbol === root.toUpperCase());
  if (!entry || ['NIFTY', 'SENSEX', 'BANKEX'].includes(entry.symbol)) return name;
  return [entry.label, ...rest].join(' ').trim();
}

/**
 * ONE short name per index, where room is tight (the header strip): layout.json ticker.shortNames ("Bank Nifty"), each
 * word written as the display name writes it ("Bank NIFTY", "SENSEX 50", "Midcap"), so the strip and the pages spell
 * an index the same way; an index without one keeps its display name. A name that is not an index keeps `fallback`.
 */
export function indexShortName(name, fallback) {
  const e = indexEntry(name);
  if (!e) return fallback ?? String(name ?? '');
  const short = LAYOUT.ticker?.shortNames?.[e.symbol];
  if (typeof short !== 'string' || !short) return e.label;
  const words = new Map(e.label.split(/\s+/).map(w => [w.toUpperCase(), w]));
  return short.split(/\s+/).map(w => words.get(w.toUpperCase()) || w).join(' ');
}

/** The derivative exchange of an index's options and futures: BFO for a BSE index (SENSEX, BANKEX), NFO otherwise. */
export const optionExchange = i => (i?.exchange === 'BSE' ? 'BFO' : 'NFO');
/** Kite's quote name of an index ('NSE:NIFTY 50', 'BSE:SENSEX'). */
export const kiteQuoteName = i => `${i.exchange}:${i.spot}`;

/**
 * Every index once, in list order, with its served row (matched by symbol or name in any alias form) or null when the
 * feed has none: {index, row}. `rows` may come from several lists (market-data's `indices` and `other_indices`).
 */
export function everyIndex(...lists) {
  const byRoot = new Map();
  for (const row of lists.flat()) {
    const root = row && (indexRoot(row.symbol) || indexRoot(row.name));
    if (root && !byRoot.has(root)) byRoot.set(root, row);
  }
  return INDEX_LIST.map(index => ({index, row: byRoot.get(index.symbol) || null}));
}

/** Whether a served index row holds a price (a row with no last price is not recorded, never a 0). */
export const hasPrice = row => row != null && row.last !== null && row.last !== undefined && row.last !== ''
  && Number.isFinite(Number(row.last)) && Number(row.last) > 0;
