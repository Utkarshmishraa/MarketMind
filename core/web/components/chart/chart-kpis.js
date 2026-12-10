// T-1403 P8 (T-1394 section 6.5), T-2507 (design 8.2, "What does this chart show, with my levels?"): the Charts KPI strip,
// from what the chart already derived (deriveChart: last price and its age, closed candles) and the trade on this symbol
// (Tracker positions: side, quantity, stop now, Target 1): Price now, To your stop and To Target 1 (an open trade; else
// the nearest level above and below, UI WP-2 CH1), Chart high-low, Volume today (an index: its change from the open).
// T-2620: always five tiles, whatever the subject, so the strip never gains or loses a tile when the chart's subject is
// decided (phone CLS 0.22). The last candle's time is the chart corner's age, not a tile. Pure (unit-tested in tests/t1403-page-screens.test.js). Read-only: nothing here is a signal.
import {fixed} from '@/lib/ui-core/money.js';   // T-2507: the one price format (was chart/model.js fmtPrice)
import {fmtQty} from './model';
import {kpiQty, sentenceMoney} from '@/lib/ui-core/money.js';
import {candleSession, indexDayFacts} from '@/lib/market-day';
import {levelName} from './display';
import {istDateKey, istDateWeekday} from '@/lib/ist-format';

// a level's rupees for the position, always signed (the one money format: the true minus sign, T-2507 audit M5)
const moneyMove = v => sentenceMoney(v, {sign: true});
import stopForce from '@/lib/stop-in-force.js';   // T-2050: the one stop of an open leg   // T-1533: compact counts (79.8 L), the full number in help

const finite = v => (typeof v === 'number' && Number.isFinite(v) ? v : null);
const AGE_STATE = {LIVE: 'ok', DELAYED: 'act', STALE: 'act', FROZEN: 'act', CLOSED: 'info', UNAVAILABLE: 'crit'};

/** T-1478: the basis of the Price now change, said on the tile (the header's change is vs the previous close). */
export const CHANGE_BASIS = 'from the open';
export const CHANGE_BASIS_HELP = "from the shown session's first candle open to the price now (not the previous close the market strip uses).";
/** T-3813: what the price tile is with the market closed, beside the header strip's exchange close. */
export const CLOSED_PRICE_HELP = day => `Market closed: the close of the last candle${day ? ` of ${day}` : ''}. The header strip shows the exchange's official closing price; for a stock that is an average of the last 30 minutes, so the two can differ.`;
/** T-4224: the same for an index whose official close the feed sent: the header strip's own figure. */
export const INDEX_CLOSE_HELP = day => `Market closed: the exchange's closing value of the index${day ? ` on ${day}` : ''}, the same figure as the header strip. The last intraday candle can end at a different value.`;

/** T-2571: each Charts KPI tile's (?) text, the one place: what the number is and where it comes from, then what to do
 *  when it is amber or red. Plain words only (tests/t2567-kpi-help.test.js). Values of this chart go in each drawer. */
export const CHART_KPI_HELP = Object.freeze({
  price: 'The last price of this contract or stock and its change from the chart’s first candle, from the live price stream and the candles. Amber means the price is late or old: check its age before acting on it.',
  stop: 'How far the price is from the stop in force on your trade, and the rupees you lose if it fills there, from the trades service. Red means the price is past your stop: look at the trade in Trades now.',
  t1: 'How far the price is from your trade’s first target, and the rupees there, from the trades service. It is never red; green means the target is reached.',
  range: 'The high and low of the candles this chart shows, from its closed candles; the index’s whole-day range is on Home. It is never red; it is a range, not a signal.',
  volume: 'How many shares, or option and futures units (lots × lot size), traded in the shown session, from the chart’s closed candles; an index has none. It is never red; a thin volume can mean wider spreads and harder exits.',
  above: 'How far the price is below the nearest level drawn above it (yesterday, opening range, 20-day, 52-week, swing or idea levels), from the chart’s levels. Never red.',
  below: 'How far the price is above the nearest level drawn below it, from the chart’s levels. Never red.',
  change: 'The index’s change from the shown session’s first candle open, from its candles. Never red.',
});

/**
 * UI WP-2 (spec CH1): the nearest drawn level above (`dir` 1) or below (-1) the price, by its plain name; null when none.
 * `lines` = the chart's level lines ({title, price}); the chart's own range lines are not levels to trade against.
 */
