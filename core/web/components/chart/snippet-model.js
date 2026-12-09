// T-4237 (owner 19 Nov 2026: 'when we get an idea on screen we see almost all the details but the chart snippet is missing,
// telling where and when the breakout or breakdown happened'): the pure model of the signal chart snippet
// (TriggerSnippet.jsx). It decides WHICH chart to read (the existing chart view, the Charts page's own read), which candles
// of it to draw (the last few, widened back to the signal candle), which candle is the signal, and which lines each pane
// carries. Everything it draws comes from the idea's served `trigger` block (core/ideas/desk_view_trigger.py): the level that
// broke, the entry zone, the stops, the targets, the candle time and length. It works out no percent, lag or level of its own.
// No DOM, no network, no clock.
import {LAYOUT} from '@/lib/ui-layout.js';
import {resolvePair} from './pairing';

const S = LAYOUT.snippet;
export const SNIPPET_RANGE = '1D';
export const DEFAULT_TIMEFRAME = '5minute';
const SECONDS = {minute: 60, '3minute': 180, '5minute': 300, '10minute': 600, '15minute': 900, '30minute': 1800, '60minute': 3600};
const fin = v => (typeof v === 'number' && Number.isFinite(v) && v > 0 ? v : null);
const price = v => v.toLocaleString('en-IN', {minimumFractionDigits: 2, maximumFractionDigits: 2});

/** What to read: {view: {chartSymbol, exchange}, pair, timeframe, assumed} from the trigger's chart identity (the contract
 *  with its underlying on top, or the stock alone), or null when the trigger names nothing to chart. `assumed`: the candle
 *  length was not stored, so the page says it draws 5-minute candles. */
export function snippetRead(trigger) {
  const c = trigger?.chart;
  if (!c || !(c.contract || c.symbol)) return null;
  const pair = resolvePair({tradingsymbol: c.contract || c.symbol, exchange: c.exchange, kind: c.kind, underlying: c.symbol,
    option_type: c.option_type, label: c.symbol});
  if (!pair) return null;
  const own = pair.mode === 'pair' ? pair.contract : pair.single;
  const timeframe = SECONDS[c.timeframe] ? c.timeframe : DEFAULT_TIMEFRAME;
  return {view: {chartSymbol: own.symbol, exchange: own.exchange || undefined}, pair, timeframe, assumed: !SECONDS[c.timeframe]};
}

/** Epoch seconds of an ISO time, null when unreadable. */
export const epochOf = iso => { const t = Date.parse(iso || ''); return Number.isFinite(t) ? Math.floor(t / 1000) : null; };

/** Why a signal candle cannot be marked in these candles, in words ('' when it can: `index` >= 0). */
function missingWhy(candles, signalAt) {
  if (!candles.length) return 'no candles were read';
  if (signalAt === null) return 'the signal time was not stored';
  if (signalAt < candles[0].time) return 'the signal is before the candles read (an earlier session)';
  if (signalAt >= candles.at(-1).time + 1) return 'the signal is after the newest candle read';
  return 'this series has no candle at the signal time';
}

/**
 * The candles to draw and the signal candle among them. `candles`: the series read (ascending); `trigger`: the served block;
 * `seconds`: the candle length of the series. The window is the last `snippet.candles`, widened back to `snippet.lead`
 * candles before the signal when the signal is older (when that would be more than `snippet.maxCandles` the last ones stay). The signal candle is the one
 * that CLOSED at the signal time (its open is the close minus the candle length). Returns {candles, signalTime, nowTime,
 * state: 'ok' | 'no-candles' | 'no-signal', why}: 'no-signal' still draws the candles, without the mark, and says why.
 */
