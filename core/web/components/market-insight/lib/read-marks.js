// T-3980 / T-3981 (live 17-19 Nov 2026, BANKEX and NIFTY FPI 150: 'Live' beside 'Not live', STRONG BULLISH per strike on
// strikes that did not trade, walls, puts vs calls, straddle and volatility stated as facts on old quotes): market-data
// now says, on every read built from a chain, whether the chain may be read for a direction: `no_direction`
// {word: NOT_LIVE | NO_TRADES, reason}, with the chain's own `freshness` block and `near_price` {state, reason,
// idle_strikes}. This is the ONE place the page turns those fields into words, so every card marks the same way.
// Pure: no fetch, no React.

export const NOT_LIVE = 'NOT_LIVE';
export const NO_TRADES = 'NO_TRADES';
const LABEL = Object.freeze({[NOT_LIVE]: 'Not live', [NO_TRADES]: 'No trades near the price'});
/** One short line per mark, for a lead or a tile (the service's longer reason is the tooltip and the drawer). */
export const MARK_SHORT = Object.freeze({
  [NOT_LIVE]: 'Not live: these quotes are old.',
  [NO_TRADES]: 'No trades near the price: far strikes or old quotes only.',
});

const plainReason = text => String(text || '').replace(/^(Not live|No trades near the price):\s*/i, '').trim();

/**
 * The mark of the first read that carries one: {word, label, reason, short} or null. A read marks itself with the
 * service's `no_direction`; an older answer without it is marked from its own `near_price` (untraded) or its source
 * (KITE_STALE). Reads that are null / unread are skipped, so `readMark(oi, chain, atmEntry)` is safe while loading.
 */
export function readMark(...reads) {
  for (const read of reads) {
    if (!read || typeof read !== 'object') continue;
    const served = read.no_direction;
    const word = served?.word === NOT_LIVE || served?.word === NO_TRADES ? served.word
      : read.near_price?.state === NO_TRADES ? NO_TRADES
        : read.source === 'KITE_STALE' ? NOT_LIVE : null;
    if (!word) continue;
    const reason = plainReason(served?.reason || (word === NO_TRADES ? read.near_price?.reason : read.freshness?.reason));
    return {word, label: LABEL[word], reason, short: MARK_SHORT[word]};
  }
  return null;
}

/** True for the words a read says in place of a direction (a strike row's or the lean's `final_bias`). */
export const isMarkWord = value => value === NOT_LIVE || value === NO_TRADES;
export const markLabel = word => LABEL[word] || null;
