// T-1403 P8 (T-1394 section 6.5), T-2507 (design 8.2, "What does this chart show, with my levels?"): the Charts KPI strip,
// from what the chart already derived (deriveChart: last price and its age, closed candles) and the trade on this symbol
// (Tracker positions: side, quantity, stop now, Target 1): Price now (a contract or stock; for an index the tile says its
// price is the header's), To your stop, To Target 1, Chart high-low, Volume today. T-2620: always these five tiles, whatever
// the subject, so the strip never gains or loses a tile when the chart's subject is decided (phone CLS 0.22). The last
// candle's time is the chart corner's age, not a tile. Pure (unit-tested in tests/t1403-page-screens.test.js). Read-only: nothing here is a signal.
import {fixed} from '@/lib/ui-core/money.js';   // T-2507: the one price format (was chart/model.js fmtPrice)
import {fmtQty} from './model';
import {kpiQty, sentenceMoney} from '@/lib/ui-core/money.js';
import {candleSession} from '@/lib/market-day';

// a level's rupees for the position, always signed (the one money format: the true minus sign, T-2507 audit M5)
const moneyMove = v => sentenceMoney(v, {sign: true});
import stopForce from '@/lib/stop-in-force.js';   // T-2050: the one stop of an open leg   // T-1533: compact counts (79.8 L), the full number in help

const finite = v => (typeof v === 'number' && Number.isFinite(v) ? v : null);
const AGE_STATE = {LIVE: 'ok', DELAYED: 'act', STALE: 'act', FROZEN: 'act', CLOSED: 'info', UNAVAILABLE: 'crit'};

/** T-1478: the basis of the Price now change, said on the tile (the header's change is vs the previous close). */
export const CHANGE_BASIS = 'from the open';
/** T-2620: what the Price now tile says for an index (T-2507: an index's price and change are shown once, in the header). */
export const INDEX_PRICE_REASON = 'an index’s price is in the market strip at the top';
/** T-2907 (live 5 Nov 12:03: a live NIFTY chart's Price now, To your stop and To target tiles read a bare "Not
 *  available"): a tile with no figure by design says why on its face in a few plain words (the full reason stays its
 *  tooltip and drawer), so "Not available" is left for a figure that should be there and is not. */
export const FACE_WORDS = Object.freeze({index: 'Top strip', noTrade: 'No trade', closedTrade: 'Trade shut', noVolume: 'None'});
export const CHANGE_BASIS_HELP = "from the shown session's first candle open to the price now (not the previous close the market strip uses).";

/** T-2571: each Charts KPI tile's (?) text, the one place: what the number is and where it comes from, then what to do
 *  when it is amber or red. Plain words only (tests/t2567-kpi-help.test.js). Values of this chart go in each drawer. */
export const CHART_KPI_HELP = Object.freeze({
  price: 'The last price of this contract or stock and its change from the chart’s first candle, from the live price stream and the candles. Amber means the price is late or old: check its age before acting on it.',
  stop: 'How far the price is from the stop in force on your trade, and the rupees you lose if it fills there, from the trades service. Red means the price is past your stop: look at the trade in Trades now.',
  t1: 'How far the price is from your trade’s first target, and the rupees there, from the trades service. It is never red; green means the target is reached.',
  range: 'The high and low of the candles this chart shows, from its closed candles; the index’s whole-day range is on the Dashboard. It is never red; it is a range, not a signal.',
  volume: 'How many shares or contracts traded in the shown session, from the chart’s closed candles; an index has none. It is never red; a thin volume can mean wider spreads and harder exits.',
});

/**
 * The KPIs in priority order: Price now, To your stop, To Target 1, Chart high-low, Volume today (always all five, T-2620).
 * `d` = deriveChart output, `view` = the chart view (title, option, trade), `staleSeconds` = the quote stale limit.
 */