export function snippetWindow(candles, trigger, seconds = SECONDS[DEFAULT_TIMEFRAME]) {
  const list = Array.isArray(candles) ? candles.filter(c => Number.isFinite(c?.time)) : [];
  if (!list.length) return {candles: [], signalTime: null, nowTime: null, state: 'no-candles', why: 'no candles were read'};
  const closeAt = epochOf(trigger?.signal?.at);
  const opened = closeAt === null ? null : closeAt - seconds;
  const index = opened === null ? -1 : list.findIndex(c => c.time <= opened && opened < c.time + seconds);
  let start = Math.max(0, list.length - S.candles);
  if (index >= 0 && index < start && list.length - Math.max(0, index - S.lead) <= S.maxCandles) start = Math.max(0, index - S.lead);
  const shown = list.slice(start);
  const marked = index >= start;
  return {candles: shown, signalTime: marked ? list[index].time : null, nowTime: shown.at(-1).time,
    state: marked ? 'ok' : 'no-signal',
    why: marked ? '' : index >= 0 ? 'the signal is further back than the candles drawn' : missingWhy(list, opened)};
}

/** One line of a pane: {id, price, title, tone, dashed}. */
const line = (id, value, title, tone, dashed = false) => (fin(value) ? {id, price: value, title: `${title} ${price(value)}`, tone, dashed} : null);

/** The lines of one pane. By default only the five that matter: role 'underlying' (the top pane of an option's pair) carries
 *  the one key level, the level that broke; 'contract': the entry, the stop now, T1 and T2; 'single' (a stock): the level that
 *  broke and those four. `extra` (the one "More lines" switch) adds the rest: the top of the entry zone, where the stop
 *  started, T3 and the underlying's invalidation. A level the idea did not store is not drawn. */
export function paneLines(trigger, role, extra = false) {
  const lv = trigger?.levels || {};
  const broke = line('broke', lv.broke, lv.direction === 'down' ? 'Broke below' : 'Broke above', 'dec');
  const inval = line('invalidation', lv.invalidation, 'Idea fails at', 'crit', true);
  const moved = lv.stop_initial && lv.stop_now && lv.stop_initial !== lv.stop_now;
  const targets = (Array.isArray(lv.targets) ? lv.targets : []).slice(0, 3).map((t, i) => line(`t${i + 1}`, t, `T${i + 1}`, 'ok'));
  const main = [line('entry', lv.entry, 'Entry', 'info'), line('stop', lv.stop_now, 'Stop', 'crit'), targets[0], targets[1]];
  const more = [line('zone', lv.zone_high, 'Entry zone ends', 'info', true), moved ? line('stop0', lv.stop_initial, 'Stop at start', 'crit', true) : null, targets[2]];
  const own = extra ? [...main, ...more] : main;
  const picked = role === 'underlying' ? (extra ? [broke, inval] : [broke]) : role === 'contract' ? own : [broke, ...own];
  return picked.filter(Boolean);
}

/** Where each line's label sits so none overlaps another: `items` [{id, y}] (the line's pixel height), labels `gap` px tall at
 *  least, kept inside [min, max]. Returns [{id, y}] in the same order as given: labels are pushed apart from the top down,
 *  and pulled back up from the bottom when they run past `max`. Pure: the chart reads the pixels, this places the labels. */
export function spreadLabels(items, {gap, min = 0, max = Infinity}) {
  const order = items.map((it, i) => ({...it, i})).sort((a, b) => a.y - b.y || a.i - b.i);
  order.forEach((it, k) => { it.y = Math.max(it.y, k ? order[k - 1].y + gap : min); });
  for (let k = order.length - 1; k >= 0; k--) {
    const limit = k === order.length - 1 ? max : order[k + 1].y - gap;
    if (order[k].y > limit) order[k].y = limit;
  }
  return order.sort((a, b) => a.i - b.i).map(({id, y}) => ({id, y}));
}

/** The words under the chart: the two served lines, the late word, and what the chart could not show. */
export function snippetWords(trigger, ...problems) {
  return {rule: trigger?.lines?.rule || '', signal: trigger?.lines?.signal || '', late: trigger?.late || null,
    problems: problems.filter(Boolean)};
}
