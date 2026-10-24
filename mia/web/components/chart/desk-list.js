// T-1510 (owner 23 Oct 22:30: "make sure the list of Desk is available in the charts, same; both should get the same
// data"): the Charts symbol list IS the Desk's list. It runs the Desk's own row model (orchestrator/dashboard/desk-rows.js
// buildDesk, imported, never copied; T-1655: the list's part of desk-model.js, so Charts does not load the case file code) on the Desk's own reads (GET /monitor?view=desk, /ideas?mode=live&notified_only,
// /inbox history, the shell's /session/mode answer), so the lanes (My trades, Ready to take, Take with care, Waiting for entry price,
// Watch only, Finished), their rows and their order are the Desk's. Only the row -> rail item mapping lives here. Pure.
import deskRows from '../../../orchestrator/dashboard/desk-rows.js';

// the reads themselves are the query-core datasets monitorDesk, deskIdeas and deskInbox (the Desk's own URLs)

/** One Desk row -> one rail item: an open position opens its Tracker leg; any other row its contract or stock. */
export function railItem(row) {
  const label = row.name || row.title || row.symbol || '—';
  const sub = row.line2 || row.sub || '';
  if (row.kind === 'position') return {key: `trade:${row.positionId}`, deskKey: row.key, kind: 'trade', id: row.positionId, label, sub, symbol: row.symbol};
  return {key: `desk:${row.key}`, deskKey: row.key, kind: 'desk', symbol: row.symbol || null, exchange: row.exchange || null, ideaId: row.ideaId || null, label, sub};
}

/**
 * The Desk's lanes as rail sections, in the Desk's order. `reads`: {monitor, ideas, history (the /inbox answer or its
 * items), session}; `now`: epoch ms. The footer lane (Finished) starts folded, as on the Desk.
 */
export function deskSections(reads, {now} = {}) {
  const r = reads || {};
  const at = Number.isFinite(now) ? now : Date.now();
  const history = deskRows.decidedEntriesToday(Array.isArray(r.history) ? r.history : r.history?.items, at);
  const ideas = Array.isArray(r.ideas) ? r.ideas : (r.ideas?.ideas || r.ideas?.items || []);
  const desk = deskRows.buildDesk({monitor: r.monitor || null, ideas, history, session: r.session || null, limits: {}}, {now: at});
  return desk.lanes.map(lane => ({id: `desk-${lane.id}`, lane: lane.id, title: lane.title, empty: lane.empty,
    open: !deskRows.FOLDED_BY_DEFAULT.includes(lane.id), items: (lane.rows || []).map(railItem)}));
}
