// T-1397 (T-1394 sections 3.2 and 5, owner point 2): the ONE money format of the layout for web and Desk. Pure ES module
// (no DOM, no fetch, no imports; the Desk loads it as /ui-core/money.js, wired in B3). Formatting only: the amounts come
// from the services, nothing here computes a P&L.
//   kpiMoney:      KPI values, rupee sign, compact so the value fits the KPI text budget: "₹42,264", "−₹2,161",
//                  "+₹4,821" (sign: true), "₹12.4 L" from 1 lakh, "₹1.25 Cr" from 1 crore.
//   kpiQty:      the same compact count without the rupee sign (contracts, shares): "79.8 L".
//   sentenceMoney: inside sentences, the rupee sign and the full whole-rupee amount: "₹42,264", "−₹625", "+₹750".
//   T-2383 (owner 30 Oct 07:08): money is the rupee sign everywhere, never "Rs" (this was the app's one "Rs" copy).
// A loss uses the true minus sign U+2212 like the Desk (desk-format.js). Not a number -> "—" (the caller says why).

export const MINUS = '−';
export const NO_VALUE = '—';
const WHOLE = new Intl.NumberFormat('en-IN', {maximumFractionDigits: 0});
const LAKH = 1e5;
const CRORE = 1e7;

const isNum = v => typeof v === 'number' && Number.isFinite(v);
const signOf = (v, sign) => (v < 0 ? MINUS : sign && v > 0 ? '+' : '');
// 2 decimals below 10 units, 1 below 100, none above; trailing zeros dropped ("₹1.5 L", "₹12.4 L", "₹250 Cr")
const short = x => {
  const digits = x < 10 ? 2 : x < 100 ? 1 : 0;
  return String(Number(x.toFixed(digits)));
};

// the compact magnitude both KPI formats share: "42,264", "12.4 L", "1.25 Cr"
function compact(a) {
  const rounded = Math.round(a);
  const lakhs = short(a / LAKH);   // "99.99 L" rounds to "100": show it in crore instead
  return rounded >= CRORE || Number(lakhs) >= 100 ? `${short(a / CRORE)} Cr`
    : rounded >= LAKH ? `${lakhs} L` : WHOLE.format(rounded);
}

export function kpiMoney(value, {sign = false} = {}) {
  if (!isNum(value)) return NO_VALUE;
  return Math.round(Math.abs(value)) === 0 ? '₹0' : `${signOf(value, sign)}₹${compact(Math.abs(value))}`;
}

/** T-1533: a KPI count (contracts, shares) compact like kpiMoney, no rupee sign: "79.8 L" for 79,78,230. */
export function kpiQty(value, {sign = false} = {}) {
  if (!isNum(value)) return NO_VALUE;
  return Math.round(Math.abs(value)) === 0 ? '0' : `${signOf(value, sign)}${compact(Math.abs(value))}`;
}

export function sentenceMoney(value, {sign = false} = {}) {
  if (!isNum(value)) return NO_VALUE;
  const rounded = Math.round(Math.abs(value));
  return rounded === 0 ? '₹0' : `${signOf(value, sign)}₹${WHOLE.format(rounded)}`;
}

// T-2507 wave 1 (audit M5): the number formats every page used to copy. Indian grouping, a fixed number of decimals,
// rounding half up and binary-safe (262.725 -> 262.73, where toFixed / Intl give 262.72 because 262.725 is stored as
// 262.72499...), the true minus sign U+2212 and "—" for a value that is not a number.
const NF = new Map();
const nf = digits => {
  let f = NF.get(digits);
  if (!f) { f = new Intl.NumberFormat('en-IN', {minimumFractionDigits: digits, maximumFractionDigits: digits}); NF.set(digits, f); }
  return f;
};
/** `value` rounded half up to `digits` decimals, binary-safe; NaN for a value that is not a number. */
export function roundHalfUp(value, digits = 2) {
  const x = typeof value === 'string' && value.trim() !== '' ? Number(value) : value;   // a served numeric string counts
  if (!isNum(x)) return NaN;
  const k = 10 ** digits;
  return Math.round((x + Math.sign(x) * 1e-9) * k) / k;
}
/** "23,240.80" (a price, a level, a ratio): no sign for a loss either, the caller says what it is. */
export function fixed(value, digits = 2) {
  const r = roundHalfUp(value, digits);
  return Number.isNaN(r) ? NO_VALUE : `${r < 0 ? MINUS : ''}${nf(digits).format(Math.abs(r))}`;
}
/** "+1,234.50", "−3.20", "0.00" (zero has no sign), with an optional unit ("+0.85 R", "−0.42%"). */
export function signedNumber(value, digits = 2, unit = '') {
  const r = roundHalfUp(value, digits);
  if (Number.isNaN(r)) return NO_VALUE;
  return `${r > 0 ? '+' : r < 0 ? MINUS : ''}${nf(digits).format(Math.abs(r))}${unit}`;
}
/** A price move in percent with its direction glyph: "▲ +0.42%", "▼ −1.10%", "0.00%" (index cards, the gap). */
export function moveText(value, digits = 2) {
  const r = roundHalfUp(value, digits);
  if (Number.isNaN(r)) return NO_VALUE;
  return `${r > 0 ? '▲ +' : r < 0 ? `▼ ${MINUS}` : ''}${nf(digits).format(Math.abs(r))}%`;
}
/** A share (0.52) as a whole percent "52%" (or with `digits` decimals); `missing` ("—" by default) when not a number. */
export function percentOf(share, digits = 0, missing = NO_VALUE) {
  return isNum(share) ? `${fixed(share * 100, digits)}%` : missing;
}
/** Rupees with paise in a sentence: "₹1,234.50", "−₹625.00" (`sign: true` adds "+" to a gain). */
export function exactMoney(value, {sign = false, digits = 2} = {}) {
  const r = roundHalfUp(value, digits);
  if (Number.isNaN(r)) return NO_VALUE;
  return `${signOf(r, sign)}₹${nf(digits).format(Math.abs(r))}`;
}
