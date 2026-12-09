// T-4237 (owner 19 Nov 2026): the pure model of the signal chart snippet (TriggerSnippet.jsx): which chart to read (the Charts page's own read), which
// candles of it to draw (the last few, widened back to the signal candle), which candle is the signal and which lines each pane carries. Everything
// comes from the idea's served `trigger` block (core/ideas/desk_view_trigger.py); no percent, lag or level of its own. No DOM, network or clock.
import {LAYOUT} from '@/lib/ui-layout.js';
import {resolvePair} from './pairing';

export const SNIPPET_RANGE = '1D';
export const DEFAULT_TIMEFRAME = '5minute';
export const SECONDS = {minute: 60, '3minute': 180, '5minute': 300, '10minute': 600, '15minute': 900, '30minute': 1800, '60minute': 3600};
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

/** The words under the chart: the two served lines, the late word, and what the chart could not show. */
export function snippetWords(trigger, ...problems) {
  return {rule: trigger?.lines?.rule || '', signal: trigger?.lines?.signal || '', late: trigger?.late || null,
    problems: problems.filter(Boolean)};
}
