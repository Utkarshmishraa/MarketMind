'use client';
// 6 Oct: "no stop set" must be fixable. Records YOUR plan for this open position with the trades service (stop, targets,
// exit time): it drives the stop / target / exit alerts of your own trade (T-1906) and the trade's R. It places no
// order. Owner 8 Nov 2026 (Trades rebuild): moved with the page; the write is `onSave` (the page's one write hook).
import {useState} from 'react';
import styles from './Trades.module.css';

export default function SetStopForm({row, onSave}) {
  const plan = row?.plan || {};
  const [stop, setStop] = useState(plan.stop == null ? '' : String(plan.stop));
  const [targets, setTargets] = useState(Array.isArray(plan.targets) ? plan.targets.join(', ') : '');
  const [exitAt, setExitAt] = useState(typeof plan.exit_at === 'string' ? plan.exit_at.slice(0, 5) : '');
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState('');
  async function save(e) {
    e.preventDefault();
    setBusy(true); setMsg('');
    const values = targets.split(',').map(v => v.trim()).filter(Boolean).map(Number);
    if (values.some(v => !Number.isFinite(v) || v <= 0)) { setMsg('Targets: positive prices, separated by commas.'); setBusy(false); return; }
    try {
      await onSave(row.id, {stop: Number(stop), targets: values, exit_at: exitAt, source: plan.source || ''});
      setMsg('Plan saved.');
    } catch (err) { setMsg(err instanceof Error ? err.message : 'Plan not saved.'); }
    finally { setBusy(false); }
  }
  return <form className={styles.noteForm} onSubmit={save} data-testid="set-stop">
    <label>My stop <input type="number" step="0.05" min="0.05" inputMode="decimal" required value={stop} onChange={e => setStop(e.target.value)} /></label>
    <label>Targets <input type="text" inputMode="decimal" value={targets} onChange={e => setTargets(e.target.value)} aria-label="Target prices, comma separated" /></label>
    <label>Exit at <input type="time" value={exitAt} onChange={e => setExitAt(e.target.value)} /></label>
    <button type="submit" className={styles.pill} disabled={busy || !stop}>{busy ? 'Saving…' : 'Save plan'}</button>
    {msg ? <span role="status" className={styles.dim}>{msg}</span> : null}
  </form>;
}
