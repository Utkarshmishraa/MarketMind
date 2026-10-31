'use client';
// T-2512: Trades › History card "Results by idea type" (rows: components/personal/idea-types.js). Your own closed
// trades of the period, net after charges, grouped by the idea each came from; "Own call" = no idea matched.
import {ideaTypeRows} from './idea-types';
import styles from './PersonalTrades.module.css';

export default function IdeaTypeResults({byIdeaType}) {
  const view = ideaTypeRows(byIdeaType);
  return <section className={styles.performanceCard} aria-labelledby="pt2-idea-types" data-content-card data-testid="idea-type-results">
    <h3 id="pt2-idea-types" className={styles.sub}>Results by idea type</h3>
    {!view ? <p className={styles.empty}>Not available: the trades service did not send results by idea type.</p>
      : view.empty ? <p className={styles.empty}>No closed trades in this period.</p>
        : <table className={styles.table}>
          <thead><tr><th scope="col">Idea type</th><th scope="col" className={styles.r}>Trades</th>
            <th scope="col" className={styles.r}>Won</th><th scope="col" className={styles.r}>Net</th></tr></thead>
          <tbody>{view.rows.map(r => <tr key={r.key} data-own-call={r.own ? 'true' : undefined}>
            <td>{r.name}{r.note ? <small className={styles.dim}> · {r.note}</small> : null}</td>
            <td className={styles.r}>{r.trades}</td><td className={styles.r}>{r.won}</td>
            <td className={styles.r} data-tone={r.tone}>{r.net}{r.unpriced ? <small className={styles.dim}> · {r.unpriced}</small> : null}</td>
          </tr>)}</tbody>
        </table>}
    {view?.pendingLine ? <p className={styles.dim}>{view.pendingLine}</p> : null}
    <p className={styles.dim}>Net after charges. A trade counts for an idea when it was on the same contract and side, shortly after the idea was shown.</p>
  </section>;
}
