// T-1403 P8 (T-1394 section 6.5): the Charts KPI strip, from what the chart already derived (deriveChart: last price and
// its age, closed candles) and the trade on this symbol (Tracker positions: side, quantity, stop now, Target 1). Pure
// (unit-tested in tests/t1403-page-screens.test.js). Levels in rupees for the position's quantity; never an index price
// beyond the chart's own series (index prices are in the Market & status panel). Read-only: nothing here is a signal.
import {fmtPrice, fmtQty} from './model';
import {kpiQty} from '@/lib/ui-core/money.js';
import stopForce from '@/lib/stop-in-force.js';   // T-2050: the one stop of an open leg   // T-1533: compact counts (79.8 L), the full number in help

const finite = v => (typeof v === 'number' && Number.isFinite(v) ? v : null);
const rupees = v => `${v < 0 ? '-' : '+'}₹${Math.abs(Math.round(v)).toLocaleString('en-IN')}`;
const AGE_STATE = {LIVE: 'ok', DELAYED: 'act', STALE: 'act', FROZEN: 'act', CLOSED: 'info', UNAVAILABLE: 'crit'};

/** T-1478: the basis of the Price now change, said on the tile (the market strip's change is vs the previous close). */
export const CHANGE_BASIS = 'from open';
export const CHANGE_BASIS_HELP = "from the shown session's first candle open to the price now (not the previous close the market strip uses).";

/** The shown session from closed candles: open, high, low, close, volume (IST calendar day of the last candle). */
export function sessionOf(closed) {
  const bars = (closed || []).filter(c => c && Number.isFinite(c.time));
  if (!bars.length) return null;
  const dayOf = c => Math.floor((c.time + 19800) / 86400);
  const last = dayOf(bars.at(-1));
  const today = bars.filter(c => dayOf(c) === last);
  return {open: Number(today[0].open), high: Math.max(...today.map(c => Number(c.high))), low: Math.min(...today.map(c => Number(c.low))),
    close: Number(today.at(-1).close), volume: today.reduce((s, c) => s + (Number(c.volume) || 0), 0), lastTime: bars.at(-1).time};
}

/**
 * The six KPIs in priority order: Premium (or Price) now, To your stop, To Target 1, Day range, Volume today, Last candle.
 * `d` = deriveChart output, `view` = the chart view (title, option, trade), `staleSeconds` = the quote stale limit.
 */
