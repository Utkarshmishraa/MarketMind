// Owner 12 Nov 2026 ("Trades page earlier had a box with target and stoploss layout, I want that back"): the open
// position's price ladder of the old Targets & stop card (before the 8 Nov rebuild: personal/plain.js priceLadder), fed
// from the open row the Trades view already sends (core/trades/view_parts.py open_row, view_file.file_facts): the stop,
// your entry, the price now and the targets, highest price first, each with the rupees from your entry for the whole
// position and for one lot (gross, before charges), the profit steps' net per lot after charges and the underlying level
// (modelled) on the rung they belong to, and the targets already reached with their time. A value the row does not have
// is a missing rung, never an invented number. Pure: no I/O, no clock; nothing here places or changes an order.

const isNum = v => typeof v === 'number' && Number.isFinite(v);
const TARGET_SLOTS = 3;   // the rule sets T1-T3; a slot it did not set keeps its place as a missing rung (the old ladder)

/** The lot size: the file's exchange lot, else quantity / lots. Null when neither is known. */
function lotOf(row) {
  const lot = row.file?.lot_size;
  if (isNum(lot) && lot > 0) return lot;
  return isNum(row.qty) && isNum(row.lots) && row.lots > 0 ? Math.abs(row.qty) / row.lots : null;
}

/**
 * The ladder of one open row: {side, rungs, underlying, underlyingLabel}. Rungs are highest price first (a short's
 * targets are below its entry, so the order is the same rule); the target slots the rule did not set sit beyond the set
 * ones (above them for a buy, below them for a short) and a missing stop, entry or price now sits at the stop's end.
 * Each rung: {key, kind: target | step | now | entry | stop, label, price, missing, reachedAt, rupees, perLot,
 * netPerLot, underlyingAt}.
 */
