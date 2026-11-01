'use client';
// T-2512: Trades › History card "Results by idea type" (rows: components/personal/idea-types.js). Your own closed
// trades of the period, net after charges, grouped by the idea each came from; "Own call" = no idea matched.
// T-993 part 5: the "Ideas vs your own calls" pair heads the card: it is the same groups summed by the server
// (by_idea_type.scoreboard), so it stays in this one home instead of a second card with a second grouping.
import {ideaTypeRows} from './idea-types';
import EmptyState from '@/components/ui/EmptyState';
import styles from './PersonalTrades.module.css';

export default function IdeaTypeResults({byIdeaType}) {
  const view = ideaTypeRows(byIdeaType);
  return <section className={styles.performanceCard} aria-labelledby="pt2-idea-types" data-content-card data-testid="idea-type-results">
    <h3 id="pt2-idea-types" className={styles.sub}>Results by idea type</h3>
    {!view ? <EmptyState state="unavailable" reason="the trades service did not send results by idea type. They show again with its next answer." />
      : view.empty ? <EmptyState title="No closed trades in this period" reason="Each trade you close adds to its idea type here. Pick a longer period to see older trades." />
        : <>{view.scoreboard.length ? <table className={styles.table} data-testid="ideas-vs-own">
          <caption className={styles.dim}>Ideas vs your own calls</caption>
          <thead><tr><th scope="col">Came from</th><th scope="col" className={styles.r}>Trades</th>
            <th scope="col" className={styles.r}>Won</th><th scope="col" className={styles.r}>Net</th>
            <th scope="col" className={styles.r}>Per trade</th></tr></thead>
          <tbody>{view.scoreboard.map(s => <tr key={s.key} data-own-call={s.own ? 'true' : undefined}>
            <td>{s.name}</td><td className={styles.r}>{s.trades}</td><td className={styles.r}>{s.winRate}</td>
            <td className={styles.r} data-tone={s.tone}>{s.net}</td><td className={styles.r}>{s.perTrade}</td>
          </tr>)}</tbody>
        </table> : null}
        <table className={styles.table}>
          <thead><tr><th scope="col">Idea type</th><th scope="col" className={styles.r}>Trades</th>
            <th scope="col" className={styles.r}>Won</th><th scope="col" className={styles.r}>Net</th></tr></thead>
          <tbody>{view.rows.map(r => <tr key={r.key} data-own-call={r.own ? 'true' : undefined}>
            <td>{r.name}{r.note ? <small className={styles.dim}> · {r.note}</small> : null}</td>
            <td className={styles.r}>{r.trades}</td><td className={styles.r}>{r.won}</td>
            <td className={styles.r} data-tone={r.tone}>{r.net}{r.unpriced ? <small className={styles.dim}> · {r.unpriced}</small> : null}</td>
          </tr>)}</tbody>
        </table></>}
    {view?.pendingLine ? <p className={styles.dim}>{view.pendingLine}</p> : null}
    <p className={styles.dim}>Net after charges. A trade counts for an idea when it was on the same contract and side, shortly after the idea was shown.</p>
  </section>;
}
