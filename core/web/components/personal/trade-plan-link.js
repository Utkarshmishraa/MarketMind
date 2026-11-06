// T-2513 (T-2507 B2 follow-up): two facts of an open trade that lived only in the Desk's deleted My trades lane, now on
// Trades > Selected trade. Both come from the shell's one alerts feed (GET /monitor?view=alerts, alerts-global/
// monitor-feed.js), whose open-position rows carry them (ideas read_views._alerts_active_row): no request of its own.
//   tradeEvidence  the trade-evidence chip (T-1186 state, T-1896 words): how the trade lines up with its linked alert.
//   adoptOffer     "Track with this plan" (T-1048): an unlinked open trade with exactly ONE matching idea may adopt that
//                  idea's plan (POST /api/ideas/links/adopt). Bookkeeping only: nothing is ordered.
//   adoptNeed      the risk gate's refusal asks for an override reason of at least N characters.
// Pure: no DOM, fetch or clock.

export const TRADE_EVIDENCE_WORD = Object.freeze({SUPPORTED: 'Supported', CONTRADICTED: 'Does not line up', NO_ALERT: 'No matching alert',
  INSUFFICIENT: 'Not enough evidence', STALE: 'Old evidence', INVALIDATED: 'Stop broke after entry'});

/** The feed's open-position row of Tracker position `p` (the monitor keys a row by the Tracker's position id), or null. */
export function feedRowOf(feed, p) {
  const rows = Array.isArray(feed?.data?.active) ? feed.data.active : [];
  const id = p && p.id != null ? String(p.id) : '';
  return id ? rows.find(r => r && String(r.position_id ?? r.key ?? '') === id) || null : null;
}

/** {word, reason, title} of the trade evidence, or null (no evidence on the row, or a state with no words). */
export function tradeEvidence(row) {
  const evidence = row && row.evidence;
  if (!evidence || typeof evidence !== 'object') return null;
  const word = TRADE_EVIDENCE_WORD[String(evidence.state || evidence.status || '').toUpperCase()];
  if (!word) return null;
  const reason = typeof evidence.reason === 'string' && evidence.reason.trim() ? evidence.reason.trim() : 'Reason not provided';
  return {word, reason, title: `${word}: ${reason}`};
}

/** {ideaId, positionId} when the open trade `p` is not linked to an idea and exactly one matching idea is hinted. */
export function adoptOffer(row, p) {
  if (!row || !p || p.status !== 'OPEN' || row.link) return null;
  const ids = Array.isArray(row.hint?.idea_ids) ? row.hint.idea_ids : [];
  return ids.length === 1 ? {ideaId: String(ids[0]), positionId: String(p.id)} : null;
}

/** The override reason length the server asked for ("Adoption needs an override reason (at least N characters)"), or null. */
export function adoptNeed(message) {
  const m = /Adoption needs an override reason \(at least (\d+) characters\)/i.exec(String(message || ''));
  return m ? Number(m[1]) : null;
}

/** One "Track with this plan" request through `adopt` (the page hook's action): {need, msg} for the form. A risk-gate
 *  refusal asking for a reason opens the reason box (`need` = its minimum length); any other refusal is said in its words. */
export async function runAdopt(offer, reason, adopt) {
  try {
    if (typeof adopt !== 'function') throw new Error('not available on this screen');
    await adopt({...offer, ...(reason ? {reason} : {})});
    return {need: null, msg: reason ? '✓ Adopted after entry · your reason is recorded · nothing ordered' : '✓ Adopted after entry · bookkeeping only, nothing ordered'};
  } catch (e) {
    const need = adoptNeed(e?.message);
    return need ? {need, msg: `The risk checks ask why: write at least ${need} characters (recorded with the link).`}
      : {need: null, msg: `Track with this plan failed: ${e?.message || 'no answer'}`};
  }
}
