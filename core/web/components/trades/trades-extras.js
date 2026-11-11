// Owner 11 Nov 2026 ("Trades used to show more information"): the old Trades page's list tools and figures, over the
// trades service's one view (core/trades/view_parts.py, view_file.py, view_lines.py serve every figure): the two red
// chips Rule broken / No stop with their counts, ?sort=risk (open positions by the money at their stop), the KPI tiles
// Won / lost, Given back and Rules broken, Room today (the header's shared risk-day read, lib/room-today.js) and the
// after-exit card's words. Pure: no DOM, fetch or clock of its own. Advisory only: nothing here blocks or orders.
import {kpiMoney, sentenceMoney} from '@/lib/ui-core/money.js';
import {roomToday} from '@/lib/room-today';

const isNum = v => typeof v === 'number' && Number.isFinite(v);

/** The two red chips of the list: closed trades with a broken rule, positions and trades with no stop. */
export const RED_CHIPS = Object.freeze([['broken', 'Rule broken'], ['nostop', 'No stop']]);

export const isBroken = (kind, row) => (kind === 'closed' ? (row.broken || []).length > 0 : (row.broken_count || 0) > 0);
export const isNoStop = (kind, row) => (kind === 'closed' ? Boolean(row.no_stop) : row.stop == null);

/** {broken, nostop}: how many rows each chip would keep. */
export function chipCounts(open, closed) {
  const n = test => open.filter(r => test('open', r)).length + closed.filter(r => test('closed', r)).length;
  return {broken: n(isBroken), nostop: n(isNoStop)};
}

/** The rows a pressed chip keeps ('all': every row). */
export function filterRows(kind, rows, filter) {
  if (filter === 'broken') return rows.filter(r => isBroken(kind, r));
  if (filter === 'nostop') return rows.filter(r => isNoStop(kind, r));
  return rows;
}

const RISK_RANK = {no_stop: 0, unknown: 1, at_risk: 2, keeps: 3};
/** ?sort=risk (the header's open-risk link): no stop first, then not known, then the most money at the stop. */
export function byRisk(rows) {
  return [...rows].sort((a, b) => ((RISK_RANK[a.risk?.state] ?? 1) - (RISK_RANK[b.risk?.state] ?? 1))
    || ((b.risk?.value ?? 0) - (a.risk?.value ?? 0)));
}

/** "Stop 92.00 · ₹4,200 to stop" / "No stop" with the tone of the money at the stop. */
export function riskLine(row) {
  const r = row.risk;
  if (!r) return null;
  return {text: r.text, tone: r.state === 'at_risk' ? 'crit' : r.state === 'keeps' ? 'up' : 'act', help: r.help || null};
}

/** The KPI tiles the old Today strip had beside the totals: Won / lost, Given back, Rules broken, Room today. */
export function extraKpis({totals = null, notes = null, open = [], closed = [], riskDay = null} = {}) {
  const today = totals?.today || {};
  const session = totals?.week?.to || null;   // the session of the figures (the service's calendar)
  const tiles = [];
  if (isNum(today.won) || isNum(today.lost)) {
    tiles.push({id: 'wonlost', label: 'Won / lost', value: `${today.won ?? 0} / ${today.lost ?? 0}`,
      help: 'Trades closed today that made money and that lost money, after charges, from your Kite fills.'});
  }
  if (notes && notes.state === 'ok') {
    tiles.push({id: 'givenback', label: 'Given back', value: isNum(notes.given_back) ? kpiMoney(notes.given_back) : null,
      change: isNum(notes.best) ? `of today's best ${sentenceMoney(notes.best)}` : '',
      reason: isNum(notes.given_back) ? undefined : 'No best point recorded today yet.',
      help: 'How much of today\'s best P&L (realised plus open) is gone now. Advisory: it never blocks a trade.'});
  }
  const broken = open.filter(r => isBroken('open', r)).length + closed.filter(r => isBroken('closed', r) && r.day === session).length;
  tiles.push({id: 'broken', label: 'Rules broken', value: String(broken),
    help: 'Open positions and trades closed today with one of your own rules broken (entry window, chase, size, stop). Advisory only.'});
  const room = roomToday(riskDay);
  tiles.push({id: 'room', label: 'Room today', value: room.value, change: room.change, reason: room.reason || undefined,
    state: room.tone, help: 'Today\'s loss against your own daily loss limit (System › Every setting). Amber near the limit, red past it; it only warns and never blocks a trade.'});
  return tiles;
}

/** The after-exit card's words while it shows (your re-entry record on the same underlying), else null. */
export function afterExitWords(a, now) {
  if (!a || !a.show_until || !(Date.parse(a.show_until) > now)) return null;
  const title = `After your exit${a.underlying ? ` on ${a.underlying}` : ''}`;
  if (!isNum(a.reentries) || !a.reentries) return {title, record: 'No re-entry within the window in your record.', note: 'Advisory only: nothing is blocked.'};
  const net = isNum(a.net) ? `, net ${sentenceMoney(a.net, {sign: true})}` : '';
  const span = [a.window_minutes ? `within ${a.window_minutes} min` : '', a.lookback_days ? `last ${a.lookback_days} days` : ''].filter(Boolean).join(', ');
  return {title, record: `Re-entries${span ? ` (${span})` : ''}: ${a.won ?? 0} of ${a.reentries} won${net}`,
    note: 'Your own record, not advice. Advisory only: nothing is blocked.'};
}
