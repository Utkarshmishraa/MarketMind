// WS-F / T-256 (FT-02, A-7): ONE reading of the Trade Tracker's `day` block for every MIA page that shows
// today's P&L, realised / open P&L, trade counts or "N entries today (limit N)". The server computes the block once
// (fills basis, trades = completed legs); the browser only formats it, so every page prints the same figures in the
// same words. Unknown figures stay "—", never 0. Read-only; nothing here talks to Kite or places an order.
import { trackerBaseUrl } from './backend-transport';
import { DASH, dayNetView, entriesLine, fmtInt, isNum, problem, toneOf } from './personal-trades';
import { exactMoney } from './ui-core/money.js';


// GET /api/tracker/personal/day -> { asOf, day } (the same block the positions response carries as `day`).
export async function getPersonalDay(fetcher) {
  let res;
  try { res = await (fetcher || globalThis.fetch)(`${trackerBaseUrl()}/api/tracker/personal/day`, { cache: 'no-store' }); }
  catch { throw new Error('Trade Tracker unreachable'); }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(problem(data, res.status, 'Trade Tracker'));
  const { as_of: asOf = null, source: _source, ...day } = data || {};
  return { asOf, day };
}

// Display model: every page renders from this, so wording and number format cannot drift.
export function dayFigures(day) {
  const d = day && typeof day === 'object' ? day : null;
  const wins = isNum(d?.wins) ? Number(d.wins) : null;
  const losses = isNum(d?.losses) ? Number(d.losses) : null;
  const decided = wins != null && losses != null ? wins + losses : 0;
  // T-2260: the money is the day net's (dayNetView: each leg from its own entry / average price, the figure every screen
  // shows); the day block's own total / realised / unrealised mark a carried lot from the previous close: not shown
  const dn = dayNetView(d);
  return {
    known: Boolean(d),
    total: exactMoney(dn.gross, {sign: true}), totalTone: toneOf(dn.gross),
    realised: exactMoney(dn.closedGross, {sign: true}), realisedTone: toneOf(dn.closedGross),
    unrealised: exactMoney(dn.openGross, {sign: true}), unrealisedTone: toneOf(dn.openGross),
    closed: fmtInt(d?.trades), open: fmtInt(d?.open_legs),
    counts: d ? `${fmtInt(d.trades)} closed · ${fmtInt(d.open_legs)} open` : DASH,
    entries: entriesLine(d),
    winRate: decided ? `${Math.round((wins / decided) * 100)}%` : DASH,
  };
}

// [label, value] pairs for a hover card or a definition list (same labels everywhere).
export function dayRows(day) {
  const f = dayFigures(day);
  return [['Day P&L', f.total], ['Realised', f.realised], ['Open P&L', f.unrealised], ['Trades', f.counts], ['Win rate', f.winRate], ['Entries', f.entries]];
}
