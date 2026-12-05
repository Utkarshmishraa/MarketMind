// Your trade on the chart (moved from ./model.js, owner 8 Nov 2026 Charts rebuild: small files): the fills of a leg
// from the trade journal, their marks on the candles, and the leg's lines (rule levels vs yours). Pure, read-only.
import {ruleStopOn} from '@/lib/ui-core/plain-words.js';
import {fixed} from '@/lib/ui-core/money.js';
import {chartColor} from '@/lib/chart-palette';
import stopForce from '@/lib/stop-in-force.js';   // T-2050: the one stop of an open leg
import {fmtQty, istHMS, num} from './model';

const toSec = v => { const t = typeof v === 'number' ? v : Date.parse(v); return Number.isFinite(t) ? Math.floor(t / (typeof v === 'number' && v < 1e11 ? 1 : 1000)) : null; };

// ── my trade lines and fills (must-fix 1) ─────────────────────────────────────────────────────────────────────

// T-1486: tones are token names (lib/chart-palette.chartColor), resolved per theme when a line is built
export const MINE_STYLES = {
  avg: { tone: 'text', lineStyle: 0, lineWidth: 2 }, first: { tone: 'text', lineStyle: 1, lineWidth: 1 },
  exit: { tone: 'muted', lineStyle: 2, lineWidth: 1 }, stopEntry: { tone: 'crit', lineStyle: 0, lineWidth: 2 },
  stopNow: { tone: 'crit', lineStyle: 2, lineWidth: 2 }, ownStop: { tone: 'crit', lineStyle: 4, lineWidth: 1 },
  target: { tone: 'ok', lineStyle: 0, lineWidth: 1 }, inv: { tone: 'crit', lineStyle: 3, lineWidth: 2 },
};

/** The fills of one Tracker leg from the trade journal (same contract and product, inside the leg's time window). */
export function fillsForTrade(journalItems, trade) {
  if (!trade || !Array.isArray(journalItems)) return [];
  const from = trade.opened_at_basis === 'CARRIED_FROM_EARLIER_SESSION' ? null : toSec(trade.opened_at);
  const to = trade.status === 'CLOSED' ? toSec(trade.closed_at) : null;
  return journalItems.filter(f => f && f.symbol === trade.tradingsymbol
      && (!trade.exchange || !f.exchange || f.exchange === trade.exchange)
      && (!trade.product || !f.product || f.product === trade.product))
    .map(f => ({ ...f, sec: toSec(f.at) }))
    .filter(f => f.sec !== null && (from === null || f.sec >= from) && (to === null || f.sec <= to))
    .sort((a, b) => a.sec - b.sec);
}

/** Markers at each fill (side, quantity, price, Kite fill time). On the underlying view they sit above/below the bar. */
export function fillMarkers(fills, candles, trade, { priced = true } = {}) {
  const list = candles || [];
  if (!list.length) return [];
  // T-521: several fills of one side inside one candle used to give one marker each at (almost) the same point, so
  // their texts were drawn on top of each other and read as doubled text. They are now one marker per candle and side:
  // total quantity, quantity-weighted average price, fill count and first-last fill time.
  const groups = new Map();
  for (const f of fills || []) {
    let bar = null;
    for (const c of list) { if (c.time <= f.sec) bar = c; else break; }
    if (!bar) continue;
    const k = `${bar.time}|${f.side}`;
    const g = groups.get(k) || { bar, side: f.side, qty: 0, value: 0, n: 0, first: f.sec, last: f.sec };
    const q = Number(f.quantity) || 0;
    g.qty += q; g.value += q * Number(f.price); g.n += 1;
    g.first = Math.min(g.first, f.sec); g.last = Math.max(g.last, f.sec);
    g.price = g.qty > 0 ? g.value / g.qty : Number(f.price);
    groups.set(k, g);
  }
  const out = [];
  for (const { bar, side, qty, n, first, last, price } of groups.values()) {
    const opening = trade ? side === trade.side : true;
    const when = n > 1 && last !== first ? `${istHMS(first)}–${istHMS(last)}` : istHMS(first);
    const text = `${opening ? '' : 'exit '}${side} ${fmtQty(qty)} @ ${n > 1 ? 'avg ' : ''}${fixed(price)}${n > 1 ? ` (${n} fills)` : ''} ${when}`;
    const buy = side === 'BUY';
    const f = { price };
    const color = chartColor(buy ? 'up' : 'down');
    out.push(priced
      ? { time: bar.time, position: 'atPriceMiddle', price: Number(f.price), shape: buy ? 'arrowUp' : 'arrowDown', color, text }
      : { time: bar.time, position: buy ? 'belowBar' : 'aboveBar', shape: buy ? 'arrowUp' : 'arrowDown', color, text: `${text} (premium)` });
  }
  return out.sort((a, b) => a.time - b.time);
}

/**
 * Read-only lines for my trade. Every line comes from a Tracker field; a missing field is not drawn and a note says
 * so (never invented). `basis` 'underlying' draws only the invalidation in underlying points.
 */
