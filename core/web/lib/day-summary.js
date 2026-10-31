// WS-F / T-256 (FT-02, A-7): ONE reading of the Trade Tracker's `day` block for every MIA page that shows
// today's P&L, realised / open P&L, trade counts or "N entries today (limit N)". The server computes the block once
// (fills basis, trades = completed legs); the browser only formats it, so every page prints the same figures in the
// same words. Unknown figures stay "—", never 0. Read-only; nothing here talks to Kite or places an order.
import { DASH, dayNetView, entriesLine, fmtInt, isNum, toneOf } from './personal-trades';
import { exactMoney } from './ui-core/money.js';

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
