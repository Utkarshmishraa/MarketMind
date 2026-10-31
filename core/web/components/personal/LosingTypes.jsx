'use client';
// T-993 part 3 (owner 17 Oct 2026; finding T-981): Trades › History › Performance, next to "Results by idea type": one
// checklist card of the trade types that have lost you money over the lookback (thin contracts, own calls), each with
// your own record. The trades service computes it (core/trades/analytics.py losing_types); lib/keep-gains.js
// losingTypeLines words it. Facts about your own trades; never advice, nothing is blocked (D-006). The Desk does not
// show this: it has the after-exit card.
import {losingTypeLines} from '@/lib/keep-gains';
import styles from './PersonalTrades.module.css';

export default function LosingTypes({losingTypes}) {
  const v = losingTypeLines(losingTypes);
  return <section className={styles.performanceCard} data-content-card data-testid="losing-types" aria-labelledby="pt2-losing-types">
    <h3 className={styles.sub} id="pt2-losing-types">Trade types that lost you money</h3>
    {v.unavailable ? <p className={styles.empty}>{v.unavailable}</p>
      : v.lines.length ? <ul className={styles.checklist}>{v.lines.map(r => <li key={r.key} data-type={r.key}>
        {r.text}{r.unpriced ? <small className={styles.dim}> · {r.unpriced}</small> : null}</li>)}</ul>
        : <p className={styles.empty}>{v.empty}</p>}
    {v.notes.map(n => <p key={n} className={styles.dim}>{n}</p>)}
    <p className={styles.dim}>Your own closed trades, net after charges. A record of the past, not advice.</p>
  </section>;
}
