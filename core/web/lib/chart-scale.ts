// T-1534 / T-1535: the one axis helper for the app's hand-drawn (HTML/CSS) charts: round tick steps (1, 2, 2.5, 5 x 10^k),
// an axis that covers the data with 2-4 round ticks, a linear quantile, and a position on the axis in percent. Pure; the
// Options charts (components/market-insight/Questions.jsx) and the Backtest expectancy chart use it.

export type Axis = {lo: number; hi: number; step: number; ticks: number[]};

/** The round step (1, 2, 2.5 or 5 x 10^k) at or above `raw`. */
export function niceStep(raw: number): number {
  if (!(raw > 0) || !Number.isFinite(raw)) return 1;
  const p = 10 ** Math.floor(Math.log10(raw));
  // 10 x p is always at or above raw (p is the power of ten at or below it), so the find always answers
  return [1, 2, 2.5, 5, 10].map(m => m * p).find(s => s >= raw - 1e-12 * p) ?? 10 * p;
}

/**
 * An axis over [lo, hi] with about `ticks` round ticks (two intervals for 3). `zero: true` keeps 0 inside the axis
 * (bars from a zero line). `fill` (0..1): when round steps leave the data on less than that share of the axis, one more
 * tick (up to three more) is tried, so the marks are never squashed into a corner. Returns {lo, hi, step, ticks}; lo / hi
 * are the outer ticks.
 */
export function niceAxis(lo: number, hi: number, {ticks = 3, zero = false, fill = 0}: {ticks?: number; zero?: boolean; fill?: number} = {}): Axis {
  let axis = roundAxis(lo, hi, ticks, zero);
  const span = zero ? Math.max(lo, hi, 0) - Math.min(lo, hi, 0) : Math.abs(hi - lo);
  for (let n = ticks + 1; n <= ticks + 3 && span && span / (axis.hi - axis.lo) < fill; n += 1) axis = roundAxis(lo, hi, n, zero);
  return axis;
}

function roundAxis(lo: number, hi: number, ticks: number, zero: boolean): Axis {
  let a = Math.min(lo, hi), b = Math.max(lo, hi);
  if (zero) { a = Math.min(a, 0); b = Math.max(b, 0); }
  if (!Number.isFinite(a) || !Number.isFinite(b)) return {lo: 0, hi: 1, step: 1, ticks: [0, 1]};
  if (a === b) { const pad = Math.abs(a) * 0.1 || 1; a -= pad; b += pad; }
  const step = niceStep((b - a) / Math.max(1, ticks - 1));
  const first = Math.floor(a / step + 1e-9) * step;
  const last = Math.ceil(b / step - 1e-9) * step;
  const list: number[] = [];
  for (let v = first; v <= last + step / 2; v += step) list.push(Math.round(v / step) * step);
  return {lo: first, hi: last, step, ticks: list};
}

/** Linear-interpolated quantile (q in 0..1) of the finite numbers in `values`; null when there are none. */
export function quantile(values: ReadonlyArray<unknown>, q: number): number | null {
  const v = values.filter((x): x is number => Number.isFinite(x)).sort((x, y) => x - y);
  if (!v.length) return null;
  const at = (v.length - 1) * Math.min(1, Math.max(0, q));
  const i = Math.floor(at);
  return v[i] + (v[Math.min(i + 1, v.length - 1)] - v[i]) * (at - i);
}

/** Where `v` sits on [lo, hi], in percent (0..100, clamped). */
export const axisPct = (v: number, lo: number, hi: number): number =>
  (hi === lo ? 50 : Math.min(100, Math.max(0, ((v - lo) / (hi - lo)) * 100)));

/** Where labels sit so none overlaps another: `items` [{id, y}] (the pixel height of what each names), labels `gap` px apart at least, kept inside
 *  [min, max]. Pushed apart from the top down, pulled back up from the bottom past `max`; same order out as in. Pure. */
export function spreadLabels(items: {id: string; y: number}[], {gap, min = 0, max = Infinity}: {gap: number; min?: number; max?: number}): {id: string; y: number}[] {
  const order = items.map((it, i) => ({...it, i})).sort((a, b) => a.y - b.y || a.i - b.i);
  order.forEach((it, k) => { it.y = Math.max(it.y, k ? order[k - 1].y + gap : min); });
  for (let k = order.length - 1; k >= 0; k--) order[k].y = Math.min(order[k].y, k === order.length - 1 ? max : order[k + 1].y - gap);
  return order.sort((a, b) => a.i - b.i).map(({id, y}) => ({id, y}));
}
