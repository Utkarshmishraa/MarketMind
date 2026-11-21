'use client';
// T-977 (restored 11 Nov 2026 from the old Trades page): a closed trade's execution facts: the exit and entry lessons,
// then, folded, each order with when it was placed and filled, its limit against the book at placement, its changes and
// the contract's volume. Every fact is the trades service's (components/trades/execution.js words them). Read-only.
import {executionOf} from './execution';
import {plainBasis} from '@/lib/plain-basis';
import styles from './Trades.module.css';

export default function ExecutionBlock({item}) {
  const ex = executionOf(item);
  if (!ex.available) return <p className="ui-state" data-testid="execution-unavailable">Execution facts: not available ({ex.reason}).</p>;
  return <div data-testid="execution-facts">
    {ex.volume ? <p className="ui-state" data-testid="execution-volume">{ex.volume}</p> : null}
    {ex.lesson ? <p className="ui-state" data-testid="execution-lesson"><b>Exit:</b> {ex.lesson}</p> : null}
    {ex.entryLesson ? <p className="ui-state" data-testid="execution-entry-lesson"><b>Entry:</b> {ex.entryLesson}</p> : null}
    <details><summary>Orders and the book at placement</summary>
      <div className={styles.scroll}><table className={styles.table} data-testid="execution-table" aria-label="Orders of this trade">
        <thead><tr><th>Order</th><th>Placed → filled</th><th>Limit and the book</th><th>Changes</th><th>Contract volume</th></tr></thead>
        <tbody>{ex.rows.map(r => <tr key={r.key}><td>{r.role} · {r.order}</td>
          <td><span className={styles.num}>{r.placed} → {r.filled}</span> · waited {r.wait}</td>
          <td>limit {r.limit} · {r.book} · {r.touch}</td>
          <td>price changes {r.changes} · {r.cancelled === 'none' ? 'no cancelled attempt' : r.cancelled}</td><td>{r.liquidity}</td></tr>)}</tbody>
      </table></div>
      {ex.basis ? <p className="ui-state" title={plainBasis(ex.basis).title}>{plainBasis(ex.basis).text}</p> : null}
    </details>
  </div>;
}