export function chartKpis({d, view, staleSeconds, loading = false}) {
  const option = Boolean(view?.option);
  const s = sessionOf(d?.closed);
  const last = finite(d?.lastPrice);
  const age = d?.age || {};
  const ageS = finite(age.secs);
  const closed = age.tone === 'CLOSED';
  const base = {ageS, staleAfterS: finite(staleSeconds) ?? undefined, closed};
  const help = 'From the chart\'s own candles (closed candles; the forming candle from the price stream).';
  const pending = (id, label, source) => ({id, label, value: null, loading: true, help, source});
  if (loading && !s && last === null) {
    return [pending('price', option ? 'Premium now' : 'Price now', 'candles last · age'), pending('stop', 'To your stop', 'trade stop now'),
      pending('t1', 'To Target 1', 'trade Target 1'), pending('range', 'Day range', 'candles high / low'), pending('volume', 'Volume today', 'candles volume'),
      pending('candle', 'Last candle', 'candles time')];
  }
  const t = view?.trade || null;
  const qty = finite(Number(t?.quantity)) || 0;
  const sign = t?.side === 'SELL' ? -1 : 1;
  // T-2050 (26 Oct: this tile said ~107.3 while the Desk said 150.60 and Trades 120): the stop IN FORCE from the Tracker
  // (level_sources.in_force / risk_now: your plan > your GTT > MIA rule); a tighter MIA trail is named in the help only.
  const force = t ? stopForce.stopInForce(t) : null;
  // T-2376 (T-1529 retire): the stop is the Tracker's stop in force only; no fallback to raw levels (a second rule)
  const stop = force && force.known ? finite(force.stop) : null;
  const stopWhat = force && force.known && force.text ? `Stop in force ${force.text}` : `Stop now ${fmtPrice(stop)}`;
  const STOP_SOURCE = 'Tracker level_sources.in_force (your plan > your GTT > MIA rule) × quantity';
  const t1 = finite(Array.isArray(t?.levels?.targets) ? t.levels.targets[0] : null);
  const open = t && t.status === 'OPEN';
  const noTrade = !t ? 'no trade of yours on this symbol today' : !open ? 'your trade on this symbol is closed' : null;
  const fromOpen = s && s.open ? ((last ?? s.close) - s.open) / s.open * 100 : null;
  return [
    {id: 'price', label: option ? 'Premium now' : 'Price now', value: last === null ? null : fmtPrice(last), reason: last === null ? 'no candle yet' : undefined,
      // T-1478: the change names its basis. The chart has no previous close (the market strip's % is vs the previous
      // close, from the quote), so this one is from the session open and says so; never two unlabelled answers.
      change: fromOpen === null ? undefined : `${fromOpen > 0 ? '+' : ''}${fromOpen.toFixed(1)} % ${CHANGE_BASIS}`, changeValue: fromOpen ?? undefined, changeKind: 'price',
      state: AGE_STATE[age.tone] || 'info', help: `${help} ${age.text || ''} Change: ${CHANGE_BASIS_HELP}`.replace(/\s+/g, ' ').trim(),
      source: 'candles last · price stream · change from the session open', ...base},
    noTrade || stop === null || last === null
      ? {id: 'stop', label: 'To your stop', value: null, reason: noTrade || (stop === null ? 'your trade has no stop recorded' : 'no price yet'), help: 'How far the price is above your stop, and the rupees it costs if it fills there', source: STOP_SOURCE}
      : {id: 'stop', label: 'To your stop', value: fmtPrice(Math.abs(last - stop)), unit: (last - stop) * sign >= 0 ? 'away' : 'past',
        change: rupees(-(last - stop) * sign * qty), changeValue: -1, changeKind: 'money', state: closed ? 'info' : (last - stop) * sign <= 0 ? 'crit' : 'info',
        help: `${stopWhat}; rupees for ${fmtQty(qty)} at the stop`, source: STOP_SOURCE, ...base},
    noTrade || t1 === null || last === null
      ? {id: 't1', label: 'To Target 1', value: null, reason: noTrade || (t1 === null ? 'your trade has no Target 1 recorded' : 'no price yet'), help: 'How far Target 1 is, and the rupees there', source: 'Tracker positions levels.targets[0] × quantity'}
      : {id: 't1', label: 'To Target 1', value: fmtPrice(Math.abs(t1 - last)), unit: (t1 - last) * sign > 0 ? 'to go' : 'reached',
        change: rupees((t1 - last) * sign * qty), changeValue: 1, changeKind: 'money', state: (t1 - last) * sign <= 0 ? 'ok' : 'info',
        help: `Target 1 ${fmtPrice(t1)}; rupees for ${fmtQty(qty)} there`, source: 'Tracker positions levels.targets[0] × quantity', ...base},
    s ? {id: 'range', label: 'Day range', value: fmtPrice(s.high - s.low), change: `${fmtPrice(s.low)} – ${fmtPrice(s.high)}`.length <= 12 ? `${fmtPrice(s.low)} – ${fmtPrice(s.high)}` : 'high − low',
      state: 'info', help: `Low ${fmtPrice(s.low)} · high ${fmtPrice(s.high)} of the shown session, closed candles`, source: 'candles high / low', ...base}
      : {id: 'range', label: 'Day range', value: null, reason: 'no closed candle yet', help, source: 'candles high / low'},
    d?.indexSeries ? {id: 'volume', label: 'Volume today', value: null, reason: 'indices have no traded volume', help, source: 'candles volume'}
      : s ? {id: 'volume', label: 'Volume today', value: kpiQty(s.volume), unit: option ? 'contracts' : 'shares', state: 'info', help: `Traded volume of the shown session: ${fmtQty(s.volume)}`, source: 'candles volume', ...base}
        : {id: 'volume', label: 'Volume today', value: null, reason: 'no closed candle yet', help, source: 'candles volume'},
    s ? {id: 'candle', label: 'Last candle', value: new Date(s.lastTime * 1000).toLocaleTimeString('en-IN', {hour: '2-digit', minute: '2-digit', hour12: false, timeZone: 'Asia/Kolkata'}),
      unit: 'IST', state: 'info', help: 'When the newest closed candle of this chart started', source: 'candles time', ...base}
      : {id: 'candle', label: 'Last candle', value: null, reason: 'no closed candle yet', help, source: 'candles time'},
  ];
}
