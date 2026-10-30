// T-1402 (T-1394 spec 6.3, Trades › Holdings; was /portfolio): the KPIs and cards of the Holdings tab on the one-layout
// template. Pure: Kite's read-only holdings snapshot, risk-day's account cash and the imported (manual) list in; the
// layout component specs out. The sums are of the rows Kite sent (quantity x last price, the `pnl` Kite reports); no
// figure is invented: a missing value says why. D-31: on a LAN host the rupee figures stay hidden (showRupees false).
import {kpiMoney} from '@/lib/ui-core/money.js';
import {fmtRupees} from '@/lib/personal-trades';
import {mapKiteHoldings} from './model';

const MAX_HOLDING_CARDS = 5;
const isNum = v => typeof v === 'number' && Number.isFinite(v);
const HIDDEN = 'Rupee figures are hidden on this host (shown on the trusted PC only, D-31)';

/** The figures of the Kite snapshot (sums of what Kite sent; a holding without a value is left out and counted). */
export function kiteFigures(rows = []) {
  const {valued, allocation, total, slices, gradient} = mapKiteHoldings(rows);
  const pnlKnown = valued.filter(r => isNum(r.pnl));
  const pnl = pnlKnown.length ? pnlKnown.reduce((s, r) => s + r.pnl, 0) : null;
  const invested = pnl !== null && total > 0 ? total - pnl : null;
  const dayKnown = allocation.filter(r => isNum(r.dayChange));
  const dayPct = dayKnown.length && total > 0 ? dayKnown.reduce((s, r) => s + r.marketValue * r.dayChange, 0) / dayKnown.reduce((s, r) => s + r.marketValue, 0) : null;
  const dayRs = dayKnown.length ? dayKnown.reduce((s, r) => s + (r.marketValue * r.dayChange) / (100 + r.dayChange), 0) : null;
  return {valued, allocation, total: allocation.length ? total : null, pnl, pnlPct: invested ? (100 * pnl) / invested : null, dayPct, dayRs,
    excluded: valued.length - allocation.length, slices, gradient};
}

const pct = v => (isNum(v) ? `${v > 0 ? '+' : v < 0 ? '−' : ''}${Math.abs(v).toFixed(2)} %` : '');

