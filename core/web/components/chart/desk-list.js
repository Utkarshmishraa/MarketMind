// T-1510 (owner 23 Oct 22:30: "make sure the list of Desk is available in the charts, same; both should get the same
// data"): the Charts symbol list IS the Desk's list. It runs the Desk's own row model (web/lib/desk-logic/desk-rows.js
// buildDesk, imported, never copied; T-1655: the list's part of desk-model.js, so Charts does not load the case file code) on the Desk's own reads (GET /monitor?view=desk, /ideas?mode=live&notified_only,
// /inbox history, the shell's /session/mode answer), so the lanes (My trades, Ready to take,
// Watch only, Finished), their rows and their order are the Desk's. Only the row -> rail item mapping lives here. Pure.
import deskRows from '../../lib/desk-logic/desk-rows.js';

// the reads themselves are the query-core datasets monitor (T-2592: its Desk view), deskIdeas and deskInbox (the Desk's own URLs)

// T-1698 (live 24 Oct: Charts moved 651 KB in its first 10 s, 112 KB of it GET /inbox?limit=200): the /inbox history
// (today's decided entries) makes only the rows of the Finished lane (desk-rows.js endedRows -> lane 'ended' -> section
// SECTION_OF.ended), and that lane starts folded. So Charts reads it when the trader opens the lane (LiveChart). Until
// then (`history` undefined) the lane is `pending`: it lists the ended ideas the ideas read already gives and its count
// is not final.
export const HISTORY_LANE = deskRows.SECTION_OF.ended;

// T-2152: the lanes of the server's take-or-watch verdict (T-2111); their rows carry the Desk's own verdict line
const VERDICT_LANES = new Set(['decide', 'watch']);

/**
 * One Desk row -> one rail item: an open position opens its Tracker leg; any other row its contract or stock. In Ready
 * to take and Watch only (`lane`) the item also carries the Desk's verdict line (desk-rows.js verdictText): "Why take: ..."
 * or "Watch only — do not trade · <its one reason>".
 */
export function railItem(row, lane = null) {
  const label = row.name || row.title || row.symbol || '—';
  const sub = row.line2 || row.sub || '';
  if (row.kind === 'position') return {key: `trade:${row.positionId}`, deskKey: row.key, kind: 'trade', id: row.positionId, label, sub, symbol: row.symbol};
  const v = VERDICT_LANES.has(lane) ? deskRows.verdictText(row) : null;
  return {key: `desk:${row.key}`, deskKey: row.key, kind: 'desk', symbol: row.symbol || null, exchange: row.exchange || null, ideaId: row.ideaId || null, label, sub,
    verdict: v ? v.why || v.watch : ''};
}

/**
 * The Desk's lanes as rail sections, in the Desk's order. `reads`: {monitor, ideas, history (the /inbox answer or its
 * items; undefined = not read yet), session}; `now`: epoch ms. The footer lane (Finished) starts folded, as on the Desk.
 */
export function deskSections(reads, {now} = {}) {
  const r = reads || {};
  const historyPending = r.history === undefined;
  const at = Number.isFinite(now) ? now : Date.now();
  const history = deskRows.decidedEntriesToday(Array.isArray(r.history) ? r.history : r.history?.items, at);
  const ideas = Array.isArray(r.ideas) ? r.ideas : (r.ideas?.ideas || r.ideas?.items || []);
  const desk = deskRows.buildDesk({monitor: r.monitor || null, ideas, history, session: r.session || null, limits: {}}, {now: at});
  return desk.lanes.map(lane => ({id: `desk-${lane.id}`, lane: lane.id, title: lane.title, empty: lane.empty,
    open: !deskRows.FOLDED_BY_DEFAULT.includes(lane.id), pending: historyPending && lane.id === HISTORY_LANE,
    items: (lane.rows || []).map(row => railItem(row, lane.id))}));
}
