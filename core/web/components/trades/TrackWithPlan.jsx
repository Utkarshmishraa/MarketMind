'use client';
// T-2513 / T-1048, restored 9 Nov 2026 (owner: "Track with this plan" is his; restore it as it was): on an open
// position not linked to an idea, when exactly one matching idea exists, "Track with this plan" records that this trade
// follows that idea's plan (POST /api/ideas/links/adopt, after the ideas service checks the exact contract and the risk
// checks; a refusal that asks for your reason opens the reason box, recorded with the link). The offer comes from the
// shell's one alerts feed (its open-position rows carry the idea hint): no read of its own. Bookkeeping only: nothing
// is ordered. Moved back from components/personal/TrackWithPlan.jsx and trade-plan-link.js.
import {useState} from 'react';
import {backendFetch} from '@/lib/api-client';
import {adoptIdeaPlan} from '@/lib/personal-trades';
import {useMonitorFeed} from '@/components/alerts-global/monitor-feed';
import styles from './Trades.module.css';

/** The feed's open-position row of position id `id` (the monitor keys a row by the Tracker's position id), or null. */
export function feedRowOf(feed, id) {
  const rows = Array.isArray(feed?.data?.active) ? feed.data.active : [];
  const key = id != null ? String(id) : '';
  return key ? rows.find(r => r && String(r.position_id ?? r.key ?? '') === key) || null : null;
}

/** {ideaId, positionId} when the open trade is not linked to an idea and exactly one matching idea is hinted. */
export function adoptOffer(row, positionId) {
  if (!row || !positionId || row.link) return null;
  const ids = Array.isArray(row.hint?.idea_ids) ? row.hint.idea_ids : [];
  return ids.length === 1 ? {ideaId: String(ids[0]), positionId: String(positionId)} : null;
}

/** The override reason length the server asked for, or null. */
export function adoptNeed(message) {
  const m = /Adoption needs an override reason \(at least (\d+) characters\)/i.exec(String(message || ''));
  return m ? Number(m[1]) : null;
}

/** One request through `adopt`: {need, msg} for the form. */
export async function runAdopt(offer, reason, adopt) {
  try {
    await adopt({...offer, ...(reason ? {reason} : {})});
    return {need: null, msg: reason ? '✓ Adopted after entry · your reason is recorded · nothing ordered' : '✓ Adopted after entry · bookkeeping only, nothing ordered'};
  } catch (e) {
    const need = adoptNeed(e?.message);
    return need ? {need, msg: `The risk checks ask why: write at least ${need} characters (recorded with the link).`}
      : {need: null, msg: `Track with this plan failed: ${e?.message || 'no answer'}`};
  }
}

export function TrackWithPlanForm({offer, onAdopt}) {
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
  return <div className={styles.noteForm} data-testid="track-with-plan">
    <button type="button" className="ui-btn" disabled={busy} onClick={() => run('')}
      title="Track this open trade against the one matching idea's plan; bookkeeping only, nothing is ordered">Track with this plan</button>
    {need ? <>
      <label>Why track it anyway?<input type="text" maxLength={500} value={reason} onChange={e => setReason(e.target.value)}
        aria-label="Adoption override reason" placeholder={`at least ${need} characters`} /></label>
      <button type="button" className="ui-btn" disabled={busy || reason.trim().length < need} onClick={() => run(reason.trim())}>Confirm (recorded only)</button>
    </> : null}
    <small className={styles.dim} role="status" data-testid="track-with-plan-state">
      {msg || 'One idea matches this trade: follow its plan, stop and targets. Recorded only; no order is placed.'}</small>
  </div>;
}

/** The selected open position's offer, from the shell's alerts feed. */
export default function TrackWithPlan({positionId}) {
  const offer = adoptOffer(feedRowOf(useMonitorFeed(), positionId), positionId);
  return <TrackWithPlanForm offer={offer} onAdopt={o => adoptIdeaPlan(o, backendFetch)} />;
}