/** The six Holdings KPIs (spec 6.3): value, total P&L, today, count, cash, imported list. */
export function holdingsKpis({kite, kiteAt, kiteReason, broker, cash, cashAt, cashReason, imported, importedPnl, importedState, showRupees, closed}) {
  const base = {asOf: kiteAt || null, staleAfterS: 300, closed};
  const rupees = (v, opts) => (showRupees === false ? null : isNum(v) ? kpiMoney(v, opts) : null);
  const why = showRupees === false ? HIDDEN : kiteReason || null;
  const loading = showRupees === null || (!kite && !kiteReason);
  const k = kite || {valued: [], allocation: []};
  return [
    {id: 'value', label: 'Holdings value', ...base, loading, value: rupees(k.total), reason: why || (k.total === null && kite ? 'Kite sent no last price for any holding' : undefined),
      change: kite ? 'last price' : '', help: 'What your Kite holdings are worth at the last price (quantity x last price).', source: 'Kite holdings: sum of quantity x last price',
      detail: k.excluded ? <p>{k.excluded} holding(s) left out: Kite sent no value for them.</p> : null},
    {id: 'pnl', label: 'Total P&L', ...base, loading, value: rupees(k.pnl, {sign: true}), reason: why || (k.pnl === null && kite ? 'Kite sent no P&L for these holdings' : undefined),
      change: pct(k.pnlPct), changeValue: closed && k.pnl < 0 ? undefined : k.pnl ?? undefined, changeKind: 'money', numeric: k.pnl,
      state: closed && k.pnl < 0 ? 'info' : undefined,
      rules: closed && k.pnl < 0 ? [] : [{op: '<', value: 0, state: 'crit'}, {op: '>', value: 0, state: 'ok'}],
      help: 'Profit or loss on your Kite holdings since you bought them, as Kite reports it.', source: 'Kite holdings rows: sum(pnl)'},
    {id: 'today', label: 'Today', ...base, loading, value: rupees(k.dayRs, {sign: true}) ?? (showRupees === false && isNum(k.dayPct) ? pct(k.dayPct) : null),
      reason: kite && k.dayPct === null ? 'Kite sent no day change for these holdings' : why || undefined,
      change: pct(k.dayPct), changeValue: k.dayPct ?? undefined, changeKind: 'price',
      help: "Today's move of your holdings, weighted by what each is worth.", source: 'Kite holdings rows: dayChangePct weighted by quantity x ltp'},
    {id: 'count', label: 'Holdings', ...base, loading: !kite && !kiteReason, value: kite ? String(k.valued.length) : null, unit: k.valued.length === 1 ? 'stock' : 'stocks',
      reason: kiteReason || undefined, change: kite ? [...new Set(k.valued.map(r => r.exchange).filter(Boolean))].join(' · ') : '',
      help: 'How many holdings Kite reports.', source: 'Kite holdings rows', detail: broker ? <p>{broker.title}: {broker.detail}</p> : null},
    {id: 'cash', label: 'Cash', asOf: cashAt || null, staleAfterS: 900, closed, loading: !cashReason && cash === undefined,
      value: showRupees === false ? null : isNum(cash) ? kpiMoney(cash) : null, reason: showRupees === false ? HIDDEN : cashReason || undefined, change: 'Kite',
      help: 'Cash in your Kite account now (read-only margins).', source: 'Orchestrator day risk: Kite cash'},
    {id: 'imported', label: 'Imported list', asOf: null, loading: importedState === 'loading', value: importedState === 'error' ? null : String(imported),
      reason: importedState === 'error' ? 'the imported holdings could not be loaded' : undefined, unit: imported === 1 ? 'stock' : 'stocks',
      change: imported ? (showRupees === false || !isNum(importedPnl) ? '' : kpiMoney(importedPnl, {sign: true})) : 'none',
      help: 'Holdings you uploaded or added yourself (separate from Kite).', source: 'Holdings you uploaded or added'},
  ];
}

/** One card per Kite holding (the first MAX_HOLDING_CARDS by value; the rest are in the Kite holdings card). */
export function holdingCards(kite, {showRupees, kiteAt, closed = false}) {
  const rows = [...(kite?.valued || [])].sort((a, b) => (b.marketValue ?? -1) - (a.marketValue ?? -1));
  return rows.slice(0, MAX_HOLDING_CARDS).map((r, i) => {
    const name = r.symbol || r.tradingsymbol || 'Symbol not known';
    return {id: `h-${name}-${i}`, title: name, asOf: kiteAt || undefined, staleAfterS: 300,
      body: <div data-testid="kite-holding-tile">
        <p className="ui-kpi-value ui-tone" data-tone={r.pnlDirection === 'up' ? 'ok' : r.pnlDirection === 'down' ? closed ? 'info' : 'crit' : 'info'}>{showRupees ? (r.pnl == null ? '—' : fmtRupees(r.pnl)) : r.dayChangeText}</p>
        <p className="ui-state">{r.sharesText}{r.soldText ? <span data-testid="holding-sold"> · {r.soldText}</span> : null}{showRupees ? ` at ${r.avgPrice == null ? '—' : fmtRupees(r.avgPrice, {signed: false})} · now ${r.ltp == null ? '—' : fmtRupees(r.ltp, {signed: false})}` : ''} · today {r.dayChangeText}</p>
      </div>,
      full: <p className="ui-state">{showRupees ? `Market value ${r.marketValue == null ? '—' : fmtRupees(r.marketValue, {signed: false})}` : 'Rupee figures hidden on this host'}{r.t1Visible ? ` · T1 ${r.t1Quantity}` : ''}{r.pledgedVisible ? ` · pledged ${r.pledgedQuantity}` : ''}</p>};
  });
}
