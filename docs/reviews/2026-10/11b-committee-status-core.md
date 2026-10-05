# 11b - Test committee 5 Oct: status of every finding, areas 1, 2, 3 and 5

Checked against the tree on branch `product-review-2026-10` on 5 Oct 2026 (evening, before the 6 Oct open). Source files:
`evidence/testing/2026-10-05/01-platform.md`, `02-market-data.md`, `03-decision-pipeline.md`, `05-trade-tracker.md`.
Status values: FIXED (earlier commit), FIXED NOW (this batch, uncommitted), OPEN (decision or later), NOT A CODE DEFECT
(operational), WON'T FIX (reason given). Nothing was committed, deployed, restarted or logged in to Kite.

## Area 1 - platform and self-healing

| Finding | Status | Evidence | Test |
|---|---|---|---|
| F-01-01 nightly batch failed, ban list stale, no watchdog alert | FIXED | T-216 (30b6224): `orchestrator/batch_health.py`, watchdog `batch-failed` advisory in `scripts/watchdog.sh`, retry timer, manual paste panel | `orchestrator/tests/test_batch_health.py`, `test_ban_list_reliability.py` |
| F-01-02 two recorders at 08:50 | FIXED NOW (code); the one-off timer was already stopped (C2) | `replay_lab/tools/live_session_recorder.py`: `acquire_single_instance` (non-blocking flock beside the day's log; a second recorder exits with a message) | `orchestrator/tests/test_committee_status_core.py::test_second_recorder_cannot_take_the_same_day` |
| F-01-03 Orchestrator ignores SIGTERM, SIGKILL after 20 s | FIXED | T-223: `orchestrator/shutdown.py`, `--timeout-graceful-shutdown 3` in the unit | `orchestrator/tests/test_shutdown.py` |
| F-01-04 Repair runs `wsl --update` in market hours | FIXED | T-223 / T-255: `scripts/Repair-MarketMind.ps1` lines 75-78 skip it while FROZEN | none (no PowerShell harness) |
| F-01-05 `localhost` takes 21 s from Windows | FIXED | T-223: `Update-MarketMind.ps1` uses 127.0.0.1 | none |
| F-01-06 `restart` sets no maintenance flag and the watchdog sees `deactivating`; recorder `Restart=no` and unwatched | FIXED NOW | `scripts/marketmind.sh` restart writes and clears the maintenance flag; `scripts/watchdog.sh` treats `deactivating` like `activating`; `mia/deploy/systemd/mia-recorder.service.in` has `Restart=on-failure`, 15 s, 5 per 10 min (a clean exit at 15:35 is status 0 and is not restarted; the recorder re-reads its log so nothing is written twice) | `tests/ops/test_committee_status_core_ops.py` |
| F-01-07 `systemctl list-unit-files X` exits 0 for a missing unit | FIXED NOW | `Start-MarketMind.ps1` installed check, `watchdog.sh` and `watch-stack.sh` use `systemctl cat` | `tests/ops/test_committee_status_core_ops.py` |
| F-01-08 compare output lands in the deployed tree | WON'T FIX | Untracked files are ignored by `preclean-deployed.sh` (`--untracked-files=no`) and by `mia update`; `evidence/insight-reference/` is the path the study reads | none |
| F-01-09 Update window 09:00-15:35 | FIXED | T-255: one freeze window 08:30-15:45 in `deploy/ops.conf`, used by Update and Repair | `tests/ops/test_policy_and_go_no_go.py` |
| F-01-10 status/health omit the Insight services | FIXED NOW | `marketmind.sh` status lists `mia-insight` and `mia-insight-reference`; health probes :8004 and :4173 as advisory (WARN, never FAIL) | `tests/ops/test_committee_status_core_ops.py` |
| Drills D-01..D-06 (kill, stop, freeze, restart budget, WSL reboot, clean clone) | NOT A CODE DEFECT | Deferred to after the close; `scripts/fault-drill.sh` (T-255) exists | `tests/ops/test_fault_drill.py` |
| Restart budgets, journald and disk checks | FIXED | Budget 3 per hour with back-off in `watchdog.sh` and `deploy/ops.conf`; journald limits from `config/logging.yaml` (T-251); low-disk advisory at 3 GB and go/no-go disk thresholds | `tests/ops/test_watchdog_lib.sh`, `test_logs_retention.py` |

## Area 2 - market data and broker

| Finding | Status | Evidence | Test |
|---|---|---|---|
| F1 Kite token expired 06:25 | NOT A CODE DEFECT | Operational (C1). Its follow-up is F1b | none |
| F1b warn on a login before 06:00 IST | FIXED NOW | `kite_auth_service.early_login_warning`; the token exchange result carries `warning` | `athena/app/ai/tests/test_kite_token_unreachable.py::test_login_before_the_06_00_reset_gets_a_warning` |
| F2 duplicate recorder | FIXED NOW | see F-01-02 | see F-01-02 |
| F3 /health healthy while Kite expired | FIXED | `orchestrator/api.py` health: `zerodha` connected / expired / unverified, `insight` via :8004, `insight_reference` separate | `test_health_kite_indices.py` |
| F4 auth failure shown as "market closed, not an outage" | FIXED | `api.py` providers: an AUTH_FAILED row says "Outage: ... log in again" | `test_health_kite_indices.py` |
| F5 breadth and VIX from the remote feed, no stale marker | FIXED | Index strip rework (earlier commit) | existing dashboard tests |
| F6 full API key returned to the browser | FIXED | T-147 (17a90b0): hint only | `test_kite_key_exposure.py` |
| F7 network failure shows "token expired" | FIXED NOW | `verify_token` records an unreachable check (network error, 5xx, 429); `get_status` returns `tokenExpired:false, tokenUnverified:true`; only a rejection by Kite is "expired" | `test_kite_token_unreachable.py` (3 tests) |
| F8 WebSocket routes import a missing module | FIXED NOW | `broker_controller.py`: status and start answer `implemented:false` with "not part of this build; quotes are polled", no import error text | `test_kite_token_unreachable.py::test_ws_routes_say_not_implemented_instead_of_an_import_error` |
| F9 receipt time used as observation time | FIXED (current code, 8929cf9); history WON'T FIX | Rows stored on Saturday 3 Oct before the fix stay as evidence (never rewritten). Replay and studies must treat 3 Oct NIFTY observations as non-trading | none |
| F10 `/api/orchestrator/options` stub misleads | FIXED NOW | the reason now says it is a placeholder and names the real source (:8004 option chain) | text only; route behaviour unchanged |
| F11 Insight :8004 /health ok while expired | FIXED | `insight_data/api.py` `kite_token_state`: `/health` carries the token state | `insight_data/tests` |
| F12 per-strike timestamps without timezone | FIXED NOW | `insight_data/options.py::_ist_stamp` adds `+05:30` | `insight_data/tests/test_insight_data.py::test_per_strike_timestamp_carries_the_ist_offset` |
| Watch items (provider turns VALID after login, test mode off at open, snapshots advance) | NOT A CODE DEFECT | Live checks for the morning go/no-go (`marketmind go-no-go`) | none |

## Area 3 - decision pipeline and risk

| Finding | Status | Evidence | Test |
|---|---|---|---|
| F-1 empty ban list treated as "nothing banned" | FIXED | `ideas/risk_gate.py::_fo_ban`: a list not loaded for the day is UNAVAILABLE (blocks in enforce mode), indices exempt; `BanListStore.loaded`; 8684152. Idea generation still skips only listed symbols; the card is gated | `test_idea_risk_gate.py`, `test_ban_list_reliability.py` |
| F-2 limits shown but not enforced | FIXED | `config/risk.yaml` `idea_gate.mode: enforce` with an override reason (T-198) | `test_idea_risk_gate.py`, `test_ws_a_approval.py` |
| F-3 index RiskEngine has no reward:risk or per-trade rupee check | FIXED | T-220 | `test_t220_index_risk.py` |
| F-4 two sources for trading mode | FIXED | T-220: the environment only; the yaml mode only logs a warning on mismatch | `test_t220_index_risk.py` |
| F-5 ALERT guard checks one gate | FIXED | `engine.py::alert_release_blocks` evaluates the full `release_status` gate set | `test_release.py`, `test_t220_index_risk.py` |
| F-6 provider agreement and contract facts after 08:35 | NOT A CODE DEFECT (live check) and OPEN DECISION | The contract-facts state machine (MISSING / STALE / EARLY, replaced after 08:35) is covered. The rule "two independent fresh live sources" still needs a second source besides Kite: with Fyers (the remote reference) expired the index pipeline stays NO_TRADE by design (safe). Check `independent_live_sources` at 09:20 and 10:00. Whether the Kite-built Insight may count as a second source is a trading-rule decision, not changed here | `test_contract_facts_refresh.py`, `test_kite_independence.py` |
| F-7 ban-list default date uses host local time | FIXED NOW | `ban_list.ist_today()` for the store default and the POST route default | `test_committee_status_core.py::test_ban_list_default_day_is_the_ist_date` |
| F-8 unused KiteConnect client in Athena | FIXED NOW | `zerodha_service._kite_client` removed (no callers) | `test_kite_token_unreachable.py::test_no_order_capable_sdk_client_is_built_in_zerodha_service` |
| No-trade decisions bloat the audit trail | WON'T FIX (volume bounded) | Before T-250 every open browser tab POSTed /refresh. Now there is one server-side cycle per 30 s in session (60 s at 09:00-09:14), nothing outside sessions, and a manual refresh is answered from the last cycle within 10 s (`decision_scheduler.py`, single-flight): at most about 750 rows a day. Decisions and their evidence are research records; deduplicating or pruning them would remove timing evidence, so no retention job was added. Revisit with real volume numbers after one live week | `test_ws_a_scheduler.py` |
| Regime/direction UNAVAILABLE semantics, risk-gate fail-closed paths | FIXED (verified) | `risk.py` fail-closed codes (`DAILY_RISK_STATE_UNAVAILABLE`, `CONTRACT_FACTS_*`, `STOCK_*`) | `test_daily_risk_state.py`, `test_contract_facts_refresh.py`, `test_stock_risk.py` |

## Area 5 - Trade Tracker

| Finding | Status | Evidence | Test |
|---|---|---|---|
| F-05-1 personal position without levels | FIXED in code; live check after the Kite login | `ideas/levels.py` falls back to the current underlying quote and says so in `reasons`; the Tracker retries every 300 s; T-253 builds trades from fills | `test_personal_levels.py` |
| F-05-2 no equity lifecycle tests | FIXED | T-222 | `trade_tracker/tests/test_equity_lifecycle.py` |
| F-05-3 no time or session-end exits | OPEN (decision) | `docs/reviews/T-222-time-exits.md`; not implemented, by instruction | none |
| F-05-4 equity monitor compares the wrong time | FIXED | T-222: `observe_equity` stores the quote's `observed_at`; `equity_quote_problem` is a local age guard | `test_equity_lifecycle.py` |
| F-05-5 one rejected outbox event blocks later ones | FIXED | T-222: `trade_tracker/outbox.py` counts attempts, FAILED state, `GET /api/tracker/outbox`; an outage does not dead-letter | `trade_tracker/tests/test_outbox_delivery.py` |
| F-05-6 committee test filter misses suites | FIXED | `docs/TESTING_COMMITTEE.md` line 54 names the files | none |
| F-05-7 loopback write routes accept any local caller | WON'T FIX tonight | Needs a shared secret across Orchestrator, Tracker and the installer env files: a cross-service change on a live machine. Mitigations in place: 127.0.0.1 bind, T-214 cross-site guard, forwarding OFF, every event still needs approval. Kept as a hardening ticket | none |
| F-05-8 `risk_day` counts option setups only | OPEN (decision) | The limits are F&O premium limits; recording the choice is a documentation decision for the owner | none |
| F-05-9 shutdown does not await the personal worker | FIXED | T-222 / T-223 lifespan | `test_shutdown.py`, tracker tests |
| Outbox and notifier wording | FIXED | `outbox.py` docstring and `/api/tracker/outbox` report accepted / skipped / failed with the reason | `test_outbox_delivery.py` |

## Could not fix, and why

- F-05-3 time exits and F-05-8 risk_day scope: strategy decisions (instruction: do not implement).
- F-6 second independent live source: a trading-rule decision; it fails safe (NO_TRADE).
- F-05-7 shared secret: cross-service change, too risky before the open.
- F-01-08 and F9 history: harmless, or immutable evidence.
- `mia-client` SIGKILL on stop: no finding in these four areas; the unit already has `TimeoutStopSec=20`; not changed.

## Files changed (uncommitted)

`mia/replay_lab/tools/live_session_recorder.py`, `mia/deploy/systemd/mia-recorder.service.in`, `scripts/marketmind.sh`,
`scripts/watchdog.sh`, `scripts/watch-stack.sh`, `scripts/Start-MarketMind.ps1`, `mia/orchestrator/ban_list.py`,
`mia/orchestrator/api.py` (shared file; three small edits: options reason, IST default date, `timedelta` import),
`mia/insight_data/options.py`, `mia/athena/app/ai/src/services/kite_auth_service.py`,
`mia/athena/app/ai/src/controllers/broker_controller.py`, `mia/athena/app/ai/src/services/zerodha_service.py`.

New tests: `mia/orchestrator/tests/test_committee_status_core.py`, `mia/athena/app/ai/tests/test_kite_token_unreachable.py`,
`tests/ops/test_committee_status_core_ops.py`, and one test appended to `mia/insight_data/tests/test_insight_data.py`.
The recorder unit and the scripts take effect on the next `marketmind update` (the installer re-renders the unit).
