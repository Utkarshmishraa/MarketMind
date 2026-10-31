"use strict";

// T-2155 (live 29 Oct 03:20, 776ac4f2: the Evening recap said "Biggest mover KPITTECH · 2.328 R" while every other R on
// the app had 2 decimals): THE text of an R-multiple on every page (Dashboard, Desk, Trades, Backtesting, Paper ledger).
// Two decimals, a true minus sign (U+2212) like the money formats, "+" on a gain when signed. Formatting only: the R
// values come from the services. CommonJS so the Desk's pure logic (lib/desk-logic) and the React pages share it.
const finite = v => (typeof v === 'number' && Number.isFinite(v)) || (typeof v === 'string' && v.trim() !== '' && Number.isFinite(Number(v)));

/** "+2.33 R" / "−0.50 R" / "0.00 R"; `signed: false` -> "2.33 R" (a size, e.g. risk in R); `unit: false` -> "+2.33". */
function rText(v, {unknown = 'R unknown', signed = true, unit = true} = {}) {
  if (!finite(v)) return unknown;
  const n = Math.abs(Number(v)) < 0.005 ? 0 : Number(v);   // never "−0.00"
  const sign = n < 0 ? '−' : signed && n > 0 ? '+' : '';
  return `${sign}${Math.abs(n).toFixed(2)}${unit ? ' R' : ''}`;
}

module.exports = {rText};
