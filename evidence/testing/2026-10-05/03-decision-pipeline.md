# 03 — Decision pipeline & risk gates (Orchestrator :8001)

Test committee agent 3 (T-097). Mon 5 Oct 2026, run ~06:20–06:30 IST (market CLOSED). Read-only: no restarts,
no broker writes, no approvals, no code or config edits. Only this evidence file was written.

- Checkout: `D:\Projects\MarketMind` branch `develop`, HEAD `2ffc434`. The working tree has **uncommitted
  changes from another session** (T-198: `mia/config/risk.yaml` idea_gate `mode: enforce`, `ideas/router.py`,
  `ideas-view.js`, `dashboard.css`, `test_idea_risk_gate.py`). The pytest run below included them.
- Deployed: `/opt/mia -> /opt/marketmind/mia`, commit `2ffc434`; `/health` reports orchestrator started
  `2026-10-05T00:52:50Z`, describe `known-good-2026-10-05-90-g2ffc434`. Deployed `risk.yaml` still has
  `idea_gate.mode: annotate`.

## Results

| ID | Check | Expected | Observed | Result | Evidence |
|---|---|---|---|---|---|
| 3.01 | Orchestrator test suite | all pass | `438 passed, 2 warnings in 39.39s`, exit 0 (`/opt/marketmind/mia/.venv/bin/python -m pytest orchestrator/tests -q -p no:cacheprovider`, working tree incl. T-198 edits) | PASS | WSL run 06:2x IST |
| 3.02 | Trading mode SHADOW | `mode: SHADOW` | `/api/orchestrator/status` `mode: SHADOW`; `/release` `mode: SHADOW`; last 200 decisions all `mode: SHADOW`. Effective source is env `ORCHESTRATOR_TRADING_MODE` (not set in `/etc/mia/orchestrator.env` → default SHADOW; invalid values fall back to SHADOW, `config.py:129-131`) | PASS | API 00:54Z |
| 3.03 | Release gates block ALERT | `/release` BLOCKED while validation missing | `status: BLOCKED`; failing gates `STRATEGY_VALIDATION_REPORT_MISSING`, `LIVE_PROVIDER_AGREEMENT`, `COMPLETE_APPROVED_PLAN`; passing `IMMUTABLE_TRIGGER_CANDLES`, `EXCHANGE_CALENDAR`. `observation: ENABLED (SHADOW)`, `market_data_verified: false`. Sample is `SIMULATED`, `sends_telegram: false` | PASS | `/api/orchestrator/release`; `release.py:63-94` |
| 3.04 | ALERT-mode downgrade without validation | ALERT_CE/PE → NO_TRADE if report invalid | `engine.py:275-282` downgrades to NO_TRADE + `STRATEGY_*` reason; `engine.py:283-291` blocks incomplete plan (`TRADE_PLAN_INCOMPLETE_OR_INVALID`). Tests `test_release.py::test_missing_strategy_report_blocks_release`, `::test_shadow_observation_does_not_bypass_alert_release` pass | PASS (see F-5) | code + tests |
| 3.05 | Provider agreement / conflict → NO_TRADE | no agreement → NO_TRADE | Last 200 decisions (23:22Z–00:49Z): `NO_TRADE` 200/200, `provider_agreement` true 0/200, `PROVIDER_DISAGREEMENT` reason 150/200, risk `BLOCKED` 150 / `WAIT` 50. Reason text "Two independent fresh live sources must agree before issuing a signal." Test `test_runtime.py::test_conflicting_independent_feeds_force_no_trade`, `test_kite_independence.py` pass | PASS (off-market only; see F-6) | `/api/orchestrator/history?limit=200` |
| 3.06 | F&O ban list blocks banned symbols (code) | banned symbol → no new F&O idea | `ideas/service.py:191-196` skips banned symbols in the intraday option pass (active positions still monitored); `:239-243` excludes them from staged pass; stock-risk path blocks unless `derivatives_ban_status == 'CLEAR'` (`risk.py:358`). `test_ban_list.py` 8 tests pass | PASS (code) | code + tests |
| 3.07 | F&O ban list populated for today | today's NSE list stored | `/api/orchestrator/ban-list` → `{"entries":[]}` (store never populated). `nse_fo_ban.json`: `status UNAVAILABLE`, `last_success_at: null`, `error: ReadTimeout` (last attempt 21:39Z 4 Oct). `mia-batches.service` **failed** 03:11 IST: `market_events … FAILED (exit code 2) attempts=3`; NSE board-meetings / event-calendar also ReadTimeout | **FAIL** | API + journal; see F-1 |
| 3.08 | Bought CE/PE only | no short options | `ideas/levels.py:57-58` rejects `OPTION` + `SELL`; `handoff.py:19-20` requires option_type to match ALERT_CE→CE / ALERT_PE→PE; `api.py:452-458` same. `test_review_regressions.py::test_bought_option_premium_profit_has_same_sign` passes. Equity ideas may be SELL (cash, not options) | PASS | code |
| 3.09 | Rs 1,500 per trade read from config | from `risk.yaml` | `trading.max_risk_per_trade_rupees: 1500` (repo + deployed); read in `ideas/risk_gate.py:202-204` (missing → UNAVAILABLE, never PASS) and `ideas/levels.py:141`. `test_idea_risk_gate.py::test_swiggy_card_blocks_on_reward_risk_and_rupee_risk` passes | PASS (ideas path; see F-3) | config + code |
| 3.10 | Rs 2,500 per day read from config | from `risk.yaml` | `trading.max_daily_loss_rupees: 2500`; `risk.py:246-258` (missing → `DAILY_LOSS_LIMIT_UNCONFIGURED` block); `risk_gate.py:214-216`. `test_daily_risk_state.py::test_daily_loss_limit_is_2500_rupees` passes | PASS | config + code |
| 3.11 | Reward:risk 1.5 read from config | from `risk.yaml` | `entry.min_risk_reward: 1.5`; `risk_gate.py:186-199` (FAIL below limit). Stock options: `stock_options.*` limits are `null` → `STOCK_CASH_RISK_LIMITS_UNCONFIGURED` block (fail closed, `risk.py:384-386`) | PASS (ideas path; see F-3) | config + code |
| 3.12 | Limits enforced at approval | BLOCK card cannot be approved silently | Deployed `idea_gate.mode: annotate` → BLOCK cards show "Approve anyway"; enforcement (T-198) is uncommitted in the working tree, not deployed | **FAIL** (by design today) | `risk.yaml:45-49`; see F-2 |
| 3.13 | Fail closed: DAILY_RISK_STATE_UNAVAILABLE | Tracker unreadable → block | `risk.py:104-130, 225-227`; tests `test_risk_engine_fails_closed_without_tracker_state…`, `test_codex_findings_invalid_day_state_fails_closed`, `test_non_object_tracker_payload_fails_closed` pass. Live: `:8002/api/tracker/risk-day` 200, `trade_date 2026-10-05`, 0 trades, Rs 0 loss | PASS | code + tests + API |
| 3.14 | Fail closed: CONTRACT_FACTS_* | missing/stale/early facts → block | `instruments.py:325-337`, `risk.py:93-102`, `pipeline.py:252,334`; 13 tests in `test_contract_facts_refresh.py` pass. Live `/contract-facts`: source KITE, BANKNIFTY/FINNIFTY/MIDCPNIFTY `state: FRESH`, `kite_fetched_at 06:22:51 IST` (note: before the 08:35 ready time — re-check after 08:35, F-6) | PASS | code + tests + API |
| 3.15 | Zero order paths (repo-wide) | no `place_order/modify_order/cancel_order`, no Kite POST /orders | `grep -rnE "place_order\|modify_order\|cancel_order"` over *.py/js/ts/tsx/mjs/cjs/sh (excl. node_modules/.venv/dist): only 4 hits, all tests asserting the field is ignored/rejected (`aiad/tests/*` ×3, `mia/orchestrator/tests/test_selection_pipeline.py:310` forbidden-word check). `/orders` hits are Athena GET `/orders` (news-derived view, `domain_views.py:43`) and its client proxy — no Kite call. Kite calls are GET (profile, margins, quote, instruments, historical, trades) plus POST `session/token` (login). No `kite.place_*/modify_*/cancel_*/exit_*`, no GTT calls | PASS | grep; see F-8 |