export function nearestLevel(lines, last, dir) {
  if (last === null) return null;
  const pick = (lines || []).filter(l => l && finite(l.price) !== null && l.group !== 'range' && (dir > 0 ? l.price > last : l.price < last))
    .sort((a, b) => Math.abs(a.price - last) - Math.abs(b.price - last))[0];
  return pick ? {price: pick.price, name: levelName(pick.title).name, distance: Math.abs(pick.price - last)} : null;
}

/** T-3989 (live 17 Nov 2026: TITAN NOV 4950 CE read "3.75 L contracts"): an F&O candle's volume is in units (contracts × lot size). Kite Connect v3 "Market quotes and
 * instruments" (https://kite.trade/docs/connect/v3/market-quotes/, retrieved 2026-11-17) names no unit, so it was checked on served data (4,00,750 = 2,290 × lot 175). */
export function volumeDetail(volume, option, trade = null) {
  const lot = finite(Number(trade?.lot_size)), base = `Traded volume of the shown session: ${fmtQty(volume)}${option ? ' units (contracts × lot size)' : ''}`;
  return option && lot && lot > 0 ? `${base} · ${fmtQty(Math.round(volume / lot))} contracts of ${fmtQty(lot)}` : base;
}

/**
 * T-3997 (live 17 Nov: the tile said '+0.5 % from the open' and the High-low box '+0.35%' for one RELIANCE): the ONE
 * change from the shown session's open, to the price now (the live price, else the last closed candle's close), for the
 * Price now tile and the High-low card alike. {change, pct}; null without a session. `s`: candleSession. Pure.
 */
export function changeFromOpen(s, price, today = null) {
  if (!s || !finite(s.open)) return null;
  // T-4169 (live 19 Nov 09:19: 'From the open' of a 15m chart measured from yesterday's open until today's first candle
  // closed at 09:30): `today` (IST date, given while the market is open) rules out a session of an earlier day
  if (today && istDateKey(new Date(s.lastTime * 1000)) < today) return null;
  const now = finite(price) ?? finite(s.close);
  if (now === null) return null;
  return {change: now - s.open, pct: s.open ? (now - s.open) / s.open * 100 : null};
}

/**
 * The KPIs in priority order: Price now, To your stop, To Target 1, Chart high-low, Volume today (always all five, T-2620).
 * `d` = deriveChart output, `view` = the chart view (title, option, trade), `staleSeconds` = the quote stale limit.
 */
