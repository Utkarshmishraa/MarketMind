// Owner 16 Nov 2026: the Option chain page offers EVERY index the app follows (the index picker, the Direction by index
// rows and Find a contract), not only the ones with a recorded option chain. The list is the ideas service's
// config/context `indices` (core/config/instruments.yaml segment INDEX rows, in file order; `recorded` = the row names an
// F&O root, kite_names.chain_root: the chain builder's own rule, T-3662): this file names no index. An index without a recorded chain says
// "not recorded" in plain words and is never asked for option reads (the chain service answers it "Unknown symbol").
// Pure: no fetch, no React.

import {indexName} from '@/lib/indices';

export const NOT_RECORDED = 'Not recorded';

/** The index list of a config/context answer: [{symbol, label, exchange, recorded}], or null while it is unread. */
export function indexList(context) {
  const rows = context?.indices;
  if (!Array.isArray(rows)) return null;
  return rows.filter(r => r && typeof r.symbol === 'string' && r.symbol.trim())
    .map(r => {
      const symbol = r.symbol.trim().toUpperCase();
      return {symbol, label: typeof r.label === 'string' && r.label.trim() ? r.label.trim() : symbol,
        exchange: typeof r.exchange === 'string' ? r.exchange : null, recorded: r.recorded === true};
    });
}

/** One index's entry (null when the list is unread or does not name it). */
export const indexEntry = (list, symbol) => (list || []).find(i => i.symbol === String(symbol || '').toUpperCase()) || null;

/** The symbols whose option chain is recorded (the ones the page may read option data for). */
export const recordedSymbols = list => (list || []).filter(i => i.recorded).map(i => i.symbol);

/** The plain line for an index without a recorded chain. */
export const notRecordedLine = entry => `${entry.label}: option chain not recorded yet, so there are no option positions, quotes or contracts to show.`;

/** Find a contract's coverage line: which indices have a recorded chain and which are not recorded. */
export function coverageLine(list) {
  if (!list) return 'Option positions: indices only, no stocks.';
  const names = rows => rows.map(i => indexName(i.symbol, i.label)).join(', ');   // T-3813: the one display name
  const recorded = list.filter(i => i.recorded), other = list.filter(i => !i.recorded);
  return `Option positions: indices only, no stocks. Recorded: ${recorded.length ? names(recorded) : 'none'}.`
    + (other.length ? ` Not recorded: ${names(other)}.` : '');
}

/** T-3813 (owner 17 Nov 2026: "NIFTY NEXT 50: No reading · not read: Not tracked for this index" while the footer said it
 *  is recorded): the config list says an index has an F&O root, but market-data answers its reads 404 "Not tracked for
 *  this index" (NIFTYNXT50, SENSEX50 on 17 Nov). The page says what the service does: an index whose read answers
 *  "not tracked" is shown as not recorded everywhere on the page (the meters, the coverage line, the table picker).
 *  `reads`: {symbol: {error}} (the Direction by index reads). The list is unchanged while no read says so. */
export const NOT_TRACKED = /\bnot tracked\b/i;
export function withServiceCoverage(list, reads = {}) {
  if (!list) return list;
  const untracked = s => NOT_TRACKED.test(String(reads?.[s]?.error?.message || reads?.[s]?.error || ''));
  return list.some(i => i.recorded && untracked(i.symbol)) ? list.map(i => (i.recorded && untracked(i.symbol) ? {...i, recorded: false} : i)) : list;
}
