// T-1402 (T-1394 spec 6.3, Trades › Holdings; was /trades?tab=holdings): the KPIs and cards of the Holdings tab on the one-layout
// template. Pure: Kite's read-only holdings snapshot in; the layout component specs out. The sums are of the rows Kite sent (quantity x last price, the `pnl` Kite reports); no
// figure is invented: a missing value says why. D-31: on a LAN host the rupee figures stay hidden (showRupees false).
import {kpiMoney, signedNumber} from '@/lib/ui-core/money.js';
import {NEEDS_A_LOOK_RULE} from './holdings-view';
import {mapKiteHoldings} from './model';
import {beforeOpenLine} from '@/lib/ui-core/empty-words';
import {dayLabel as isoDayLabel} from '@/lib/market-calendar.js';

const isNum = v => typeof v === 'number' && Number.isFinite(v);
const HIDDEN = 'Rupee figures are hidden on this host (shown on the trusted PC only)';

/** The figures of the Kite snapshot (sums of what Kite sent; a holding without a value is left out and counted). */
export function kiteFigures(rows = []) {
  const {valued, allocation, total} = mapKiteHoldings(rows);
  const pnlKnown = valued.filter(r => isNum(r.pnl));
  const pnl = pnlKnown.length ? pnlKnown.reduce((s, r) => s + r.pnl, 0) : null;
  const invested = pnl !== null && total > 0 ? total - pnl : null;
  const dayKnown = allocation.filter(r => isNum(r.dayChange));
  const dayPct = dayKnown.length && total > 0 ? dayKnown.reduce((s, r) => s + r.marketValue * r.dayChange, 0) / dayKnown.reduce((s, r) => s + r.marketValue, 0) : null;
  const dayRs = dayKnown.length ? dayKnown.reduce((s, r) => s + (r.marketValue * r.dayChange) / (100 + r.dayChange), 0) : null;
  return {valued, allocation, total: allocation.length ? total : null, pnl, pnlPct: invested ? (100 * pnl) / invested : null, dayPct, dayRs,
    excluded: valued.length - allocation.length};
}

const percentWords = v => (isNum(v) ? signedNumber(v, 2, ' %') : '');

/** T-2507 C (design 8.2 Trades › Holdings): Holdings value, Today, Total P&L, Needs a look (n). Cash is the Desk's Size
 *  card, so it is not a tile. `needsLook` = the holdings down today and below your
 *  buy price (holdings-view buildHoldingsView actNow). */
/** T-2569: each Holdings KPI tile's (?) text, the one place: what the number is and where it comes from, then what to do
 *  when it is amber or red. Plain words only (tests/t2567-kpi-help.test.js). */
export const HOLDINGS_KPI_HELP = Object.freeze({
  value: 'Quantity × last price, from Kite. Never red; one with no price is named in the drawer.',
  today: 'Value-weighted move today, from Kite’s prices. Never red; orange: down today.',
  pnl: 'Profit or loss since you bought, as Kite reports it. Red: worth less than you paid.',
  needs: `Holdings ${NEEDS_A_LOOK_RULE.toLowerCase()}, from Kite’s prices. Amber: at least one (a fact, not advice).`,
});

/** T-1811 (live check Sun 1 Nov 2026: tiles "Closed · 11:43" but the cards "STALE · 1 h"): the ONE age of everything
 *  drawn from the Kite holdings snapshot, for the KPI tiles and every card (holdings-cards.jsx, the Kite holdings card).
 *  `closed` is the page's one session answer (PortfolioPage isIndiaMarketOpen over the served schedule): off-market the
 *  snapshot is the last session's settled prices, labelled closed with its read time; in session the 5-minute rule. */
export function holdingsAge(kiteAt, closed) {
  return {asOf: kiteAt || undefined, staleAfterS: 300, closed: closed === true};
}

export function holdingsKpis({kite, kiteAt, kiteReason, broker, needsLook = null, showRupees, closed, session = null, scope = null, lastSession = null, parts = null}) {
  // T-3396: two Kite accounts: the tiles are ONE account's (the book's when read), named; one account: no name, as before
  const tiles = holdingsKpiList({kite, kiteAt, kiteReason, broker, needsLook, showRupees, closed, session, lastSession});
  const named = scope ? tiles.map(t => ({...t, label: `${t.label} · ${scope}`})) : tiles;
  return Array.isArray(parts) && parts.length > 1 && kite ? named.map(t => addedUp(t, parts, showRupees)) : named;
}

const stockCount = n => `${n} ${n === 1 ? 'stock' : 'stocks'}`;
const PART_FIGURE = {value: f => f.total, today: f => f.dayRs, pnl: f => f.pnl};

/** T-3911: a Both tile says what it adds up: each account's own figure (and stock count) in its drawer and its source
 *  line; the value tile's line counts the accounts. */
