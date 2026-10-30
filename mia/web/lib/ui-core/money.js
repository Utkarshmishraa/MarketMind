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
