// T-993 (owner 17 Oct 2026; finding T-981): Trades › History › Performance, one compact card: the last sessions' best
// point, close and amount given back (date, best, close, gave back), from the trades service's per-session record
// (day.gave_back_sessions; core/trades/keep_gains.py gave_back_sessions). Facts about your own trades, the data any
// future threshold must come from; never advice and nothing is blocked (D-006). Words: lib/keep-gains.js gaveBackRows.
import {gaveBackRows} from '@/lib/keep-gains';
import EmptyState from '@/components/ui/EmptyState';
import styles from './PersonalTrades.module.css';

export default function GaveBackRecord({record}) {
  const g = gaveBackRows(record);
  return <section className={styles.performanceCard} data-content-card data-testid="gave-back-record" aria-labelledby="pt2-gave-back">
    <h3 className={styles.sub} id="pt2-gave-back">Gave back by session</h3>
    <p className={styles.dim}>Each session&apos;s best day net, where it closed, and how much of the best was given back.</p>
    {g.rows.length ? <table className={styles.table}>
      <thead><tr><th scope="col">Date</th><th scope="col" className={styles.r}>Best</th><th scope="col" className={styles.r}>Close</th><th scope="col" className={styles.r}>Gave back</th></tr></thead>
      <tbody>{g.rows.map(r => <tr key={r.key}><td>{r.date}</td><td className={styles.r}>{r.best}</td><td className={styles.r}>{r.close}</td><td className={styles.r}>{r.gaveBack}</td></tr>)}</tbody>
    </table> : <EmptyState title={g.empty} reason="Each finished session adds one row after the close." />}
    {g.basis ? <p className={styles.dim}>{g.basis}</p> : null}
  </section>;
}