export function chartKpis({d, view, staleSeconds, loading = false}) {
  const option = Boolean(view?.option);
  const index = Boolean(d?.indexSeries);   // T-2507: an index's price and change live once, in the header strip
  const s = candleSession(d?.closed);   // T-2507 audit M13: the one candle-session summary
  const last = finite(d?.lastPrice);
  const age = d?.age || {};
  const ageS = finite(age.secs);
  const closed = age.tone === 'CLOSED';
  const base = {ageS, staleAfterS: finite(staleSeconds) ?? undefined, closed};
  const pending = (id, label, source) => ({id, label, value: null, loading: true, help: CHART_KPI_HELP[id], source});
  if (loading && !s && last === null) {
    return [pending('price', 'Price now', 'candles last · age'), pending('stop', 'To your stop', 'trade stop now'),
      pending('t1', 'To Target 1', 'trade Target 1'), pending('range', 'Chart high-low', 'candles high / low'), pending('volume', 'Volume today', 'candles volume')];
  }
  const t = view?.trade || null;
  const qty = finite(Number(t?.quantity)) || 0;
  const sign = t?.side === 'SELL' ? -1 : 1;
  // T-2050 (26 Oct: this tile said ~107.3 while the Desk said 150.60 and Trades 120): the stop IN FORCE from the Tracker
  // (level_sources.in_force / risk_now: your plan > your GTT > MIA rule); a tighter MIA trail is named in the help only.
  const force = t ? stopForce.stopInForce(t) : null;
  // T-2376 (T-1529 retire): the stop is the Tracker's stop in force only; no fallback to raw levels (a second rule)
  const stop = force && force.known ? finite(force.stop) : null;
  const stopWhat = force && force.known && force.text ? `Stop in force ${force.text}` : `Stop now ${fixed(stop)}`;
  const STOP_SOURCE = 'Your recorded stop source (your plan > your GTT > rule) × quantity';
  const t1 = finite(Array.isArray(t?.levels?.targets) ? t.levels.targets[0] : null);
  const open = t && t.status === 'OPEN';
  const noTrade = !t ? 'no trade of yours on this symbol today' : !open ? 'your trade on this symbol is closed' : null;
  const noTradeFace = noTrade ? {value: t ? FACE_WORDS.closedTrade : FACE_WORDS.noTrade, state: 'info'} : {};
  const fromOpen = s && s.open ? ((last ?? s.close) - s.open) / s.open * 100 : null;
  return [
    // T-2620: an index keeps the tile (no gap, no shift when the subject is decided); its price lives once, in the header
    index ? {id: 'price', label: 'Price now', value: FACE_WORDS.index, state: 'info', reason: INDEX_PRICE_REASON, help: CHART_KPI_HELP.price, source: 'header market strip'}
      : {id: 'price', label: 'Price now', value: last === null ? null : fixed(last), reason: last === null ? 'no candle yet' : undefined,
      // T-1478: the change names its basis. The chart has no previous close (the market strip's % is vs the previous
      // close, from the quote), so this one is from the session open and says so; never two unlabelled answers.
      change: fromOpen === null ? undefined : `${fromOpen > 0 ? '+' : ''}${fromOpen.toFixed(1)} % ${CHANGE_BASIS}`, changeValue: fromOpen ?? undefined, changeKind: 'price',
      state: AGE_STATE[age.tone] || 'info', help: CHART_KPI_HELP.price, detail: `${age.text || ''} Change: ${CHANGE_BASIS_HELP}`.replace(/\s+/g, ' ').trim(),
      unit: option ? 'premium' : undefined, source: 'candles last · price stream · change from the session open', ...base},
    noTrade || stop === null || last === null
      ? {id: 'stop', label: 'To your stop', value: null, ...noTradeFace, reason: noTrade || (stop === null ? 'your trade has no stop recorded' : 'no price yet'), help: CHART_KPI_HELP.stop, source: STOP_SOURCE}
      : {id: 'stop', label: 'To your stop', value: fixed(Math.abs(last - stop)), unit: (last - stop) * sign >= 0 ? 'away' : 'past',
        change: moneyMove(-(last - stop) * sign * qty), changeValue: -1, changeKind: 'money', state: closed ? 'info' : (last - stop) * sign <= 0 ? 'crit' : 'info',
        help: CHART_KPI_HELP.stop, detail: `${stopWhat}; rupees for ${fmtQty(qty)} at the stop`, source: STOP_SOURCE, ...base},
    noTrade || t1 === null || last === null
      ? {id: 't1', label: 'To Target 1', value: null, ...noTradeFace, reason: noTrade || (t1 === null ? 'your trade has no Target 1 recorded' : 'no price yet'), help: CHART_KPI_HELP.t1, source: 'Your recorded target × quantity'}
      : {id: 't1', label: 'To Target 1', value: fixed(Math.abs(t1 - last)), unit: (t1 - last) * sign > 0 ? 'to go' : 'reached',
        change: moneyMove((t1 - last) * sign * qty), changeValue: 1, changeKind: 'money', state: (t1 - last) * sign <= 0 ? 'ok' : 'info',
        help: CHART_KPI_HELP.t1, detail: `Target 1 ${fixed(t1)}; rupees for ${fmtQty(qty)} there`, source: 'Your recorded target × quantity', ...base},
    s ? {id: 'range', label: 'Chart high-low', value: fixed(s.high - s.low), change: `${fixed(s.low)} – ${fixed(s.high)}`.length <= 12 ? `${fixed(s.low)} – ${fixed(s.high)}` : 'high − low',
      state: 'info', help: CHART_KPI_HELP.range, detail: `Low ${fixed(s.low)} · high ${fixed(s.high)} of the shown session, closed candles`, source: 'candles high / low', ...base}
      : {id: 'range', label: 'Chart high-low', value: null, reason: 'no closed candle yet', help: CHART_KPI_HELP.range, source: 'candles high / low'},
    d?.indexSeries ? {id: 'volume', label: 'Volume today', value: FACE_WORDS.noVolume, state: 'info', reason: 'indices have no traded volume', help: CHART_KPI_HELP.volume, source: 'candles volume'}
      : s ? {id: 'volume', label: 'Volume today', value: kpiQty(s.volume), unit: option ? 'contracts' : 'shares', state: 'info', help: CHART_KPI_HELP.volume, detail: `Traded volume of the shown session: ${fmtQty(s.volume)}`, source: 'candles volume', ...base}
        : {id: 'volume', label: 'Volume today', value: null, reason: 'no closed candle yet', help: CHART_KPI_HELP.volume, source: 'candles volume'},
  ];
}
