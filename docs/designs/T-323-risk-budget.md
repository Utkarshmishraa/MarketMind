# T-323 capital-based risk budget (R-092): information first

Status: built as a DISPLAYED layer. Nothing is enforced; the risk gate still decides on the rupee ceilings in
`mia/config/risk.yaml` (1,500 per trade, 2,500 per day). The user has not yet confirmed the risk percent.

## Definitions (industry standard, web-verified 5 Oct 2026; see docs/BOARD.md T-323)
- 1R = `risk_pct` x account equity (default 1 percent, allowed 0.5-2.0).
- Daily limit = `daily_limit_r` x 1R (default 3R).
- Effective per-trade and daily budgets = the LOWER of the calculated value and the risk.yaml ceiling.
- lots that fit = floor(effective per-trade budget / (loss per lot at the TECHNICAL stop + round-trip costs + slippage)).
  A lot that does not fit is `DOES_NOT_FIT`; the stop is never tightened (R-083).
- Required reward:risk = 1/p_lb - 1, where p_lb is the hit-rate lower bound (given directly, or the Wilson one-sided
  lower bound from the backtest gate cell's `t1_rate` and `n`). No hit rate = null; no fixed number is invented.
- Kelly = p_lb - (1 - p_lb)/RR, floored at 0 (negative edge = size zero); fractional Kelly shown beside it.

## API (read-only)
- `GET /api/orchestrator/risk-budget` -> equity (null when unknown), equity_source (MANUAL | FUNDS_ENDPOINT | UNKNOWN),
  risk_pct, one_r, daily_limit_r, daily_limit_rupees, ceilings, effective_per_trade, effective_daily, confirmed, notes.
- `POST /api/orchestrator/risk-budget/size` with `{entry, stop, lot_size, lots?, target1?, kind?, t1_rate?, n?,
  hit_rate_lb?}` -> the per-idea `sizing` block (`risk_budget.idea_sizing` is the same function for in-process callers).

## Equity source
No Orchestrator or Athena route exposes Kite funds today (Athena defines a FundsDTO but no route; the Orchestrator never
reads margins). The Orchestrator does not call Kite. Equity is therefore `risk_budget.equity.manual_rupees` (typed by the
user) or an optional loopback `source_url` returning `equity` | `net` | `availableCash + utilizedMargin`; otherwise null.
Adding a read-only Athena funds route is a follow-up (Athena lane).

## Confirmation
`risk_budget.confirmed_by_user` is false until the user confirms the percent after seeing the computed 1R. Every output
carries the label "PROPOSED SIZING" and `enforced: false`.

## Not done
Wiring the per-idea `sizing` block into inbox payloads / monitor sizing and the UI (files owned by others); enforcement.

## Capital cap (user decision 6 Oct 2026)
`risk_budget.max_capital_per_trade_pct` = 4 (allowed 1-30; supersedes 15 and the earlier 20-30 remark) caps CAPITAL DEPLOYED (one-lot notional = entry x lot size) per trade. It is not a risk percent (that stays 0.5-2.0). `lots_that_fit` = min(by risk, by capital); `binding` = risk | capital | ceiling; when capital binds with 0 lots, DOES_NOT_FIT shows `one_lot_notional`. Display only.
