'use client';
// Owner 9 Nov 2026 (restored): the manual trade journal's list of hand-recorded trades, with Add exit / Fix exit, as the
// old ManualTradeJournal drew it (deleted in the 9 Nov Trades rebuild). Records only; nothing is ordered.
import {Fragment} from 'react';
import {istClock} from '@/lib/ist-format';
import {exactMoney} from '@/lib/ui-core/money.js';
import {tradingWindow} from '@/lib/trading-window';
import styles from './Journal.module.css';

const price = v => (v == null ? '–' : Number(v).toLocaleString('en-IN', {minimumFractionDigits: 2, maximumFractionDigits: 2}));
const tone = v => (v > 0 ? 'up' : v < 0 ? 'down' : undefined);

/** list: the trades; exit: {forId, form, setForm, open(t), close(), save(e, t)}; schedule: the served schedule. */
export default function ManualTable({list, exit, schedule}) {
  return <div className={styles.tableWrap}><table className={styles.table}>
    <thead><tr><th scope="col">In → out</th><th scope="col">Contract</th><th scope="col" className={styles.num}>Qty</th>
      <th scope="col" className={styles.num}>Entry</th><th scope="col" className={styles.num}>Exit</th><th scope="col" className={styles.num}>P&amp;L</th>
      <th scope="col"><span className="ui-sr">Actions</span></th></tr></thead>
    <tbody>{list.map(t => <Fragment key={t.id}>
      <tr data-testid="manual-trade">
        <td>{istClock(t.entry_at)} → {t.exit_at ? istClock(t.exit_at) : <span className={styles.open}>open</span>}</td>
        <td title={[t.reason, t.note, t.idea_id ? 'from an idea' : ''].filter(Boolean).join(' · ')}>{t.contract}{t.idea_id ? <span className={styles.link}>idea</span> : null}<small>{t.reason}</small></td>
        <td className={styles.num}>{t.lots}×{t.lot_size}</td>
        <td className={styles.num}>{price(t.entry_price)}</td>
        <td className={styles.num}>{price(t.exit_price)}</td>
        <td className={styles.num} data-tone={tone(t.pnl_rupees)}>{exactMoney(t.pnl_rupees, {sign: true})}</td>
        <td><button type="button" className="ui-btn" aria-expanded={exit.forId === t.id} aria-controls={`exit-${t.id}`}
          onClick={() => (exit.forId === t.id ? exit.close() : exit.open(t))}>{t.exit_price != null ? 'Fix exit' : 'Add exit'}</button></td>
      </tr>
      {exit.forId === t.id ? <tr id={`exit-${t.id}`}><td colSpan={7}>
        <form className={styles.exitForm} onSubmit={e => exit.save(e, t)} aria-label={`Exit for ${t.contract}`}>
          <span>{t.exit_price != null ? 'Correct exit (the earlier value is kept)' : `Exit for ${t.contract}`}</span>
          <input type="time" min={tradingWindow(schedule, t.session)?.openText} max={tradingWindow(schedule, t.session)?.closeText} required
            value={exit.form.time} aria-label="Exit time IST" onChange={e => exit.setForm(v => ({...v, time: e.target.value}))} />
          <input type="number" min={0.05} step={0.05} required value={exit.form.price} aria-label="Exit price in rupees" placeholder="₹ price"
            onChange={e => exit.setForm(v => ({...v, price: e.target.value}))} />
          <button type="submit" className="ui-btn">Save exit</button>
          <button type="button" className="ui-btn" onClick={exit.close}>Cancel</button>
        </form>
      </td></tr> : null}
    </Fragment>)}</tbody>
  </table></div>;
}
