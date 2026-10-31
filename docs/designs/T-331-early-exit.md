# T-331 Early-exit warning (R-096)

User, 6 Oct 2026: the system should avoid hitting stop-loss scenarios and alert the user to exit BEFORE if a signal appears.

**What it is.** For an open position (and an activated idea) `core/orchestrator/ideas/early_exit.py` evaluates six standard
adverse-move causes on closed 5-minute bars while the price is still above the stop: (1) underlying closes beyond the
idea's invalidation level, (2) a bar closes back through VWAP / 20-EMA against the trade after entry, (3) two adverse bars
with widening range on above-average volume, (4) NIFTY was with the trade at entry and closes two bars against its VWAP,
(5) the last-exit time is near, (6) price within X of the stop AND adverse closes (merged with the Tracker's STOP_NEAR).
`evaluate(position_or_idea, bars, context)` is pure and returns causes with id, severity, reason, evidence numbers and R lost.

**What it is not.** It never moves, tightens or replaces the stop (R-083), never orders, approves or forwards anything.
The rule stop stays the exit level; the line reads "Consider exiting before the stop: <reason>". Thresholds are the
UNCALIBRATED defaults of `core/config/early_exit.yaml` (registered in the settings registry); the replay study
(`replay_lab/tools/early_exit_study.py`, `docs/reviews/2026-10/14-early-exit-study.md`) reports hit and false-alarm rates and
tunes nothing.

**Once per cause.** Table `early_exit_warnings` (orchestrator DB, `CREATE IF NOT EXISTS`, primary key position + cause, never
deleted). First firing files one ALERT_ONLY inbox row (category PERSONAL_TRADE, event `EARLY_EXIT_WARNING`, position_id), which
alert_budget tiers as ACTION (config/alerts.yaml) and groups by symbol + type inside the grouping window; no sound.
A cause 6 that fires after the Tracker already raised STOP_NEAR is recorded (`merged_with_stop_near`) without a second alert.
Inside the opening quiet window (risk.yaml) a warning is held unless the stop is within `opening_quiet.stop_within_pct_of_risk`.

**Payload.** `/api/orchestrator/monitor` `active[i].early_exit = {active, history, enabled, not_evaluated, uncalibrated}`
(additive). `active` = causes true now; `history` = every cause that has fired for the position. A cause without data is listed
in `not_evaluated` with the reason (no bars, no level), never reported as "all clear". Invalid config -> `enabled:false` + error.
Dashboard: `ideas-view.js` shows the first active reason on the position row, in the detail and in the chart panel (textContent).

**Wiring still needed (shared files, not part of T-331's ownership).** Bars come from a registered read-only source:
`early_exit.set_bars_source(early_exit.cache_bars_source(service.cache, underlying_token))` once at start-up (e.g. in
`ideas/router.build_router`), where `underlying_token(symbol)` resolves a name from the instrument catalogue. Without it
the bar-based causes report `not_evaluated: no bar source wired`; the time-stop cause and the structure still work.
The cache holds only what the idea passes already fetched; the monitor never calls Kite. Paper ideas that are not linked to a
position are covered by `evaluate` and the study but have no monitor row to display on.
