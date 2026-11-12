// Owner 12 Nov 2026: one pick wherever the Dashboard lists picks (Ideas on the Desk, the watchlist, the provisional
// list, how the last list did). Second pass the same day ("one long column, too much text"): every list is a grid of
// compact tiles (as many columns as fit, one on a phone): the name (a link to the heatmap focused on it and its sector)
// and its CE / PE chip on top, the key numbers as small chips (price, change %, distance to the level, or the result's
// verdict), then one short line at most. The full sentences sit in the card's detail popup. Words from
// lib/tomorrow-watchlist.js (pickRow / resultsView); nothing is decided here. RESEARCH only.
import styles from './TomorrowWatchlist.module.css';

/** The grid every Dashboard pick list draws in. */
export function PickGrid({children, testId = 'pick-grid'}) {
  return <ul className={styles.pickGrid} data-testid={testId}>{children}</ul>;
}

/** `onOpen(symbol)`: on the Dashboard itself the link focuses the heatmap in place (no page load); elsewhere it is a link. */
export default function PickRow({row, extra = '', testId = 'pick-row', onOpen = null}) {
  return <li className={styles.pick} data-testid={testId}>
    <div className={styles.pickHead}>
      <a href={row.href} data-testid="pick-name" title={`Open ${row.symbol} on the heatmap`}
        onClick={onOpen ? event => { event.preventDefault(); onOpen(row.symbol); } : undefined}><b>{row.symbol}</b></a>
      {row.side ? <span className="ui-chip" data-testid="pick-levels" title={row.levels || undefined}>{row.side}</span> : null}
    </div>
    <div className={styles.pickFacts}>
      <span className="ui-chip" data-testid="pick-price" title={row.at || undefined}>{row.price}{row.at ? <span className={styles.wlMuted}> · {row.at}</span> : null}</span>
      {row.changePct ? <span className="ui-chip" data-testid="pick-change" data-move={row.tone} title={row.change}>{row.changePct}</span> : null}
      {row.near ? <span className="ui-chip" data-testid="pick-distance" title={row.distance}>{row.near}</span> : null}
    </div>
    <div className={styles.pickLine} data-testid={extra ? 'pick-extra' : 'pick-sector'} title={extra ? row.sector : undefined}>{extra || row.sector}</div>
  </li>;
}

/** A tile's reserved box while its list is read: the same three rows as PickRow (head, chips, one line), so the grid
 *  keeps its final height when the picks land (CLS, perf probe 12 Nov 2026). */
export function PickTilePlaceholder() {
  return <li className={styles.pick} aria-hidden="true" data-testid="pick-placeholder">
    <div className={styles.pickHead}><b>&nbsp;</b></div>
    <div className={styles.pickFacts}><span className="ui-chip">&nbsp;</span></div>
    <div className={styles.pickLine}>&nbsp;</div>
  </li>;
}

const VERDICT_TONE ={WORKED: 'ok', FADED: 'crit', NOT_REACHED: 'crit'};

/** One share of the last list's result: name and its call's side, the verdict chip (worked / did not), the move in %,
 *  and the verdict's first sentence. */
export function ResultTile({r, onOpen = null}) {
  const first = String(r.text || '').split(/(?<=\.)\s/)[0];
  return <li className={styles.pick} data-testid="watchlist-result" data-verdict={r.verdict}>
    <div className={styles.pickHead}>
      <a href={r.href} data-testid="pick-name" title={`Open ${r.symbol} on the heatmap`}
        onClick={onOpen ? event => { event.preventDefault(); onOpen(r.symbol); } : undefined}><b>{r.symbol}</b></a>
      {r.side ? <span className="ui-chip" data-testid="pick-levels">{r.side}</span> : null}
      {r.word ? <span className="ui-chip" data-testid="result-verdict" data-tone={VERDICT_TONE[r.verdict] || undefined}>{r.word}</span> : null}
    </div>
    {r.movePct ? <div className={styles.pickFacts}>
      <span className="ui-chip" data-testid="result-move" data-move={r.moveTone} title={r.move || undefined}>{r.movePct}</span>
      {r.moveWord ? <span className="ui-chip" data-testid="result-with">{r.moveWord}</span> : null}
    </div> : null}
    {first ? <div className={styles.pickLine} title={r.text}>{first}</div> : null}
  </li>;
}
