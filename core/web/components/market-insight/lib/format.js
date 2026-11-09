// T-387: number formatting for the Market Insight page (T-2507: rupees, signed and fixed numbers are lib/ui-core/money.js). A missing value is always a dash, never 0 (the original UI
// printed made-up defaults such as PCR 1.0 or conviction 50 when a field was missing; this page does not).
import {istClock} from '@/lib/ist-format';
import {plainLabel} from '@/lib/plain-words';

export const DASH = '—';

export const isNum = v => typeof v === 'number' && Number.isFinite(v);

/** Indian-grouped price, e.g. 23,240.8. */
export function price(v, digits = 2) {
  if (!isNum(v)) return DASH;
  return v.toLocaleString('en-IN', { minimumFractionDigits: Math.min(1, digits), maximumFractionDigits: digits });
}

/** Lakh / crore units like the original (OI is in UNITS: contracts x lot size, D-011). */
export function lakhs(v, { sign = false } = {}) {
  if (!isNum(v)) return DASH;
  const s = sign ? (v > 0 ? '+' : v < 0 ? '-' : '') : (v < 0 ? '-' : '');
  const a = Math.abs(v);
  if (a >= 1e7) return `${s}${(a / 1e7).toFixed(2)} Cr`;
  if (a >= 1e5) return `${s}${(a / 1e5).toFixed(2)} L`;
  if (a >= 1e3) return `${s}${(a / 1e3).toFixed(2)} K`;
  return `${s}${a.toFixed(0)}`;
}

/** Strike as the original printed it: integer when whole. */
export const strike = v => (isNum(v) ? (Number.isInteger(v) ? String(v) : String(Math.round(v * 100) / 100)) : DASH);

/** OI change % against the start OI (oi - change), as the original chain table computed it; dash when unknown. */
export function oiChangePct(oi, change) {
  if (!isNum(oi) || !isNum(change)) return null;
  const base = oi - change;
  if (base > 0) return Math.round((change / base) * 100);
  return null;
}

/** A backend enum in words (LONG_BUILDUP -> "Long buildup"): no code on screen (T-3268). */
export const enumLabel = v => (v ? plainLabel(String(v)) : DASH);

export const clamp = (v, lo, hi) => Math.min(hi, Math.max(lo, v));

/** IST clock time of an ISO stamp, e.g. 14:05:09; dash when absent. */
export function istTime(iso) {
  if (!iso) return DASH;
  return istClock(iso, true) || DASH;
}
