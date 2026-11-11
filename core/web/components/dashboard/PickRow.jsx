// Owner 12 Nov 2026: one pick's row wherever the Dashboard lists picks (Ideas on the Desk, the watchlist card, the
// provisional list): the name (a link to the heatmap focused on it and its sector), the sector, CE / PE above or below
// the level, the price now (off-market the last close and its time), the change against the previous close and how far
// the price is from each level. Words from lib/tomorrow-watchlist.js pickRow; nothing is decided here.
import styles from './TomorrowWatchlist.module.css';

/** `onOpen(symbol)`: on the Dashboard itself the link focuses the heatmap in place (no page load); elsewhere it is a link. */
export default function PickRow({row, extra = '', testId = 'pick-row', onOpen = null}) {
  return <div className={styles.pick} data-testid={testId}>
    <div className={styles.pickHead}>
      <a href={row.href} data-testid="pick-name" title={`Open ${row.symbol} on the heatmap`}
        onClick={onOpen ? event => { event.preventDefault(); onOpen(row.symbol); } : undefined}><b>{row.symbol}</b></a>
      <span className={styles.wlMuted} data-testid="pick-sector">{row.sector}</span>
      <b data-testid="pick-levels">{row.levels}</b>
    </div>
    <div className={styles.pickFacts}>
      <span data-testid="pick-price">{row.price}{row.at ? <span className={styles.wlMuted}> · {row.at}</span> : null}</span>
      {row.change ? <span data-testid="pick-change" data-tone={row.tone}>{row.change}</span> : null}
      {row.distance ? <span className={styles.wlMuted} data-testid="pick-distance">{row.distance}</span> : null}
    </div>
    {extra ? <div className={styles.wlMuted} data-testid="pick-extra">{extra}</div> : null}
  </div>;
}
