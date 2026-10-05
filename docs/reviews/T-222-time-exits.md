# T-222 — Time and session-end exits (F-05-3): options and recommendation

Status: **decision needed from the strategy owner (Orchestrator / risk).** Nothing implemented. Trade Tracker only
tracks setups and emits events, so it must not invent an exit rule on its own (AGENTS.md: do not silently tune trading
rules).

## What happens today (5 Oct 2026, `develop`)

- **Options** (`trade_tracker/lifecycle.py::transition`, `monitor.py::poll_once`): terminal states are TARGET_2_HIT,
  STOP_HIT, INVALIDATED and EXPIRED. EXPIRED is set only at `setup.expiry`, the contract expiry. An intraday setup that
  hits nothing by 15:30 IST stays ACTIVE overnight. After the close the Orchestrator quote route returns 503, so the
  setup goes to DATA_DEGRADED, and it resumes the next morning against a different session's prices.
- **Equity** (`equity_transition`): only TARGET_HIT and STOP_HIT. `CLOSED` is in the terminal set, but no code path
  sets it. An intraday idea (`EquityIdea.horizon`, e.g. `INTRADAY`) can stay ACTIVE for days.
- **`risk_day`** (`storage.py`) counts an option setup's loss only after a terminal event. A setup still open at the
  close adds to `trades_taken` but never to `daily_loss_*`, so the daily-loss check sees no loss for it.

## Options

| # | Rule | Pros | Cons |
|---|---|---|---|
| A | **Keep as is** (contract expiry only; equity never time-exits) | No change | Intraday results are not intraday: the P&L and win rate include overnight gaps; `risk_day` under-counts the open loss; the active lists grow |
| B | **Session-end exit for intraday setups.** The Orchestrator puts `exit_by` (an aware datetime, e.g. 15:15 IST for options and 15:20 IST for cash intraday, from `config/risk.yaml`) into the setup it hands off. The Tracker emits `TIME_EXIT` at `exit_by`, valued at the last VALID quote at or before `exit_by` that passed the staleness guard. If there is no such quote, the P&L is unknown and `risk_day` counts the close as a loss (as it already does). | Matches how the strategy is meant to be traded, and the Liquide-style intraday benchmark. The Tracker stays rule-free: it only obeys a time in the immutable setup. `risk_day` closes the day. | Needs a contract field (`market_contracts.trades`), an Orchestrator config value and a new terminal state shown in the inbox and UI. Setups accepted before the change have no `exit_by` and keep today's behaviour. |
| C | **Horizon-derived exit in the Tracker** (map `horizon` text such as INTRADAY / SWING_3D to a close time) | No contract change | Puts strategy knowledge (what a horizon means, which cut-off time) into the Tracker, against the service boundary. Free-text horizons are fragile. |
| D | **Max holding time** (e.g. N minutes after `triggered_at`) in addition to B | Catches setups that stall | Another tunable rule; it needs backtest evidence before use (replay_lab) |

## Recommendation

**Option B**, owned by the Orchestrator:

1. Add an optional `exit_by: datetime | None` to `TrackedSetup` and `EquityIdea`, set by the Orchestrator from
   configuration (`risk.yaml`: separate session-end times for options and for cash intraday). Never hardcode it.
2. The Tracker treats `exit_by` like `expiry`. When `now >= exit_by` it emits a terminal `TIME_EXIT` (options) or
   `CLOSED` with reason `TIME_EXIT` (equity), with `price_available` and the price of the last guarded quote. It never
   fabricates a price.
3. `risk_day` adds `TIME_EXIT` to its terminal set and uses `pnl_points` from that quote. If the P&L is unknown, the
   close counts as a loss (the existing conservative rule).
4. Before choosing the cut-off times, run a replay/backtest (replay_lab) to compare 15:15 with 15:25 on the recorded
   sessions. Record the result as evidence; do not tune it silently.
5. Swing or positional setups leave `exit_by` empty and keep the contract-expiry behaviour.

Owner: Claude A (Orchestrator / risk / contracts). Tracker work after the decision: about half a day, plus tests that
reuse `trade_tracker/tests/test_equity_lifecycle.py` and `orchestrator/tests/test_autonomous_tracker.py`.