export function chartKpis({d, view, staleSeconds, loading = false, lines = null, indexFeed = null}) {
  const option = Boolean(view?.option);
  const derivative = option || view?.basis === 'contract';   // T-4019: a future's volume is units too (lots x lot size), never shares
  const s = candleSession(d?.closed);   // T-2507 audit M13: the one candle-session summary
  const age = d?.age || {};
  const ageS = finite(age.secs);
  const closed = age.tone === 'CLOSED';
  // T-4224: with the market closed an index's price is the exchange's close (indexDayFacts), never the last candle's
  const shownDay = s ? istDateKey(new Date(s.lastTime * 1000)) : null;
  const officialClose = closed && d?.indexSeries ? indexDayFacts(indexFeed, view?.chartSymbol, shownDay).close : null;
  const last = officialClose ?? finite(d?.lastPrice);
  const base = {ageS, staleAfterS: finite(staleSeconds) ?? undefined, closed};
  const pending = (id, label, source) => ({id, label, value: null, loading: true, help: CHART_KPI_HELP[id], source});
  if (loading && !s && last === null) {
    // T-4284 (live review 20 Nov 2026: the tiles swapped for other ones while a range loaded): the same five tiles as the loaded chart, greyed
    const trade = view?.trade?.status === 'OPEN';
    return [pending('price', 'Price now', 'candles last · age'), trade ? pending('stop', 'To your stop', 'trade stop now') : pending('above', 'Level above', 'chart levels'),
      trade ? pending('t1', 'To Target 1', 'trade Target 1') : pending('below', 'Level below', 'chart levels'), pending('range', 'Chart high-low', 'candles high / low'),
      d?.indexSeries ? pending('change', 'From the open', 'candles open · price') : pending('volume', 'Volume today', 'candles volume')];
  }
  const t = view?.trade || null;
  const qty = finite(Number(t?.quantity)) || 0;
  const sign = t?.side === 'SELL' ? -1 : 1;
  // T-2050 (26 Oct: this tile said ~107.3 while the Desk said 150.60 and Trades 120): the stop IN FORCE from the Tracker
  // (level_sources.in_force / risk_now: your plan > your GTT > core rule); a tighter core trail is named in the help only.
  const force = t ? stopForce.stopInForce(t) : null;
  // T-2376 (T-1529 retire): the stop is the Tracker's stop in force only; no fallback to raw levels (a second rule)
  const stop = force && force.known ? finite(force.stop) : null;
  const stopWhat = force && force.known && force.text ? `Stop in force ${force.text}` : `Stop now ${fixed(stop)}`;
  const STOP_SOURCE = 'Your recorded stop source (your plan > your GTT > rule) × quantity';
  const ladder = (Array.isArray(t?.levels?.targets) ? t.levels.targets : []).map(finite).filter((v) => v !== null);
  const t1 = finite(Array.isArray(t?.levels?.targets) ? t.levels.targets[0] : null);
  // T-4281 / T-4282 (live review 20 Nov 2026: 'To Target 1: 2.80 reached -₹182' with the price past it): the target tile
  // is about the NEXT target not yet reached, and a reached one reads as money gained beyond it, never a minus
  const targetTile = ({targets, last, sign, qty, base}) => {
    const at = targets.findIndex((v) => (v - last) * sign > 0);
    const n = at === -1 ? targets.length - 1 : at;   // every target reached: the last one is the one named
    const price = targets[n], gap = (price - last) * sign;
    const reached = gap <= 0;
    const earlier = n > 0 ? `Target ${n} reached. ` : '';
    return {id: 't1', label: `To Target ${n + 1}`, value: fixed(Math.abs(price - last)), unit: reached ? 'beyond it' : 'to go',
      change: moneyMove(-gap * qty * (reached ? 1 : -1)), changeValue: 1, changeKind: 'money', state: reached ? 'ok' : 'info',
      help: CHART_KPI_HELP.t1, detail: `${earlier}Target ${n + 1} ${fixed(price)}; rupees for ${fmtQty(qty)} ${reached ? 'beyond it' : 'there'}`,
      source: 'Your recorded target × quantity', ...base};
  };
  // T-4169: while open, only today's session has a change from the open, on every candle size (live 10 Dec: the 1D chart
  // set Wed's day move beside Thursday's live price)
  const todayKey = closed ? null : d?.phase?.date || null;
  // before today's first closed candle, today's open comes from the index feed, or from the day candle still forming
  const forming = todayKey && !d?.intraday && d?.forming && istDateKey(new Date(d.forming.time * 1000)) === todayKey ? finite(d.forming.open) : null;
  const dayOpen = todayKey && d?.indexSeries ? indexDayFacts(indexFeed, view?.chartSymbol, todayKey).open ?? forming : forming;
  const fromOpen = changeFromOpen(s, last, todayKey)?.pct ?? (dayOpen && last !== null ? (last - dayOpen) / dayOpen * 100 : null);
  // UI WP-2 (spec CH1, owner review 16 Nov: "Price now: Top strip", "To your stop: No trade", "Volume today: None" on an
  // index): the trade tiles only with an open trade; otherwise the distance to the nearest level above and below. An
  // index shows its price (its change from the open on a tile of its own, in volume's place). Always five tiles (T-2620).
  const levelTile = (id, dir) => {
    const lv = nearestLevel(lines ?? d?.lines, last, dir);
    const label = dir > 0 ? 'Level above' : 'Level below';
    return lv ? {id, label, value: fixed(lv.distance), unit: 'away', change: fixed(lv.price), state: 'info', help: CHART_KPI_HELP[id],
      detail: `${lv.name} at ${fixed(lv.price)}`, reason: lv.name, source: 'chart levels', ...base}
      : {id, label, value: null, reason: last === null ? 'no price yet' : `no level drawn ${dir > 0 ? 'above' : 'below'} the price`, help: CHART_KPI_HELP[id], source: 'chart levels'};
  };
  const tradeOpen = Boolean(t && t.status === 'OPEN');
  // T-3813 (17 Nov 2026, before the open: "Price now 25,220.05" beside the header's close 25,291.10, "From the open +0.06 %"
  // of the last session): with the market closed the price tile is the last candle's close of the session shown, named
  // with its day, and the index's move tile says it is the last session's
  const sessionDay = s ? istDateWeekday(istDateKey(new Date(s.lastTime * 1000))) : '';
  const closedPrice = closed && last !== null;
  const volumeLabel = closedPrice && sessionDay ? `Volume ${sessionDay}` : 'Volume today';
  const index = Boolean(d?.indexSeries);
  return [
    {id: 'price', label: closedPrice ? 'Last price' : 'Price now', value: last === null ? null : fixed(last), reason: last === null ? 'no candle yet' : undefined,
      // T-1478: the change names its basis. The chart has no previous close (the market strip's % is vs the previous
      // close, from the quote), so this one is from the session open and says so; never two unlabelled answers.
      // an index's change from the open is a tile of its own (UI WP-2 CH1), so its price tile carries none
      change: closedPrice && index ? (sessionDay ? `close of ${sessionDay}` : undefined)
        : fromOpen === null || index ? undefined : `${fromOpen > 0 ? '+' : ''}${fromOpen.toFixed(1)} % ${CHANGE_BASIS}${closedPrice && sessionDay ? `, ${sessionDay}` : ''}`,
      changeValue: index ? undefined : fromOpen ?? undefined, changeKind: 'price',
      state: AGE_STATE[age.tone] || 'info', help: CHART_KPI_HELP.price,
      detail: (closedPrice ? `${(officialClose === null ? CLOSED_PRICE_HELP : INDEX_CLOSE_HELP)(sessionDay)} Change: ${CHANGE_BASIS_HELP}` : `${age.text || ''} Change: ${CHANGE_BASIS_HELP}`).replace(/\s+/g, ' ').trim(),
      unit: option ? 'premium' : undefined, source: 'candles last · price stream · change from the session open', ...base},
    !tradeOpen ? levelTile('above', 1)
    : stop === null || last === null
      ? {id: 'stop', label: 'To your stop', value: null, reason: stop === null ? 'your trade has no stop recorded' : 'no price yet', help: CHART_KPI_HELP.stop, source: STOP_SOURCE}
      : {id: 'stop', label: 'To your stop', value: fixed(Math.abs(last - stop)), unit: (last - stop) * sign >= 0 ? 'away' : 'past',
        change: moneyMove(-(last - stop) * sign * qty), changeValue: -1, changeKind: 'money', state: closed ? 'info' : (last - stop) * sign <= 0 ? 'crit' : 'info',
        help: CHART_KPI_HELP.stop, detail: `${stopWhat}; rupees for ${fmtQty(qty)} at the stop`, source: STOP_SOURCE, ...base},
    !tradeOpen ? levelTile('below', -1)
    : t1 === null || last === null
      ? {id: 't1', label: 'To Target 1', value: null, reason: t1 === null ? 'your trade has no Target 1 recorded' : 'no price yet', help: CHART_KPI_HELP.t1, source: 'Your recorded target × quantity'}
      : targetTile({targets: ladder, last, sign, qty, base}),
    s ? {id: 'range', label: 'Chart high-low', value: fixed(s.high - s.low), unit: 'shown session', change: `${fixed(s.low)} – ${fixed(s.high)}`.length <= 12 ? `${fixed(s.low)} – ${fixed(s.high)}` : undefined,
      state: 'info', help: CHART_KPI_HELP.range, detail: `Low ${fixed(s.low)} · high ${fixed(s.high)} of the shown session, closed candles`, source: 'candles high / low', ...base}
      : {id: 'range', label: 'Chart high-low', value: null, reason: 'no closed candle yet', help: CHART_KPI_HELP.range, source: 'candles high / low'},
    d?.indexSeries ? {id: 'change', label: 'From the open', unit: closedPrice && sessionDay ? sessionDay : undefined, value: fromOpen === null ? null : `${fromOpen > 0 ? '+' : ''}${fromOpen.toFixed(2)} %`, changeValue: fromOpen ?? undefined, changeKind: 'price',
      reason: fromOpen === null ? (s && todayKey && istDateKey(new Date(s.lastTime * 1000)) < todayKey ? "waiting for today's first candle" : 'no closed candle yet') : undefined, state: 'info', help: CHART_KPI_HELP.change, detail: `Change: ${CHANGE_BASIS_HELP}`, source: 'candles open · price', ...base}
      : s ? {id: 'volume', label: volumeLabel, value: kpiQty(s.volume), unit: derivative ? 'units' : 'shares', state: 'info', help: CHART_KPI_HELP.volume, detail: volumeDetail(s.volume, derivative, t), source: 'candles volume', ...base}
        : {id: 'volume', label: 'Volume today', value: null, reason: 'no closed candle yet', help: CHART_KPI_HELP.volume, source: 'candles volume'},
  ];
}
