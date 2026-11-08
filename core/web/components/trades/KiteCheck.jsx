'use client';
// Owner 8 Nov 2026 (Trades rebuild): "Check against Kite": Kite's own positions beside your trade record, by contract,
// at the same live prices, before charges (worked out by the trades service: core/trades/kite_check.py). Match or
// differences, and each contract's figures; "not compared" or "could not be read" says why. Presentation only.
import Help, {Word} from './Help';
import {DASH, amount, price, wordTone} from './trades-words';
import styles from './Trades.module.css';

export default function KiteCheck({part}) {
  if (!part) return <p className="ui-state" aria-busy="true">Reading the check against Kite…</p>;
  const rows = Array.isArray(part.rows) ? part.rows : [];
  return <div data-testid="kite-check" data-state={part.state}>
    <p className={styles.fileHead}><span>Kite</span> <b className={styles.num}>{amount(part.kite_total)}</b>
      <span>· Your record</span> <b className={styles.num}>{amount(part.mm_total)}</b>
      <Word word={part.word} tone={wordTone(part.word)} /><Help text={part.reason} /></p>
    {rows.length ? <div className={styles.scroll}><table className={styles.table} aria-label="Kite and your record by contract">
      <thead><tr><th>Contract</th><th>Kite</th><th>Your record</th><th>Difference</th><th /></tr></thead>
      <tbody>{rows.map(r => <tr key={r.symbol || r.name} data-testid="kite-row" data-word={r.word}>
        <th scope="row">{r.name}{r.kite_qty != null ? <small> {r.kite_qty} qty · avg {price(r.kite_avg)}</small> : null}</th>
        <td className={styles.num}>{r.kite_pnl == null ? DASH : amount(r.kite_pnl)}</td>
        <td className={styles.num}>{amount(r.mm_pnl)}</td>
        <td className={styles.num}>{amount(r.difference)}</td>
        <td><Word word={r.word} tone={wordTone(r.word)} /></td>
      </tr>)}</tbody>
    </table></div> : null}
  </div>;
}
