'use client';

import { useState } from 'react';
import { runAdopt } from './trade-plan-link';
import styles from './TradeParts.module.css';

// T-2513 (T-1048; was the Desk's My trades lane): "Track with this plan" on Trades > Selected trade. Shown for an open
// trade not linked to an idea when exactly one matching idea exists (trade-plan-link.js adoptOffer). The Orchestrator
// records the link (POST /links/adopt) after checking the exact contract and the risk gate; a gate refusal asks for your
// reason, which is recorded with the link. Bookkeeping only: nothing is ordered. The write is the page hook's action
// (usePersonalActions.adoptPlan, passed in as onAdopt); the form fetches nothing.
export default function TrackWithPlan({ offer, onAdopt }) {
  const [need, setNeed] = useState(null);
  const [reason, setReason] = useState('');
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState('');
  if (!offer) return null;
  async function run(withReason) {
    setBusy(true); setMsg('Checking the match…');
    const out = await runAdopt(offer, withReason, onAdopt);
    setNeed(out.need); setMsg(out.msg); setBusy(false);
  }
  return <div className={styles.stopForm} data-testid="track-with-plan" data-idea={offer.ideaId}>
    <button type="button" className={styles.button} disabled={busy} onClick={() => run('')}
      title="Track this open trade against the one matching idea's plan; bookkeeping only, nothing is ordered">Track with this plan</button>
    {need ? <>
      <label>Why track it anyway?<input type="text" maxLength={500} value={reason} onChange={e => setReason(e.target.value)}
        aria-label="Adoption override reason" placeholder={`at least ${need} characters`} /></label>
      <button type="button" className={styles.button} disabled={busy || reason.trim().length < need}
        onClick={() => run(reason.trim())}>Confirm (recorded only)</button>
    </> : null}
    <small className={styles.source} role="status" data-testid="track-with-plan-state">
      {msg || `Matches idea ${offer.ideaId}: follow its plan, stop and targets. Recorded only; no order is placed.`}</small>
  </div>;
}