Counts: **15 checks — 13 PASS, 2 FAIL, 0 BLOCKED.** Pytest: **438 passed / 0 failed**.

## Findings

### F-1 · P1 (Monday condition) — F&O ban list is empty and the idea pipeline treats "no list" as "nothing banned"
- Observed: `/api/orchestrator/ban-list` returns no entries at all; the NSE download (`fo_secban.csv`) has never
  succeeded (`last_success_at: null`, ReadTimeout), and `mia-batches.service` is in `failed` state since 03:11 IST.
- Impact: `IdeasService` calls `ban_list.banned_symbols(today)`, which returns an empty set when no rows exist
  for today, so option ideas for a stock that is actually in the NSE ban period would be generated and reach the
  approval inbox. This is fail-open, unlike the stock-risk path that blocks unless ban status is `CLEAR`. SHADOW +
  forwarding off means nothing leaves the system, so it does not block Monday, but cards may be wrong.
- Repro: `curl :8001/api/orchestrator/ban-list`; `cat /opt/marketmind/mia/orchestrator/data/market_events/nse_fo_ban.json`;
  `systemctl status mia-batches.service`.
- Suspected files: `mia/orchestrator/ideas/service.py:191,239`, `mia/orchestrator/ban_list.py:72-87`,
  `mia/market_events/cli.py` / `sources.py` (NSE fetch timeout from WSL).