export function tradeLines(trade, fills, { basis = 'premium', journalOk = true } = {}) {
  const lines = [], notes = [];
  if (!trade) return { lines, notes };
  const lv = trade.levels || {};
  // T-1510 (live f314c097: "MY T1 229.25 / MY STOP AT ENTRY 145.85" where Trades says "core's rule stop"): the Tracker's
  // rule levels (stop, targets, underlying invalidation) are core's in every payload; only your fills, your own stop and
  // your broker GTT are YOUR. Each line says whose it is (owner 'mia' | 'yours'), so the Show menu can switch them apart.
  const add = (key, title, price, { tone, ...style }) => { const p = num(price); if (p !== null) lines.push({ id: `mine:${key}:${p}`, group: 'mine', owner: /^YOUR\b/.test(title) ? 'yours' : 'mia', title, price: p, color: chartColor(tone), ...style }); };
  if (basis === 'underlying') {
    const inv = num(lv.underlying_invalidation);
    const on = trade.underlying ? String(trade.underlying).toUpperCase() : 'the underlying';
    if (inv !== null) add('inv', `${ruleStopOn(trade.underlying)} ${fixed(inv)}`, inv, {...MINE_STYLES.inv, source: `Stop on ${on} from the rule for your trade${trade.tradingsymbol ? ` ${trade.tradingsymbol}` : ''}; not a stop you placed`});
    else notes.push(`No stop on ${on} in your trade record for this trade: not drawn.`);
    notes.push('Entry, stop and target lines are premium prices: they are drawn on the contract chart.');
    return { lines, notes };
  }
  const carried = trade.opened_at_basis === 'CARRIED_FROM_EARLIER_SESSION';
  const carriedTag = carried ? ' · carried · price derived' : '';
  const opening = (fills || []).filter(f => f.side === trade.side).length;
  // T-4282: an open trade has at least its entry fill, so none read means the fills were not read (never "0 fills")
  const fillText = !journalOk ? 'fill count unavailable'
    : opening === 0 && !carried && trade.status === 'OPEN' ? 'fills not read'
      : `${opening} fill${opening === 1 ? '' : 's'}${carried ? ' today + carried' : ''}`;
  const avg = num(trade.avg_price), first = num(trade.anchor_entry);
  if (trade.status === 'OPEN') {
    if (avg !== null) add('avg', `YOUR OPEN AVG ${fixed(avg)} (${fillText})${carriedTag}`, avg, MINE_STYLES.avg);
    else notes.push('Open average unknown (fills and Kite disagree, or the carried price cannot be derived): not drawn.');
  } else {
    const entryAvg = num(trade.entry_price ?? trade.avg_price);
    if (entryAvg !== null) add('entry', `YOUR ENTRY AVG ${fixed(entryAvg)} (${fillText})${carriedTag}`, entryAvg, MINE_STYLES.avg);
    if (num(trade.exit_price) !== null) add('exit', `YOUR EXIT AVG ${fixed(trade.exit_price)}`, trade.exit_price, MINE_STYLES.exit);
  }
  if (first !== null && first !== avg) add('first', `YOUR FIRST ENTRY ${fixed(first)}${carriedTag}`, first, MINE_STYLES.first);
  else if (first === null) notes.push('First entry price not in your trade record: anchor not drawn.');
  // T-1311 (owner 22 Oct: "system should keep its own sl and mine for reference"): the rule's stop and targets are core's;
  // the broker GTT triggers and your own stop are YOUR. T-1529: ONE source, the Tracker's level_sources (every leg, open
  // or closed, carries it); without it the levels are UNAVAILABLE and nothing is drawn, never a guess from other fields.
  const src = trade.level_sources && typeof trade.level_sources === 'object' ? trade.level_sources : null;
  if (!src) {
    notes.push('Levels UNAVAILABLE (no level block in your trade record): stop and target lines not drawn.');
    return { lines, notes };
  }
  const mia = src.mia || {}, yours = src.yours || {};
  const owner = 'RULE';
  // T-2050: the line of the stop IN FORCE (level_sources.in_force: your plan > your GTT > core rule) says so; a core trail
  // that is not in force says that too, so no line reads as "the stop" by mistake.
  const force = src.in_force ? stopForce.stopInForce(trade) : null;
  const tag = (source, v) => (force && force.stop !== null && force.source === source && force.stop === v ? ' · IN FORCE' : '');
  const stopEntry = num(mia.initial_stop);
  if (stopEntry !== null) add('stopEntry', `${owner} STOP AT ENTRY ${fixed(stopEntry)}${tag('MIA_RULE', stopEntry)}`, stopEntry, MINE_STYLES.stopEntry);
  else notes.push('No stop recorded at entry in your trade record: not drawn.');
  const stopNow = num(mia.stop);
  if (stopNow !== null && stopNow !== stopEntry) {
    add('stopNow', force?.trail && force.trail.stop === stopNow ? `${force.trail.word.toUpperCase()} ${fixed(stopNow)} (not in force)`
      : `${owner} STOP NOW ${fixed(stopNow)}${mia.trailed ? ' (trailed)' : ''}${tag('MIA_RULE', stopNow)}`, stopNow, MINE_STYLES.stopNow);
  }
  else if (stopNow === null && trade.status === 'OPEN') notes.push('No current stop in your trade record: not drawn.');
  const own = num(yours.own_stop);
  if (own !== null) add('own', `YOUR OWN STOP ${fixed(own)} (your plan)${tag('USER_PLAN', own)}`, own, MINE_STYLES.ownStop);
  (Array.isArray(mia.targets) ? mia.targets : []).slice(0, 3).forEach((t, i) => add(`t${i}`, `${owner} T${i + 1} ${fixed(t)}`, t, MINE_STYLES.target));
  const gs = num(yours.gtt_stop), gt = num(yours.gtt_target);
  if (gs !== null) add('gttStop', `YOUR GTT STOP ${fixed(gs)}${tag('BROKER_GTT', gs)}`, gs, MINE_STYLES.ownStop);
  if (gt !== null) add('gttTarget', `YOUR GTT TARGET ${fixed(gt)}`, gt, { ...MINE_STYLES.target, lineStyle: 4 });
  return { lines, notes };
}

