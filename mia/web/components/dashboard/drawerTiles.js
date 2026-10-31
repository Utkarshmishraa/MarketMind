// T-1943 (owner 26 Oct; live 29 Oct: the NIFTY plan and NIFTY 50 today drawers showed raw rows, "KITE_CLOSED" and "as of
// UNAVAILABLE"): each Dashboard card's drawer as KPI tiles. Pure: the read-model fields in,
// tiles out through the ONE tile formatter (lib/ui-core/fact-format.js factTile: codes in words, real times or "not
// read yet"). Display only: nothing here is a signal, a level of its own or an order.
import {factTile} from '@/lib/ui-core/fact-format.js';
import {isNum, price} from './model';

const tile = (now, t) => factTile(t, now);
const level = (now, key, label, v) => tile(now, {key, label, value: v?.text || null, source: v?.source, asOf: v?.as_of,
  stale: v?.stale, reason: v?.reason || `${label} not in the plan`});

/** The NIFTY plan's drawer (niftyPlanView words): status, set time, the 09:30 levels and contracts. */
export function niftyPlanTiles(view, now) {
  if (!view?.available) return [tile(now, {key: 'plan', label: 'NIFTY plan today', value: null, reason: view?.reason || 'no NIFTY plan recorded today'})];
  return [
    tile(now, {key: 'status', label: 'Status', value: view.status || null, reason: 'status not sent'}),
    tile(now, {key: 'set', label: 'Set at', value: view.setAt ? view.setAt.replace(/^set /, '') : null, reason: 'set time not recorded'}),
    tile(now, {key: 'above', label: 'Bullish above', value: view.above?.text || null, unit: view.upside?.length ? `then ${view.upside.join(' → ')}` : undefined,
      reason: view.above?.reason}),
    tile(now, {key: 'below', label: 'Bearish below', value: view.below?.text || null, unit: view.downside?.length ? `then ${view.downside.join(' → ')}` : undefined,
      reason: view.below?.reason}),
    ...view.contracts.map(c => tile(now, {key: c.side, label: `${c.side} contract`, value: c.label || null, unit: c.lot ? `lot ${c.lot}` : undefined,
      reason: c.reason || 'no contract chosen'})),
  ];
}

/** An index card's drawer: the day's low, high and range, the previous close and yesterday's high / low (T-1399 /
 *  T-1402: the price and its move are shown once, in the header strip, never here). */
export function indexTiles(row, now, prev = null) {
  if (!row) return [];
  const asOf = row.timestamp;
  const p = (key, label, v) => tile(now, {key, label, value: isNum(v) ? price(v) : null, asOf, reason: 'not in the index feed'});
  const range = isNum(row.high) && isNum(row.low) ? Number(row.high) - Number(row.low) : null;
  return [
    p('low', 'Day low', row.low), p('high', 'Day high', row.high),
    tile(now, {key: 'range', label: 'Day range', value: range === null ? null : price(range), unit: 'pts', asOf, reason: 'low or high not in the index feed'}),
    p('prev', 'Previous close', row.previous_close),
    p('pdh', 'Yesterday\'s high', prev?.high), p('pdl', 'Yesterday\'s low', prev?.low),
  ];
}
