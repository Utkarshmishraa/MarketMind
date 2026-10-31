// T-1402 (T-1394 spec 6.3, Trades › Holdings; was /portfolio): the KPIs and cards of the Holdings tab on the one-layout
// template. Pure: Kite's read-only holdings snapshot in; the layout component specs out. The sums are of the rows Kite sent (quantity x last price, the `pnl` Kite reports); no
// figure is invented: a missing value says why. D-31: on a LAN host the rupee figures stay hidden (showRupees false).
import {kpiMoney, signedNumber} from '@/lib/ui-core/money.js';
import {NEEDS_A_LOOK_RULE} from './holdings-view';
import {mapKiteHoldings} from './model';

const isNum = v => typeof v === 'number' && Number.isFinite(v);
const HIDDEN = 'Rupee figures are hidden on this host (shown on the trusted PC only, D-31)';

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
 *  card and the imported list is its own card, so neither is a tile. `needsLook` = the holdings down today and below your
 *  buy price (holdings-view buildHoldingsView actNow). */
export function holdingsKpis({kite, kiteAt, kiteReason, broker, needsLook = null, showRupees, closed}) {
  const base = {asOf: kiteAt || null, staleAfterS: 300, closed};
  const shown = (v, opts) => (showRupees === false ? null : isNum(v) ? kpiMoney(v, opts) : null);
  const why = showRupees === false ? HIDDEN : kiteReason || null;
  const loading = showRupees === null || (!kite && !kiteReason);
  const k = kite || {valued: [], allocation: []};
  const count = kite ? `${k.valued.length} ${k.valued.length === 1 ? 'stock' : 'stocks'}` : '';
  return [
    {id: 'value', label: 'Holdings value', ...base, loading, value: shown(k.total), reason: why || (k.total === null && kite ? 'Kite sent no last price for any holding' : undefined),
      change: count, help: 'What your Kite holdings are worth at the last price (quantity x last price).', source: 'Kite holdings: sum of quantity x last price',
      detail: <>{broker ? <p>{broker.title}: {broker.detail}</p> : null}{k.excluded ? <p>{k.excluded} holding(s) left out: Kite sent no value for them.</p> : null}</>},
    {id: 'today', label: 'Today', ...base, loading, value: shown(k.dayRs, {sign: true}) ?? (showRupees === false && isNum(k.dayPct) ? percentWords(k.dayPct) : null),
      reason: kite && k.dayPct === null ? 'Kite sent no day change for these holdings' : why || undefined,
      change: percentWords(k.dayPct), changeValue: k.dayPct ?? undefined, changeKind: 'price',
      help: "Today's move of your holdings, weighted by what each is worth.", source: 'Kite holdings rows: dayChangePct weighted by quantity x ltp'},
    {id: 'pnl', label: 'Total P&L', ...base, loading, value: shown(k.pnl, {sign: true}), reason: why || (k.pnl === null && kite ? 'Kite sent no P&L for these holdings' : undefined),
      change: percentWords(k.pnlPct), changeValue: closed && k.pnl < 0 ? undefined : k.pnl ?? undefined, changeKind: 'money', numeric: k.pnl,
      state: closed && k.pnl < 0 ? 'info' : undefined,
      rules: closed && k.pnl < 0 ? [] : [{op: '<', value: 0, state: 'crit'}, {op: '>', value: 0, state: 'ok'}],
      help: 'Profit or loss on your Kite holdings since you bought them, as Kite reports it.', source: 'Kite holdings rows: sum(pnl)'},
    {id: 'needs', label: 'Needs a look', ...base, loading: !kite && !kiteReason, value: kite && isNum(needsLook) ? String(needsLook) : null, unit: needsLook === 1 ? 'stock' : 'stocks',
      reason: kiteReason || undefined, change: kite ? NEEDS_A_LOOK_RULE : '', numeric: needsLook,
      rules: [{op: '>', value: 0, state: 'act'}, {op: '==', value: 0, state: 'ok'}],
      help: `Holdings that are ${NEEDS_A_LOOK_RULE.toLowerCase()} (in session). A fact, never advice.`, source: 'Kite holdings rows: day change and P&L'},
  ];
}
