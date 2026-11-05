// T-1402 (T-1394 spec 6.3, Trades › Holdings; was /portfolio): the KPIs and cards of the Holdings tab on the one-layout
// template. Pure: Kite's read-only holdings snapshot in; the layout component specs out. The sums are of the rows Kite sent (quantity x last price, the `pnl` Kite reports); no
// figure is invented: a missing value says why. D-31: on a LAN host the rupee figures stay hidden (showRupees false).
import {kpiMoney, signedNumber} from '@/lib/ui-core/money.js';
import {NEEDS_A_LOOK_RULE} from './holdings-view';
import {mapKiteHoldings} from './model';
import {beforeOpenLine} from '@/lib/ui-core/empty-words.js';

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
  value: 'What your Kite holdings are worth at the last price (quantity times last price), from Kite. It is never red; a holding Kite sends no price for is left out and named in the drawer.',
  today: 'Today’s move of your holdings, each weighted by what it is worth, from Kite’s prices. It is never red; orange means down today, a price move and not a signal.',
  pnl: 'Your profit or loss on your Kite holdings since you bought them, as Kite reports it. Red means they are worth less than you paid: Needs a look lists the ones also down today.',
  needs: `Holdings that are ${NEEDS_A_LOOK_RULE.toLowerCase()}, from Kite’s prices in session. Amber means at least one: the Needs a look card lists them; it is a fact, never advice.`,
});

/** T-1811 (live check Sun 1 Nov 2026: tiles "Closed · 11:43" but the cards "STALE · 1 h"): the ONE age of everything
 *  drawn from the Kite holdings snapshot, for the KPI tiles and every card (holdings-cards.jsx, the Kite holdings card).
 *  `closed` is the page's one session answer (PortfolioPage isIndiaMarketOpen over the served schedule): off-market the
 *  snapshot is the last session's settled prices, labelled closed with its read time; in session the 5-minute rule. */
export function holdingsAge(kiteAt, closed) {
  return {asOf: kiteAt || undefined, staleAfterS: 300, closed: closed === true};
}

export function holdingsKpis({kite, kiteAt, kiteReason, broker, needsLook = null, showRupees, closed, session = null}) {
  const base = holdingsAge(kiteAt, closed);
  // T-2856: before today's open Kite's day change is no move of today (a bare ₹0): the shared before-the-open words instead
  const preOpen = kite ? beforeOpenLine(session, 'today’s price moves') : '';
  const shown = (v, opts) => (showRupees === false ? null : isNum(v) ? kpiMoney(v, opts) : null);
  const why = showRupees === false ? HIDDEN : kiteReason || null;
  const loading = showRupees === null || (!kite && !kiteReason);
  const k = kite || {valued: [], allocation: []};
  const count = kite ? `${k.valued.length} ${k.valued.length === 1 ? 'stock' : 'stocks'}` : '';
  return [
    {id: 'value', label: 'Holdings value', ...base, loading, value: shown(k.total), reason: why || (k.total === null && kite ? 'Kite sent no last price for any holding' : undefined),
      change: count, help: HOLDINGS_KPI_HELP.value, source: 'Your Kite holdings: quantity times last price, added up',
      detail: <>{broker ? <p>{broker.title}: {broker.detail}</p> : null}{k.excluded ? <p>{k.excluded} holding(s) left out: Kite sent no value for them.</p> : null}</>},
    {id: 'today', label: 'Today', ...base, loading, value: preOpen ? null : shown(k.dayRs, {sign: true}) ?? (showRupees === false && isNum(k.dayPct) ? percentWords(k.dayPct) : null),
      reason: preOpen || (kite && k.dayPct === null ? 'Kite sent no day change for these holdings' : why || undefined),
      change: preOpen ? '' : percentWords(k.dayPct), changeValue: preOpen ? undefined : k.dayPct ?? undefined, changeKind: 'price',
      help: HOLDINGS_KPI_HELP.today, source: 'Your Kite holdings: each one’s change today, weighted by what it is worth'},
    {id: 'pnl', label: 'Total P&L', ...base, loading, value: shown(k.pnl, {sign: true}), reason: why || (k.pnl === null && kite ? 'Kite sent no P&L for these holdings' : undefined),
      change: percentWords(k.pnlPct), changeValue: closed && k.pnl < 0 ? undefined : k.pnl ?? undefined, changeKind: 'money', numeric: k.pnl,
      state: closed && k.pnl < 0 ? 'info' : undefined,
      rules: closed && k.pnl < 0 ? [] : [{op: '<', value: 0, state: 'crit'}, {op: '>', value: 0, state: 'ok'}],
      help: HOLDINGS_KPI_HELP.pnl, source: 'Your Kite holdings: profit or loss since you bought them, added up'},
    {id: 'needs', label: 'Needs a look', ...base, loading: !kite && !kiteReason, value: kite && isNum(needsLook) && !preOpen ? String(needsLook) : null, unit: needsLook === 1 ? 'stock' : 'stocks',
      reason: kiteReason || preOpen || undefined, change: kite && !preOpen ? NEEDS_A_LOOK_RULE : '', numeric: preOpen ? null : needsLook,
      rules: [{op: '>', value: 0, state: 'act'}, {op: '==', value: 0, state: 'ok'}],
      help: HOLDINGS_KPI_HELP.needs, source: 'Your Kite holdings: change today and profit or loss since you bought them'},
  ];
}
