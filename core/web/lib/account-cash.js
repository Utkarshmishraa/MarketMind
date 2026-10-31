// T-2507 wave 1 (audit M14): the ONE reader of the Kite account's cash and start-of-day capital base, as the Orchestrator
// serves them (read-only Kite margins, T-400 / T-885: facts only, no personal sizing rule). It reads either body the pages
// load: the risk budget (GET /api/orchestrator/risk-budget: live_cash, capital {live_cash, live_cash_as_of, base,
// opening_balance, collateral, collateral_relation, as_of}, unavailable {live_cash, base}) or the risk-day account block
// (GET /api/orchestrator/risk-day account: live_cash, live_cash_as_of, opening_balance, unavailable). Pure; it formats
// nothing (pages word it with lib/ui-core/money.js). A missing figure is null with the server's reason, never 0.
// Was: settings/model.js liveCashLine / baseLine / frozenAt field picks, session/model.js riskRows, the Holdings page.

const num = v => (v === null || v === undefined || v === '' || typeof v === 'boolean' ? null : Number.isFinite(Number(v)) ? Number(v) : null);
const obj = v => (v && typeof v === 'object' && !Array.isArray(v) ? v : null);

/**
 * -> {read, cash, cashAsOf, cashReason, base, baseAsOf, baseReason, openingBalance, collateral, relation}
 *   read: false when no body was given (`cashReason` then says the read itself is missing).
 */
export function accountCash(body, {missing = 'not read'} = {}) {
  const b = obj(body);
  if (!b) {
    return {read: false, cash: null, cashAsOf: null, cashReason: missing, base: null, baseAsOf: null, baseReason: missing,
      openingBalance: null, collateral: null, relation: null};
  }
  const cap = obj(b.capital) || {};
  const un = b.unavailable;
  const why = key => (typeof un === 'string' ? un : obj(un)?.[key]) || 'not read';
  const cash = num(b.live_cash ?? cap.live_cash);
  const base = num(cap.base ?? b.equity);
  return {
    read: true,
    cash, cashAsOf: cap.live_cash_as_of || b.live_cash_as_of || null, cashReason: cash === null ? why('live_cash') : null,
    base, baseAsOf: cap.as_of || b.equity_as_of || null, baseReason: base === null ? why('base') : null,
    openingBalance: num(cap.opening_balance ?? b.opening_balance), collateral: num(cap.collateral ?? b.collateral),
    relation: cap.collateral_relation || b.collateral_relation || null,
  };
}