function addedUp(tile, parts, showRupees) {
  const pick = PART_FIGURE[tile.id];
  if (!pick) return tile;
  const each = parts.map(p => {
    const v = pick(p.figures);
    const money = showRupees === false ? 'hidden' : isNum(v) ? kpiMoney(v, tile.id === 'value' ? undefined : {sign: true}) : 'not known';
    return {account: p.account, text: `${p.name}: ${money} · ${stockCount(p.figures.valued.length)}`};
  });
  return {...tile,
    ...(tile.id === 'value' ? {change: `${tile.change} in ${parts.length} accounts`} : {}),
    source: `${tile.source}; both accounts added`,
    detail: <>{tile.detail}<ul data-testid="kpi-parts">{each.map(e => <li key={e.account} data-account={e.account}>{e.text}</li>)}</ul></>};
}

/** The day-change tile's name: 'Today' in session; off-market the move is the last session's, so it is named with its day
 *  ("Last session · Fri 13 Nov", the served schedule's day: lib/trading-window marketSession lastSession). */
export function dayMoveLabel(closed, lastSession) {
  if (!closed) return 'Today';
  const day = isoDayLabel(lastSession);
  return day ? `Last session · ${day}` : 'Last session';
}

function holdingsKpiList({kite, kiteAt, kiteReason, broker, needsLook, showRupees, closed, session, lastSession}) {
  const base = holdingsAge(kiteAt, closed);
  // T-2856: before today's open Kite's day change is no move of today (a bare ₹0): the shared before-the-open words instead
  // (live 12 Nov 09:08: with no Kite holdings read yet the tile said only 'Not available': the words no longer wait for it)
  const preOpen = beforeOpenLine(session, 'today’s price moves');
  const shown = (v, opts) => (showRupees === false ? null : isNum(v) ? kpiMoney(v, opts) : null);
  const why = showRupees === false ? HIDDEN : kiteReason || null;
  const loading = showRupees === null || (!kite && !kiteReason);
  const k = kite || {valued: [], allocation: []};
  const count = kite ? `${k.valued.length} ${k.valued.length === 1 ? 'stock' : 'stocks'}` : '';
  return [
    {id: 'value', label: 'Holdings value', ...base, loading, value: shown(k.total), reason: why || (k.total === null && kite ? 'Kite sent no last price for any holding' : undefined),
      change: count, help: HOLDINGS_KPI_HELP.value, source: 'Your Kite holdings: quantity times last price, added up',
      detail: <>{broker ? <p>{broker.title}: {broker.detail}</p> : null}{k.excluded ? <p>{k.excluded} {k.excluded === 1 ? 'holding' : 'holdings'} left out: Kite sent no value for {k.excluded === 1 ? 'it' : 'them'}.</p> : null}</>},
    // T-3811 (live 17 Nov 08:25: "Today: Not available", "Needs a look: Not available"): before the open the tiles say so
    {id: 'today', label: preOpen ? 'Today' : dayMoveLabel(closed, lastSession), ...base, loading: loading && !preOpen, value: preOpen ? 'Not open' : shown(k.dayRs, {sign: true}) ?? (showRupees === false && isNum(k.dayPct) ? percentWords(k.dayPct) : null),
      reason: preOpen ? undefined : (kite && k.dayPct === null ? 'Kite sent no day change for these holdings' : why || undefined),
      change: preOpen || percentWords(k.dayPct), changeValue: preOpen ? undefined : k.dayPct ?? undefined, changeKind: 'price',
      help: HOLDINGS_KPI_HELP.today, source: 'Your Kite holdings: each one’s change today, weighted by what it is worth'},
    {id: 'pnl', label: 'Total P&L', ...base, loading, value: shown(k.pnl, {sign: true}), reason: why || (k.pnl === null && kite ? 'Kite sent no P&L for these holdings' : undefined),
      change: percentWords(k.pnlPct), changeValue: closed && k.pnl < 0 ? undefined : k.pnl ?? undefined, changeKind: 'money', numeric: k.pnl,
      state: closed && k.pnl < 0 ? 'info' : undefined,
      rules: closed && k.pnl < 0 ? [] : [{op: '<', value: 0, state: 'crit'}, {op: '>', value: 0, state: 'ok'}],
      help: HOLDINGS_KPI_HELP.pnl, source: 'Your Kite holdings: profit or loss since you bought them, added up'},
    {id: 'needs', label: 'Needs a look', ...base, loading: !kite && !kiteReason && !preOpen, value: preOpen && !kiteReason ? 'Not open' : kite && isNum(needsLook) ? String(needsLook) : null, unit: preOpen ? undefined : needsLook === 1 ? 'stock' : 'stocks',
      reason: kiteReason || undefined, change: preOpen || (kite ? NEEDS_A_LOOK_RULE : ''), numeric: preOpen ? null : needsLook,
      rules: [{op: '>', value: 0, state: 'act'}, {op: '==', value: 0, state: 'ok'}],
      help: HOLDINGS_KPI_HELP.needs, source: 'Your Kite holdings: change today and profit or loss since you bought them'},
  ];
}