- Suggested: before 09:15, the user pushes today's list manually (POST `/api/orchestrator/ban-list`, source
  `MANUAL`) or reruns `market_events download --source nse_fo_ban`; longer term mark F&O ideas
  `BAN_STATUS_UNKNOWN` (block or annotate) when no list exists for today. Overlaps area 1 (batch failure).

### F-2 · P1 — Risk limits are shown but not enforced at approval (deployed `idea_gate.mode: annotate`)
- A BLOCK verdict (e.g. RR < 1.5 or one-lot risk > Rs 1,500) still offers "Approve anyway". The enforce mode
  (T-198) exists only as uncommitted working-tree changes by another session; it is not deployed.
- Impact today is limited (SHADOW, approvals are recorded only), but recorded approvals of BLOCKed ideas would
  contaminate the outcome/shadow statistics.
- Files: `mia/config/risk.yaml:45-50`, `mia/orchestrator/ideas/router.py`. Owner: T-198 (in progress); needs
  review before deploy.

### F-3 · P1 — The index (NIFTY) decision pipeline does not check rupee risk or reward:risk
- `min_risk_reward` and `max_risk_per_trade_rupees` are only read by the idea gate (`ideas/risk_gate.py`,
  `ideas/levels.py`) and the stock-options path (`risk.py:384`). The index `RiskEngine` (`risk.py`, ~200-300)
  checks session, trade count, consecutive losses, daily rupee loss, cooldown, spread/volume/OI, but no RR or
  per-trade rupee check, and `release.py` `COMPLETE_APPROVED_PLAN` relies on `risk.status == ALLOWED`.
- Currently masked: `STRATEGY_VALIDATION_REPORT_MISSING` blocks ALERT and 200/200 decisions are NO_TRADE.
  Must be fixed before any PAPER/ALERT release. Files: `mia/orchestrator/risk.py`, `mia/orchestrator/pipeline.py`.

### F-4 · P2 — Two sources for trading mode
- The engine uses env `ORCHESTRATOR_TRADING_MODE` (default SHADOW). `risk.yaml` `mode: SHADOW` (line 78) is not read
  by `config.py` or `risk.py`, so editing it would not change the mode. Defaults are safe; documentation could
  mislead. Files: `mia/orchestrator/config.py:129-131`, `mia/config/risk.yaml:78`.

### F-5 · P2 — ALERT-mode guard checks only one release gate
- `engine.py:275` re-checks only `strategy_validation()`, not the full `release_status()` gate set. The other gates
  are covered implicitly (provider-agreement reasons, `tracked_setup` plan validation, risk status), but
  `/release` is a report, not the enforcement point. Suggest a single gate function used by both.

### F-6 · P2 — Re-verify live behaviour after the open (off-market evidence only)
- Every check of agreement/conflict ran on CLOSED-market data: ZERODHA `STALE` with `last_success_at: null`,
  FYERS (Insight pass-through) `DELAYED`. `test_kite_independence.py` treats Kite-backed Insight as ZERODHA, so with
  Insight now built from Kite the "two independent fresh sources" rule may never be met → index pipeline stays
  NO_TRADE all day (safe, but SHADOW would record no index signals). Re-check `/status` providers and
  `independent_live_sources` at 09:20 and 10:00 IST; re-check `/contract-facts` after 08:35 (current facts were
  fetched 06:22 IST, before the configured ready time — verify the state moves correctly or the early cache is
  replaced as `test_early_cache_is_replaced_by_the_post_0835_refresh` expects).

### F-7 · P2 — Ban-list store date default uses host local time
- `BanListStore.banned_symbols()` with no date uses `datetime.now(timezone.utc).astimezone().date()` (host TZ), and
  the POST route does the same for a missing `as_of`. Callers in `ideas/service.py` pass the IST date, so no live
  impact; risky if WSL TZ is UTC and the route is called without `as_of` between 00:00 and 05:30 IST.

### F-8 · P2 — Unused KiteConnect client in Athena
- `mia/athena/app/ai/src/services/zerodha_service.py:344-357` `_kite_client()` builds an authenticated
  `KiteConnect` object but has no callers. No order call exists today; removing it keeps the order-capable SDK
  surface at zero (Athena lane — Codex).

## Not covered / limits
- No live-market data (run at ~06:25 IST); provider agreement under live quotes is untested here (F-6).
- Inbox routing behaviour with real idea cards belongs to area 4; Tracker transitions to area 5.
- Pytest ran against the working tree including another session's uncommitted T-198 edits; the deployed code is
  `2ffc434` without them.
