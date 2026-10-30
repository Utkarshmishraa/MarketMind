// T-1943 (owner 26 Oct; live 29 Oct: the Morning brief, NIFTY plan, Evening recap and NIFTY 50 today drawers showed raw
// rows, "KITE_CLOSED" and "as of UNAVAILABLE"): each Dashboard card's drawer as KPI tiles. Pure: the read-model fields in,
// tiles out through the ONE tile formatter (lib/ui-core/fact-format.js factTile: codes in words, real times or "not
// read yet"). Display only: nothing here is a signal, a level of its own or an order.
import {factTile} from '@/lib/ui-core/fact-format.js';
import {isNum, price} from './model';

const tile = (now, t) => factTile(t, now);
const level = (now, key, label, v) => tile(now, {key, label, value: v?.text || null, source: v?.source, asOf: v?.as_of,
  stale: v?.stale, reason: v?.reason || `${label} not in the plan`});

/** The Morning brief's drawer: bias, the NIFTY trigger levels and their next levels, VIX, PCR, ban list, yesterday. */
export function briefTiles(plan, now) {
  const b = plan?.morning_brief;
  if (!b) return [];
  const above = b.levels?.above, below = b.levels?.below;
  const y = b.yesterday || {};
  const ban = b.fno_ban || {};
  return [
    tile(now, {key: 'bias', label: 'Bias', value: b.bias?.value || null, source: b.bias?.source, asOf: b.bias?.as_of, stale: b.bias?.stale,
      reason: b.bias?.reason || 'no market trend reading'}),
    level(now, 'above', `Above · ${above?.trigger?.label || 'trigger'}`, above?.trigger),
    ...(above?.next || []).map((v, i) => level(now, `above-${i}`, `Then · ${v.label || 'next level'}`, v)),
    level(now, 'below', `Below · ${below?.trigger?.label || 'trigger'}`, below?.trigger),
    ...(below?.next || []).map((v, i) => level(now, `below-${i}`, `Then · ${v.label || 'next level'}`, v)),
    ...(b.levels?.option_interest || []).map((v, i) => level(now, `oi-${i}`, v.label || 'option interest', v)),
    tile(now, {key: 'vix', label: 'India VIX', value: b.india_vix?.value ?? null, source: b.india_vix?.source, asOf: b.india_vix?.as_of,
      stale: b.india_vix?.stale, reason: b.india_vix?.reason || 'VIX not read'}),
    tile(now, {key: 'pcr', label: 'PCR · NIFTY', value: b.pcr?.value ?? null, source: b.pcr?.source, asOf: b.pcr?.as_of, stale: b.pcr?.stale,
      reason: b.pcr?.reason || 'option chain not read'}),
    tile(now, {key: 'ban', label: 'F&O ban list', value: Array.isArray(ban.items) ? (ban.items.length ? ban.items.join(', ') : 'none') : null,
      source: ban.source, asOf: ban.as_of, reason: ban.reason || 'ban list not loaded'}),
    tile(now, {key: 'yesterday', label: 'Yesterday', value: isNum(y.total_r) ? `${Number(y.total_r).toFixed(2)} R` : null,
      unit: isNum(y.wins) && isNum(y.losses) ? `${y.wins} wins · ${y.losses} losses` : undefined, source: y.source, asOf: y.as_of,
      reason: y.reason || 'total R not held'}),
  ];
}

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

/** The Evening recap's drawer: the session's idea outcomes; R to 2 decimals. */
export function recapTiles(recap, now) {
  if (!recap?.visible) return [];
  const why = k => recap.reasons?.[k] || 'session outcome not held';
  const count = (key, label) => tile(now, {key, label, value: isNum(recap[key]) ? String(recap[key]) : null, reason: why(key)});
  const m = recap.biggest_mover;
  return [
    count('ideas', 'Ideas'), count('hits', 'Hits'), count('stops', 'Stops'),
    tile(now, {key: 'total_r', label: 'Total R', value: isNum(recap.total_r) ? `${Number(recap.total_r).toFixed(2)} R` : null, reason: why('total_r')}),
    tile(now, {key: 'mover', label: 'Biggest mover', value: m ? m.symbol : null, unit: m && isNum(m.r) ? `${Number(m.r).toFixed(2)} R` : undefined,
      source: m?.source, asOf: m?.as_of, reason: recap.reasons?.biggest_mover || 'no settled live idea with known R'}),
  ];
}

/** An index card's drawer: the day's low, high and range, the previous close (T-1399 / T-1402: the price and its move are
 *  shown once, in the Market panel, never here). */
export function indexTiles(row, now) {
  if (!row) return [];
  const asOf = row.timestamp;
  const p = (key, label, v) => tile(now, {key, label, value: isNum(v) ? price(v) : null, asOf, reason: 'not in the index feed'});
  const range = isNum(row.high) && isNum(row.low) ? Number(row.high) - Number(row.low) : null;
  return [
    p('low', 'Day low', row.low), p('high', 'Day high', row.high),
    tile(now, {key: 'range', label: 'Day range', value: range === null ? null : price(range), unit: 'pts', asOf, reason: 'low or high not in the index feed'}),
    p('prev', 'Previous close', row.previous_close),
  ];
}
