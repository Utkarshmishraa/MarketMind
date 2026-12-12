// Owner 12 Nov 2026: one pick wherever the Dashboard lists picks (Trade ideas, the watchlist, the provisional
// list, how the last list did). Second pass the same day ("one long column, too much text"): every list is a grid of
// compact tiles (as many columns as fit, one on a phone): the name (a link to the heatmap focused on it and its sector)
// and its CE / PE chip on top, the key numbers as small chips (price, change %, distance to the level, or the result's
// verdict), then one short line at most. The full sentences sit in the card's detail popup. Words from
// lib/tomorrow-watchlist.ts (pickRow / resultsView); nothing is decided here. RESEARCH only.
import styles from './TomorrowWatchlist.module.css';

/** UI WP-2 (spec H4, owner review 16 Nov: a "PE" badge on every stock row, "0.5 % to PE", "PE passed"): a pick's side is
 *  "Up pick" / "Down pick" (CE / PE in the tooltip). T-3799: the distance chip says where the price is against its
 *  trigger ("0.5% below its trigger 608.55", lib/tomorrow-watchlist.ts pickRow). Words only. */
export function pickSideWord(side) {
  const parts = String(side || '').split('·').map(s => s.trim().toUpperCase()).filter(Boolean);
  if (parts.includes('CE') && parts.includes('PE')) return 'Up or down pick';
  return parts[0] === 'CE' ? 'Up pick' : parts[0] === 'PE' ? 'Down pick' : side;
}

/** The grid every Dashboard pick list draws in. */
export function PickGrid({children, testId = 'pick-grid'}) {
  return <ul className={styles.pickGrid} data-testid={testId}>{children}</ul>;
}

/** `onOpen(symbol)`: on Home itself the link focuses the heatmap in place (no page load); elsewhere it is a link. */
export default function PickRow({row = null, result = null, extra = '', testId = 'pick-row', onOpen = null}) {
  // UI WP-2 (one design): ONE pick piece for every list; `result` = a share of the last list's result (its verdict)
  if (result) return <PickResult r={result} onOpen={onOpen} />;
  return <li className={styles.pick} data-testid={testId}>
    <div className={styles.pickHead}>
      <a href={row.href} data-testid="pick-name" title={`Open ${row.symbol} on the heatmap${row.sector ? ` · ${row.sector}` : ''}`}
        onClick={onOpen ? event => { event.preventDefault(); onOpen(row.symbol); } : undefined}><b>{row.symbol}</b></a>
      {row.side ? <span className="ui-chip" data-testid="pick-levels" title={[row.side, row.levels].filter(Boolean).join(' · ')}>{pickSideWord(row.side)}</span> : null}
    </div>
    <div className={styles.pickFacts}>
      <span className="ui-chip" data-testid="pick-price" title={row.at || undefined}>{row.price}{row.at ? <span className={styles.wlMuted}> · {row.at}</span> : null}</span>
      {row.changePct ? <span className="ui-chip" data-testid="pick-change" data-move={row.tone} title={row.change}>{row.changePct}</span> : null}
      {row.near ? <span className="ui-chip" data-testid="pick-distance" title={row.distance}>{row.near}</span> : null}
      {row.runner ? <span className="ui-chip" data-testid="pick-runner" data-tone="ok" title={row.runner}>Strong runner</span> : null}
    </div>
    {row.status ? <div className={styles.pickFacts} data-testid="pick-live-status">
      <span className="ui-chip" data-testid="pick-status-word"
        data-tone={row.status.word === 'Triggered' ? 'ok' : row.status.word === 'Refused' ? 'crit' : row.status.word === 'On paper' ? 'info' : undefined}>
        {row.status.word}
      </span>
      {row.status.reason ? <span className={styles.wlMuted} data-testid="pick-status-reason">{row.status.reason}</span> : null}
    </div> : null}
    {row.news?.length ? <div className={styles.pickNews} data-testid="pick-news">
      {row.news.map((story, i) => <span className="ui-chip" key={i} data-testid="pick-news-chip"
        data-tone={story.sentiment === 'positive' ? 'ok' : story.sentiment === 'negative' ? 'crit' : undefined}>
        {story.title} · {story.sentiment || 'Sentiment not recorded'} · {story.age || 'Age not known'}
      </span>)}
    </div> : null}
    {/* UI WP-2 (spec H6): one short tile; the sector is the name's tooltip, only the provisional list's line stays */}
    {extra ? <div className={styles.pickLine} data-testid="pick-extra" title={row.sector || undefined}>{extra}</div> : null}
  </li>;
}

const VERDICT_TONE ={WORKED: 'ok', FADED: 'crit', NOT_REACHED: 'crit'};

/** One share of the last list's result: name and its call's side, the verdict chip (worked / did not), the move in %,
 *  and the verdict's first sentence. */
function PickResult({r, onOpen = null}) {
  const first = String(r.text || '').split(/(?<=\.)\s/)[0];
  return <li className={styles.pick} data-testid="watchlist-result" data-verdict={r.verdict}>
    <div className={styles.pickHead}>
      <a href={r.href} data-testid="pick-name" title={`Open ${r.symbol} on the heatmap`}
        onClick={onOpen ? event => { event.preventDefault(); onOpen(r.symbol); } : undefined}><b>{r.symbol}</b></a>
      {r.side ? <span className="ui-chip" data-testid="pick-levels" title={r.side}>{pickSideWord(r.side)}</span> : null}
      {r.word ? <span className="ui-chip" data-testid="result-verdict" data-tone={VERDICT_TONE[r.verdict] || undefined}>{r.word}</span> : null}
    </div>
    {r.movePct ? <div className={styles.pickFacts}>
      <span className="ui-chip" data-testid="result-move" data-move={r.moveTone} title={r.move || undefined}>{r.movePct}</span>
      {r.moveWord ? <span className="ui-chip" data-testid="result-with">{r.moveWord}</span> : null}
    </div> : null}
    {first ? <div className={styles.pickLine} title={r.text}>{first}</div> : null}
  </li>;
}
