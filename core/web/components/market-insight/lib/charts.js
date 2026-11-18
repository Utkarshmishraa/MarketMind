// T-1534 (dataviz review 23 Oct, section 3): the Options charts' pure models, so what each chart draws is unit-tested.
// - IV smile: drawn over the ATM ±10 strikes; the y-axis covers that window's model IV, except values beyond a 3 x IQR
//   fence (a deep-ITM quote of 61 % next to a 10-21 % smile), which sit on the edge as a caret with the value in the title.
//   Three round y ticks, three x labels (low strike, ATM, high strike).
// - Change in OI: build-up classes as plain words, "adding" (long or short build-up: OI up) and "cutting" (short covering
//   or long unwinding: OI down), instead of a glyph code.
import { niceAxis, quantile, axisPct } from '@/lib/chart-scale';

export const SMILE_RANGE = 10;   // strikes either side of ATM, the same window as the OI ladder
const FENCE_IQR = 3;              // Tukey's "far out" fence: only a real outlier is clipped, never a smile wing

const iv = leg => (Number.isFinite(leg?.impliedVolatility) ? leg.impliedVolatility : null);

/** What the IV smile draws, or {empty} when the chain has no model IV. */
/** T-2858 (live 5 Nov 09:05: the 'Volatility by strike' card showed a contract and a premium, no smile and no reason):
 *  the card's volatility fact. `waiting` = the shared before-the-open line (lib/ui-core/empty-words.ts beforeOpenLine, the
 *  open from the session answer) or ''. -> {value, sub}: the nearest strike's model volatility, or why there is none and
 *  when it fills. */
export function ivCardFact(chain, waiting = '') {
  if (!chain) return { value: '—', sub: 'Reading the option chain…' };
  const m = ivSmileModel(chain);
  if (!m.empty && m.atmIv !== null) return { value: `${m.atmIv.toFixed(1)}%`, sub: `at the nearest strike · ${m.points.length} strikes drawn in the details` };
  if (!m.empty) return { value: '—', sub: `the nearest strike has no volatility; ${m.points.length} strikes drawn in the details` };
  return { value: '—', sub: waiting
    ? `No volatility before the open: it is worked out from traded option prices. ${waiting}`
    : 'No volatility in the loaded option chain: it fills when the chain has traded option prices' };
}

export function ivSmileModel(chain) {
  const all = (chain?.strikes || []).filter(r => Number.isFinite(r?.strikePrice)).sort((a, b) => a.strikePrice - b.strikePrice);
  const i = all.findIndex(r => r.strikePrice === chain?.atm_strike);
  const rows = i < 0 ? all : all.slice(Math.max(0, i - SMILE_RANGE), i + SMILE_RANGE + 1);
  const vals = rows.flatMap(r => [iv(r.CE), iv(r.PE)]).filter(v => v !== null);
  if (!vals.length) return { empty: true };
  const q1 = quantile(vals, 0.25), q3 = quantile(vals, 0.75), spread = q3 - q1;
  const fenceLo = q1 - FENCE_IQR * spread, fenceHi = q3 + FENCE_IQR * spread;
  const inside = vals.filter(v => v >= fenceLo && v <= fenceHi);
  const axis = niceAxis(Math.min(...inside), Math.max(...inside), { ticks: 3, fill: 0.6 });
  const point = v => {
    if (v === null) return null;
    const clip = v > axis.hi ? 'top' : v < axis.lo ? 'bottom' : null;
    return { v, clip, y: axisPct(v, axis.lo, axis.hi) };
  };
  const atm = all[i] || null;
  const outside = all.filter(r => !rows.includes(r));
  const outsideMax = outside.flatMap(r => [iv(r.CE), iv(r.PE)].filter(v => v !== null).map(v => ({ v, strike: r.strikePrice })))
    .sort((a, b) => b.v - a.v)[0] || null;
  const n = rows.length;
  const labelAt = j => ({ strike: rows[j].strikePrice, x: ((j + 0.5) / n) * 100, atm: rows[j].strikePrice === chain?.atm_strike });
  const xLabels = [0, i < 0 ? Math.floor((n - 1) / 2) : rows.indexOf(atm), n - 1].filter((j, k, a) => j >= 0 && a.indexOf(j) === k).map(labelAt);
  return {
    empty: false, axis, xLabels,
    points: rows.map(r => ({ strike: r.strikePrice, atm: r.strikePrice === chain?.atm_strike, ce: point(iv(r.CE)), pe: point(iv(r.PE)) })),
    atmIv: atm ? iv(atm.CE) ?? iv(atm.PE) : null,
    lo: Math.min(...vals), hi: Math.max(...vals),
    clipped: vals.length - inside.length,
    outside: outside.length, outsideMax,
  };
}

const ADDING = ['LONG_BUILDUP', 'SHORT_BUILDUP'];
const CUTTING = ['SHORT_COVERING', 'LONG_UNWINDING'];

/** One side's build-up counts ({class: [strikes]}) as adding / cutting / unclassified counts. */
export function addCut(side) {
  const n = keys => keys.reduce((s, k) => s + (side?.[k]?.length || 0), 0);
  return { adding: n(ADDING), cutting: n(CUTTING), unclassified: side?.UNCLASSIFIED?.length || 0 };
}

/** "4 adding, 1 cutting" ("other" = unclassified; zero counts left out; "none" when the side has no class). */
export function addCutWords(side) {
  const c = addCut(side);
  const parts = [c.adding ? `${c.adding} adding` : '', c.cutting ? `${c.cutting} cutting` : '', c.unclassified ? `${c.unclassified} other` : ''].filter(Boolean);
  return parts.join(', ') || 'none';
}

/** Where a change-in-OI bar sits in its side's track (the zero line in the middle): added grows away from the strike
 * column, cut grows toward it. Returns the CSS box ({left|right, width} in %) and the direction word. */
export function doiBar(v, max, side) {
  if (!Number.isFinite(v) || v === 0 || !(max > 0)) return null;
  const width = `${(Math.abs(v) / max) * 50}%`;
  const added = v > 0;
  // the CE track is left of the strike: away = to the left; the PE track is right of it: away = to the right
  const towardLeft = side === 'CE' ? added : !added;
  return { dir: added ? 'added' : 'cut', style: towardLeft ? { right: '50%', width } : { left: '50%', width } };
}
