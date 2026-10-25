'use client';

import { useState } from 'react';
import { isNum } from '@/lib/personal-trades';
import styles from './TradeParts.module.css';

// 6 Oct: "no stop set" must be fixable. Records YOUR stop for this open position with the Trade Tracker; it is used
// for the trade's R-multiple and outcome only. It is not the MIA rule stop, raises no alert and places no order.
// T-1909: the write is the page hook's action (usePersonalActions.setPlan, passed in as onSave); the form fetches nothing.
export default function SetStopForm({ position: p, onSave }) {
  const plan = p?.user_plan || {};
  const [stop, setStop] = useState(plan.stop == null ? '' : String(plan.stop));
  const [targets, setTargets] = useState(Array.isArray(plan.targets) ? plan.targets.join(', ') : '');
  const [exitAt, setExitAt] = useState(typeof plan.exit_at === 'string' ? plan.exit_at.slice(0, 5) : '');
  const [source, setSource] = useState(String(plan.source || plan.idea_source || ''));
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState('');
  const hasRule = isNum(p?.levels?.stop);
  async function save(e) {
    e.preventDefault();
    setBusy(true); setMsg('');
    const targetValues = targets.split(',').map(v => v.trim()).filter(Boolean).map(Number);
    if (targetValues.some(v => !Number.isFinite(v) || v <= 0)) { setMsg('Enter target prices as positive numbers, separated by commas.'); setBusy(false); return; }
    try {
      if (!onSave) throw new Error('Not saved');
      await onSave(p.id, {stop: Number(stop), targets: targetValues, exit_at: exitAt, source: source.trim()});
      setMsg('Plan saved.');
    } catch (err) { setMsg(err instanceof Error ? err.message : 'Plan not saved.'); }
    finally { setBusy(false); }
  }
  return <form className={styles.stopForm} onSubmit={save} data-testid="set-stop">
    {plan.idea_source ? <small className={styles.source} data-testid="plan-source">from {plan.idea_source}</small> : null}
    {!isNum(plan.stop) ? <span className={styles.noStop}>{hasRule ? 'No stop of your own set' : 'No stop set'}</span> : null}
    <label>My stop ₹<input type="number" step="0.05" min="0.05" inputMode="decimal" required value={stop}
      onChange={e => setStop(e.target.value)} aria-describedby={`stop-help-${p?.id}`} /></label>
    <label>Targets ₹ (comma separated)<input type="text" inputMode="decimal" value={targets}
      onChange={e => setTargets(e.target.value)} aria-label="Target prices, comma separated" /></label>
    <label>Exit time (HH:MM IST)<input type="time" value={exitAt} onChange={e => setExitAt(e.target.value)} /></label>
    <label>Source<input type="text" maxLength={120} value={source} onChange={e => setSource(e.target.value)} /></label>
    <button type="submit" className={styles.button} disabled={busy || !stop}>{busy ? 'Saving…' : 'Save plan'}</button>
    <small id={`stop-help-${p?.id}`} className={styles.source} role="status">Saved for R and the outcome only; no order is placed.{msg ? ` ${msg}` : ''}</small>
  </form>;
}
