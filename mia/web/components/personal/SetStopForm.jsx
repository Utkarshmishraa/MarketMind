'use client';

import { useState } from 'react';
import { fmtPrice, fmtTime, isNum } from '@/lib/personal-trades';
import styles from './TradeParts.module.css';

// 6 Oct: "no stop set" must be fixable. Records YOUR stop for this open position with the Trade Tracker; it is used
// for the trade's R-multiple and outcome only. It is not the MIA rule stop, raises no alert and places no order.
// T-1227: the write is the page hook's action (usePersonalActions.setStop, passed in as onSave); the form fetches nothing.
export default function SetStopForm({ position: p, onSave }) {
  const [value, setValue] = useState('');
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState('');
  const plan = p?.user_plan;
  const hasRule = isNum(p?.levels?.stop);
  if (plan && isNum(plan.stop)) {
    return <p className={styles.source} data-testid="user-stop">Your stop {fmtPrice(plan.stop)} (set {fmtTime(plan.set_at)} IST) · used for R and the outcome only.</p>;
  }
  async function save(e) {
    e.preventDefault();
    setBusy(true); setMsg('');
    try { if (!onSave) throw new Error('Not saved'); await onSave(p.id, value); setMsg('Saved'); }
    catch (err) { setMsg(err instanceof Error ? err.message : 'Not saved'); }
    finally { setBusy(false); }
  }
  return <form className={styles.stopForm} onSubmit={save} data-testid="set-stop">
    <span className={styles.noStop}>{hasRule ? 'No stop of your own set' : 'No stop set'}</span>
    <label>Set my stop ₹<input type="number" step="0.05" min="0.05" inputMode="decimal" required value={value}
      onChange={e => setValue(e.target.value)} aria-describedby={`stop-help-${p?.id}`} /></label>
    <button type="submit" className={styles.button} disabled={busy || !value}>{busy ? 'Saving…' : 'Save'}</button>
    <small id={`stop-help-${p?.id}`} className={styles.source}>Recorded for R and the outcome only; no order is placed.{msg ? ` ${msg}` : ''}</small>
  </form>;
}
