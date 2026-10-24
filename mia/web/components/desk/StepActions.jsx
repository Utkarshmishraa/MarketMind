'use client';
// T-1574: one case step's buttons (desk-model.js caseSteps `actions`), wired to the old Desk's endpoints through
// useDeskActions: Monitor this idea / Reject (recorded only, T-1184), Monitor anyway with a written reason (the server checks it),
// Acknowledge / Snooze, I took this (link the position you bought in Kite) / Skip, Track with this plan, Open the idea.
// Nothing here places, modifies or cancels an order.
import {useState} from 'react';
import {F} from './desk-core';
import {feedbackKey} from './useDeskActions';
import styles from './Desk.module.css';

export default function StepActions({step, row, actions, monitor, onOpenIdea}) {
  const [reason, setReason] = useState(null);     // the override reason box (null = closed)
  const [chooser, setChooser] = useState(null);   // "I took this": the open position picked
  const [adoptReason, setAdoptReason] = useState('');
  const acts = step.actions || [];
  if (!acts.length) return null;
  const fb = [...acts].reverse().map(a => actions.feedback.get(feedbackKey(a, row))).find(Boolean) || '';
  const adoptNeed = /^override:(\d+)$/.exec(fb);
  const open = (monitor?.active || []).filter(a => !a.closing && !a.link);
  const group = id => (row.alerts || []).find(g => g.id === id);
  const button = act => {
    switch (act.id) {
      case 'approve': return <button type="button" className={`ui-btn ${styles.pri}`} title={act.title} onClick={() => actions.decide(act.item, 'approve', '')}>{act.label || 'Monitor this idea'}</button>;
      case 'reject': return <button type="button" className={`ui-btn ${styles.neg}`} onClick={() => actions.decide(act.item, 'reject', '')}>Reject</button>;
      case 'override': return <button type="button" className={`ui-btn ${styles.pri}`} title={act.title} onClick={() => setReason(r => (r === null ? '' : r))}>{act.label}</button>;
      case 'ack': return <button type="button" className="ui-btn" onClick={() => actions.ack(group(act.group), row)}>{act.label}</button>;
      case 'snooze': return <button type="button" className="ui-btn" onClick={() => actions.snooze(group(act.group), act.minutes, row)}>{act.label}</button>;
      case 'open-idea': return <button type="button" className="ui-btn" title="Select the original idea" onClick={() => onOpenIdea?.(act.ideaId)}>{act.label}</button>;
      case 'adopt': return <button type="button" className={`ui-btn ${styles.pri}`} title="Track this exact matching idea against your open position; bookkeeping only, nothing is ordered" onClick={() => actions.adopt(act)}>{act.label}</button>;
      case 'took': return <button type="button" className={`ui-btn ${styles.pri}`} title="Link this approved idea to the position you bought in Kite (bookkeeping; nothing is ordered)" onClick={() => setChooser(open[0]?.position_id ?? '')}>{act.label}</button>;
      case 'skip': return <button type="button" className="ui-btn" onClick={() => { if (window.confirm(`Skip ${row.name}? It leaves the waiting list (kept in history).`)) actions.link(act.link, 'skip', {note: ''}); }}>{act.label}</button>;
      default: return null;
    }
  };
  const override = acts.find(a => a.id === 'override');
  const took = acts.find(a => a.id === 'took');
  const adopt = acts.find(a => a.id === 'adopt');
  return (
    <span className={styles.acts} data-step-actions={step.id}>
      {acts.map((a, i) => <span key={`${a.id}-${i}`}>{button(a)}</span>)}
      {override && reason !== null ? <span className={styles.reason}>
        <input type="text" maxLength={500} autoFocus value={reason} onChange={e => setReason(e.target.value)}
          placeholder={`Why approve despite the risk gate? (at least ${override.minChars} characters)`} aria-label="Override reason" />
        <button type="button" className={`ui-btn ${styles.pri}`} disabled={reason.trim().length < override.minChars}
          onClick={() => actions.decide(override.item, 'approve', reason.trim())}>Confirm (recorded only)</button>
      </span> : null}
      {took && chooser !== null ? (open.length ? <span className={styles.reason}>
        <select value={chooser} onChange={e => setChooser(e.target.value)} aria-label="Your open position">
          {open.map(a => <option key={a.position_id} value={a.position_id}>{`${a.name} · ${a.side} ${a.quantity ?? ''} @ ${F.price(a.avg_price)}`}</option>)}
        </select>
        <button type="button" className={`ui-btn ${styles.pri}`} onClick={() => actions.link(took.link, 'enter', {position_id: chooser, note: ''})}>Link position</button>
      </span> : <span className={styles.state}>No unlinked open position. Buy in Kite first; an exact-symbol buy links automatically.</span>) : null}
      {adopt && adoptNeed ? <span className={styles.reason}>
        <input type="text" maxLength={500} value={adoptReason} onChange={e => setAdoptReason(e.target.value)} aria-label="Adoption override reason"
          placeholder={`Why adopt despite the risk gate? (at least ${adoptNeed[1]} characters)`} />
        <button type="button" className={`ui-btn ${styles.pri}`} disabled={adoptReason.trim().length < Number(adoptNeed[1])}
          onClick={() => actions.adopt(adopt, adoptReason.trim())}>Confirm (recorded only)</button>
      </span> : null}
      <span className={styles.state} data-testid="action-state" role="status">{adoptNeed ? '' : fb}</span>
    </span>
  );
}
