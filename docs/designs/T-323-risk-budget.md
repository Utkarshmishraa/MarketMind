# T-323 capital-based risk budget (R-092): information first

Status: built as a DISPLAYED layer. Nothing is enforced (D-006). T-400 (8 Oct 2026, user: the rupee ceilings in
`core/config/risk.yaml` "were just for testing; get them off completely") removed the ceilings: the per-trade figure is
1R and the daily figure is the computed daily budget, nothing else. The user confirmed the risk percent (2 %, 6 Oct).
Current design: `docs/designs/T-400-risk-and-sizing.md`; where this file differs, T-400 wins.

## Definitions (industry standard, web-verified 5 Oct 2026; see docs/BOARD.md T-323)
- 1R = `risk_pct` x account equity (default 1 percent, allowed 0.5-2.0).
- Daily limit = `daily_limit_r` x 1R (default 3R).
- (T-400) No ceiling: the per-trade budget is 1R available = min(1R, daily budget left); used = realised net loss after
  charges + each open leg from its average entry to its current stop, charges included.
- lots that fit = min(by risk = 1R available / all-in loss per lot at the TECHNICAL stop incl. costs and slippage, by cash
  = Kite live cash / (premium + buy charges), by capital cap); UNAVAILABLE when any input is unknown (T-400 review M3).
  A lot that does not fit is `DOES_NOT_FIT`; the stop is never tightened (R-083).
- Required reward:risk = 1/p_lb - 1, where p_lb is the hit-rate lower bound (given directly, or the Wilson one-sided
  lower bound from the backtest gate cell's `t1_rate` and `n`). No hit rate = null; no fixed number is invented.
- Kelly = p_lb - (1 - p_lb)/RR, floored at 0 (negative edge = size zero); fractional Kelly shown beside it.

## API (read-only)
- `GET /api/orchestrator/risk-budget` -> equity (the capital base; null when unknown), equity_source, live_cash, capital,
  risk_pct, one_r, daily_limit_r, daily_budget_rupees, max_capital_per_trade_pct / _rupees, your_setting, recommended,
  unavailable, confirmed, notes (T-400: the `ceilings`, `effective_per_trade` and `effective_daily` keys are gone).
- `GET /api/orchestrator/risk-day` -> the daily budget block (budget, realised net, open risk, left, 1R available).
- `POST /api/orchestrator/risk-budget/size` with `{entry, stop, lot_size, lots?, target1?, kind?, t1_rate?, n?,
  hit_rate_lb?}` -> the per-idea `sizing` block (`risk_budget.idea_sizing` is the same function for in-process callers).

## Equity source
Superseded by T-400. The base is Kite start-of-day cash: `opening_balance` at the first successful read at or after the
09:00 pre-open, frozen for the day, read through Athena's read-only route GET /broker/kite/margins (loopback only; refused
from the LAN / phone; returns only opening_balance, live_balance, collateral, fetched_at, source). The Orchestrator still
never calls Kite. Until the live machine shows whether `opening_balance` includes pledged collateral, base =
opening_balance - collateral, labelled "KITE_MARGINS (collateral relation unverified)" (review M8). The optional
`risk_budget.equity.trading_capital_cap_rupees` (was `manual_rupees`, 300000) caps it: the lower wins. Margins not read
-> 1R UNAVAILABLE, never a typed fallback.

## Confirmation
`risk_budget.confirmed_by_user` is false until the user confirms the percent after seeing the computed 1R. Every output
carries the label "PROPOSED SIZING" and `enforced: false`.

## Not done
Wiring the per-idea `sizing` block into inbox payloads / monitor sizing and the UI (files owned by others); enforcement.

## Capital cap (user decision 6 Oct 2026)
`risk_budget.max_capital_per_trade_pct` = 4 (allowed 1-30; supersedes 15 and the earlier 20-30 remark) caps CAPITAL DEPLOYED (one-lot notional = entry x lot size) per trade. It is not a risk percent (that stays 0.5-2.0). `lots_that_fit` = min(by risk, by capital); `binding` = risk | cash | capital (T-400: no ceiling); when capital binds with 0 lots, DOES_NOT_FIT shows `one_lot_notional`. Display only.