export function priceLadder(row = {}) {
  const sign = String(row.side || 'BUY').toUpperCase() === 'SELL' ? -1 : 1;
  const entry = isNum(row.entry) ? row.entry : null;
  const qty = isNum(row.qty) ? Math.abs(row.qty) : null;
  const lot = lotOf(row);
  const fromEntry = (p, units) => (entry == null || units == null ? null : Math.round(sign * (p - entry) * units * 100) / 100);
  // T-4256: a protection leg is judged by its pair's stop on the future: no target or profit step on the option's price
  const protection = row.stop_of === 'pair';
  const steps = !protection && Array.isArray(row.file?.profit_steps?.steps) ? row.file.profit_steps.steps.filter(s => isNum(s?.premium)) : [];
  const targets = (!protection && Array.isArray(row.file?.targets) ? row.file.targets : []).filter(t => isNum(t?.price) && isNum(t?.n));
  const lastMove = (Array.isArray(row.file?.stop_moves) ? row.file.stop_moves : []).at(-1) || null;

  const priced = [];
  const missing = {beyond: [], stopEnd: []};
  const stepFor = (n, p) => steps.find(s => s.label === `T${n}`) || steps.find(s => s.kind === 'TARGET' && Math.abs(s.premium - p) < 0.005);
  const used = new Set();
  for (const t of targets) {
    const s = stepFor(t.n, t.price);
    if (s) used.add(s);
    priced.push({key: `t${t.n}`, kind: 'target', label: `Target ${t.n}`, price: t.price, reachedAt: t.hit_at || null, step: s || null});
  }
  for (let n = protection ? 0 : TARGET_SLOTS; n >= 1; n -= 1) {
    if (!targets.some(t => t.n === n)) missing.beyond.push({key: `t${n}`, kind: 'target', label: `Target ${n}`, note: `No target ${n} set`});
  }
  for (const s of steps) {
    if (used.has(s) || /^T\d+$/.test(String(s.label || ''))) continue;
    priced.push({key: `step-${s.label}`, kind: 'step', label: s.label, price: s.premium, step: s});
  }
  const nowPrice = row.now?.price;
  if (isNum(nowPrice)) priced.push({key: 'now', kind: 'now', label: 'Now', price: nowPrice});
  else missing.stopEnd.push({key: 'now', kind: 'now', label: 'Now', note: 'No price read yet'});
  if (entry != null) priced.push({key: 'entry', kind: 'entry', label: 'Entry', price: entry});
  else missing.stopEnd.push({key: 'entry', kind: 'entry', label: 'Entry', note: 'Your average price is not known'});
  // owner 12 Nov 2026: a hedge's protection leg carries the pair's stop, a price of the protected future, never of this
  // option: it gets no rung (it read +15.8 lakh at 24,810 on a 372 put), only a line saying where the stop is
  if (protection) missing.stopEnd.push({key: 'stop', kind: 'stop', label: 'Pair stop', onFuture: isNum(row.stop) ? row.stop : null,
    note: `${isNum(row.stop) ? row.stop.toFixed(2) : 'Not known'} on the protected future, not on this option`});
  else if (isNum(row.stop)) priced.push({key: 'stop', kind: 'stop', label: 'Stop', price: row.stop, moved: lastMove});
  else missing.stopEnd.push({key: 'stop', kind: 'stop', label: 'Stop', note: 'No stop is set'});

  priced.sort((a, b) => b.price - a.price);
  // UI spec TO8 (16 Nov: Target 2 and the Stop both at 125.25 on two rows): levels at the same price are one rung,
  // named together, the stop first ("Stop = Target 2")
  const KIND_RANK = {stop: 0, target: 1, entry: 2, now: 3, step: 4};
  for (let i = priced.length - 1; i > 0; i -= 1) {
    const a = priced[i - 1], b = priced[i];
    if (Math.abs(a.price - b.price) >= 0.005 || a.kind === 'step' || b.kind === 'step') continue;
    const [first, second] = (KIND_RANK[a.kind] ?? 9) <= (KIND_RANK[b.kind] ?? 9) ? [a, b] : [b, a];
    priced.splice(i - 1, 2, {...first, key: `${first.key}-${second.key}`, label: `${first.label} = ${second.label}`,
      reachedAt: first.reachedAt || second.reachedAt || null, step: first.step || second.step || null, moved: first.moved || second.moved});
  }
  const asRung = r => ({...r, missing: false, reachedAt: r.reachedAt || null,
    rupees: r.kind === 'entry' ? null : fromEntry(r.price, qty),
    perLot: r.kind === 'entry' ? null : fromEntry(r.price, lot),
    netPerLot: isNum(r.step?.net_per_lot) ? r.step.net_per_lot : null,
    underlyingAt: isNum(r.step?.underlying_approx) ? r.step.underlying_approx : null});
  const blank = r => ({...r, missing: true, price: null, reachedAt: null, rupees: null, perLot: null, netPerLot: null, underlyingAt: null});
  const rungs = priced.map(asRung).map(({step, ...r}) => r);
  const beyond = missing.beyond.map(blank), stopEnd = missing.stopEnd.map(blank);
  const ordered = sign > 0 ? [...beyond, ...rungs, ...stopEnd] : [...stopEnd, ...rungs, ...beyond.reverse()];
  const hasUnder = ordered.some(r => r.underlyingAt != null);
  return {side: sign > 0 ? 'BUY' : 'SELL', rungs: ordered, lot,
    underlying: hasUnder ? (row.underlying || 'Underlying') : null,
    underlyingLabel: hasUnder ? (row.file?.profit_steps?.underlying_label || null) : null};
}

// the R-now bar's scale: from a full loss to the stop at entry (-1 R) to three times it (+3 R)
export const R_GAUGE = Object.freeze({min: -1, max: 3});

/** Trade R now as a bar: {value, fill (0-100, clamped), zero (where 0 R sits), tone}; null when R is not known. */
export function rGauge(r) {
  if (!isNum(r)) return null;
  const span = R_GAUGE.max - R_GAUGE.min;
  const gaugeAt = v => Math.round(((Math.min(R_GAUGE.max, Math.max(R_GAUGE.min, v)) - R_GAUGE.min) / span) * 1000) / 10;
  return {value: r, fill: gaugeAt(r), zero: gaugeAt(0), tone: r > 0 ? 'up' : r < 0 ? 'down' : undefined};
}
