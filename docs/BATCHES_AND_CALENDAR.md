# Daily batches and the market event calendar (T-012, T-024)

Both live in `core/` and are configured in YAML; nothing (URLs, times, symbols) is hard-coded.

| Piece | Code | Config | Runtime data (git-ignored) |
|---|---|---|---|
| Event calendar download (T-012) | `core/market_events/` | `core/config/market_events.yaml` | `core/orchestrator/data/market_events/` (`MARKET_EVENTS_DIR` overrides) |
| Batch scheduler (T-024) | `core/jobs/` | `core/config/batches.yaml` | `core/orchestrator/data/batch_scheduler/state.json` (`BATCH_SCHEDULER_STATE` overrides) |

## Market event calendar (T-012)

```
python -m market_events.cli download [--source NAME ...] [--no-push] [--no-cache]
python -m market_events.cli status
python -m market_events.cli list --from 2026-10-05 --to 2026-10-31 [--symbol RELIANCE] [--as-of 2026-10-04T15:30+05:30]
```

Exit codes: `0` every enabled source OK; `2` a source was UNAVAILABLE (its last good file is kept) or the
ban-list push to the Orchestrator failed; `1` configuration error.

### Sources

| Source | Endpoint | Event types | `known_at` |
|---|---|---|---|
| `nse_event_calendar` | `https://www.nseindia.com/api/event-calendar?index=equities` (JSON behind the [event calendar page](https://www.nseindia.com/companies-listing/corporate-filings-event-calendar)) | `RESULTS`, `BOARD_MEETING` | first time we saw it (no publication time in the feed) |
| `nse_board_meetings` | `https://www.nseindia.com/api/corporate-board-meetings?index=equities` (JSON behind the [board meetings page](https://www.nseindia.com/companies-listing/corporate-filings-board-meetings)) | `RESULTS`, `BOARD_MEETING` | `bm_timestamp`: when the company informed NSE (IST) |
| `nse_fo_ban` | `https://nsearchives.nseindia.com/content/fo/fo_secban.csv` | `FO_BAN` (date = trade date in the header) | first seen |
| `rbi_mpc` | Reviewed data in the YAML, from the RBI press release ["Meeting Schedule of the Monetary Policy Committee for 2026-2027"](https://www.rbi.org.in/Scripts/BS_PressReleaseDisplay.aspx?prid=62422) (23 Mar 2026; reviewed 5 Oct 2026) | `RBI_MPC_MEETING` (first day), `RBI_MPC_DECISION` (last day, 10:00 IST marked `time_assumed`) | press-release date |
| `kite_expiries` | Kite NFO instrument list cached by `python -m backtest.tools.catalogue` | `EXPIRY` for configured index underlyings | catalogue `fetched_at` |

- NSE corporate events are limited to F&O underlyings taken from the same Kite catalogue; without the catalogue
  every symbol is kept and the file's `meta.universe` says `UNFILTERED`.
- Expiries are read from Kite, never inferred. **Index rebalance dates are not produced**: Kite does not publish
  them, and NSE Indices announces them in press releases/PDFs. Add a reviewed data source like `rbi_mpc` if
  selection needs them.
- The F&O ban list re-uses the existing store (`ideas/ban_list.py`): after download it is POSTed to
  `/api/ideas/ban-list` (`sources.nse_fo_ban.push_url`, env `MARKET_EVENTS_BAN_PUSH_URL`; empty = off).
  The Orchestrator must be running at 16:00; otherwise the run exits 2 and the scheduler retries on recovery.
- RBI publishes the next year's MPC schedule around late March. Update `sources.rbi_mpc.meetings`,
  `published_on`, `source_url` and `reviewed_on` then (reviewed data, not scraped).

### Etiquette

Clear User-Agent naming MarketMind (with a browser token because NSE refuses bare clients), one request per host
every `http.min_interval_seconds` (3 s), at most `http.retries` retries, response bodies cached for
`cache_ttl_minutes`, the nseindia.com home page fetched once per run for its cookies (what a browser does), no
logins and nothing behind authentication. Scheduled once a day after the close.

### Storage and as-of queries

One JSON file per source: `{source, status: OK|UNAVAILABLE, source_url, last_attempt_at, last_success_at,
error, meta, events}`. Event: `{event_type, symbol (null = market-wide), date, time?, title, source_url,
known_at, fetched_at, source, last_seen_at, details?}`. A failed download only changes `status`/`error`.
Re-downloads merge by `(event_type, symbol, date)` keeping the **earliest** `known_at`; events older than
`retention_days` are pruned.

```python
from market_events.store import events_between
events_between("2026-10-05", "2026-10-20", symbols=["RELIANCE"], as_of="2026-10-04T15:30+05:30")
```

`as_of` hides events whose `known_at` is later (no look-ahead in back-tests); market-wide events are included
unless `include_market_wide=False`; duplicates across sources are merged (`sources` list) unless
`dedupe=False`; `event_types=[...]` filters.

### Trial fetch, 5 Oct 2026 02:43 IST (before the 09:00 no-fetch window)

From WSL with the deployed venv: home page 200 (Akamai cookies set); `event-calendar` 200 JSON, 115 rows;
`corporate-board-meetings` 200 JSON, 20 rows with `bm_timestamp`; `fo_secban.csv` 200, trade date
05-OCT-2026 with 3 symbols. All endpoints worked with the handshake. Tests use fixtures only.

## Batch scheduler (T-024)

```
python -m jobs.cli run [--job NAME ...] [--dry-run]
python -m jobs.cli run --job NAME --force-session 2026-10-05
python -m jobs.cli status | list
```

- Sessions come from the NSE holiday calendar (`config/market_calendar.json` through `MarketSessionEngine`);
  a year without a verified calendar has no sessions, so nothing runs on guessed dates (a
  `batch_calendar_unverified` event is logged).
- A job is due at `market_close_ist + after_close_minutes` or at a fixed `at_ist` time for the session.
- Every run looks at the last `recovery_sessions` sessions and runs due jobs not yet SUCCEEDED for them
  (`catch_up: each`), or only the newest due session (`catch_up: latest`). SUCCESS is final per job per
  session. Failures retry `max_retries` times in the run and again on the next run.
- A job whose module is not installed yet (`market_data.archive`, `backtest.tools.scoreboard` today) is
  SKIPPED with a reason, not failed, and re-checked next run.
- Jobs run as `python -m module args` from `core/`, with `{session}` substituted, killed (whole process group)
  after `timeout_seconds`. State is written after each job under an exclusive lock (`state.json.lock`).
- Logging: `shared.observability` events `batch_job_start`, `batch_job_result`, `batch_runner_busy`,
  `batch_calendar_unverified`; job output goes to the jobs container's log (`docker logs marketmind-prod-jobs`).
- Exit codes: `0` nothing failed (SKIPPED allowed); `1` a job FAILED/TIMEOUT; `2` config error; `75` another
  run holds the lock.

Configured jobs (the close is `market_close_ist` in batches.yaml settings; generated, never edited by hand):

<!-- batches-table: generated from core/config/batches.yaml by scripts/batches_table.py; do not edit -->
| Job | Module | When (IST) | Days | Catch-up | Timeout | Waits for |
|---|---|---|---|---|---|---|
| `replay_catalogue` | `backtest.tools.catalogue` | close + 30 min | trading days | latest | 10 min | market-data |
| `market_events` | `market_events.cli` | close + 30 min | trading days | latest | 10 min | decisions |
| `insight_archive` | `market_data.archive` | close + 30 min | trading days | latest | 30 min | - |
| `minute_history` | `backtest.tools.fetch_minute_history` | close + 30 min | trading days | each | 90 min | market-data |
| `session_options` | `backtest.tools.fetch_session_options` | close + 30 min | trading days | each | 60 min | - |
| `traded_contracts` | `backtest.tools.fetch_traded_contracts` | close + 30 min | trading days | each | 30 min | - |
| `signal_contracts` | `backtest.tools.fetch_signal_contracts` | close + 30 min | trading days | each | 30 min | - |
| `watch_band` | `backtest.tools.fetch_watch_band` | close + 30 min | trading days | each | 60 min | - |
| `near_atm_band` | `backtest.tools.fetch_watch_band` | close + 30 min | trading days | each | 120 min | - |
| `live_reconcile` | `data_quality.reconcile_day` | close + 30 min | trading days | latest | 15 min | - |
| `bar_parity` | `backtest.tools.bar_parity` | close + 30 min | trading days | latest | 15 min | - |
| `capture_recover` | `backtest.tools.capture_recover` | close + 30 min | trading days | each | 30 min | market-data |
| `settle_reconcile` | `market_data.settle_reconcile` | close + 30 min | trading days | latest | 15 min | - |
| `vix_history` | `backtest.tools.vix_history` | close + 30 min | trading days | each | 5 min | market-data |
| `gift_nifty_score` | `jobs.gift_nifty` | close + 30 min | trading days | each | 5 min | market-data |
| `warm_option_history` | `jobs.warm_option_history` | close + 30 min | trading days | latest | 10 min | market-data, trades |
| `replay_universe` | `backtest.tools.fetch_universe` | close + 30 min | trading days | latest | 90 min | market-data |
| `scoreboard` | `backtest.tools.scoreboard` | close + 30 min | trading days | latest | 30 min | - |
| `paper_ledger` | `ideas.paper_ledger` | close + 30 min | trading days | each | 5 min | - |
| `paper_replay` | `ideas.paper_replay` | close + 30 min | trading days | each | 5 min | - |
| `family_ladder` | `ideas.family_ladder` | close + 30 min | trading days | latest | 5 min | - |
| `my_strategies_day` | `ideas.my_strategies_day` | close + 30 min | trading days | each | 2 min | - |
| `alert_review` | `ideas.alert_review` | close + 30 min | trading days | each | 5 min | - |
| `outcome_records` | `ideas.outcome_records` | close + 30 min | trading days | each | 5 min | - |
| `tomorrow_watchlist` | `ideas.tomorrow_watchlist` | close + 30 min | trading days | latest | 5 min | - |
| `holding_review` | `ideas.holding_review` | close + 30 min | trading days | latest | 10 min | - |
| `evening_stream_list` | `ideas.evening_stream_list` | close + 30 min | trading days | latest | 5 min | - |
| `knowledge_refresh` | `jobs.ai_intake` | close + 30 min | trading days | latest | 15 min | - |
| `news_vectors` | `jobs.ai_intake` | close + 30 min | trading days | latest | 15 min | - |
| `budget_report` | `ideas.budget_report` | close + 30 min | trading days | each | 5 min | - |
| `raw_retention` | `backtest.tools.raw_retention` | close + 30 min | trading days | latest | 60 min | - |
| `kite_archive` | `backtest.tools.kite_archive` | close + 30 min | trading days | each | 10 min | - |
| `backtest_fetch` | `backtest.core.cli` | close + 30 min | trading days | latest | 90 min | market-data |
| `session_backfill` | `backtest.tools.session_backfill` | close + 30 min | trading days | each | 40 min | market-data |
| `data_coverage` | `backtest.core.coverage` | close + 30 min | trading days | latest | 15 min | - |
| `regime_live_check` | `backtest.sandbox.regime_live_check` | close + 30 min | trading days | each | 10 min | - |
| `lane_scorecard` | `backtest.research.scorecard` | close + 30 min | trading days | each | 15 min | - |
| `lane_challenger` | `backtest.research.challenger` | close + 30 min | trading days | latest | 60 min | - |
| `scenario_records` | `backtest.research.registry` | close + 30 min | trading days | latest | 5 min | - |
| `backtest_run` | `backtest.core.run_wait` | close + 30 min | trading days | latest | 120 min | - |
| `backtest_certify` | `backtest.core.certify` | close + 30 min | trading days | latest | 60 min | - |
| `backtest_stale_rebuild` | `backtest.core.stale_check` | close + 30 min | trading days | latest | 90 min | - |
| `backtest_verdicts` | `backtest.core.live_verdict` | close + 30 min | trading days | latest | 30 min | - |
| `edge_table` | `backtest.research.edge_model` | close + 30 min | trading days | latest | 30 min | - |
| `forward_paper_trial` | `backtest.tools.forward_paper_trial` | close + 30 min | trading days | each | 60 min | - |
| `test_day_run` | `backtest.sandbox.day_runs` | close + 30 min | trading days | latest | 125 min | - |
| `run_retention` | `backtest.sandbox.run_retention` | close + 30 min | trading days | latest | 15 min | - |
| `user_strategies_replay` | `strategy_lab.user_replay` | close + 30 min | trading days | latest | 40 min | - |
| `lab_strategies_replay` | `strategy_lab.replay` | close + 30 min | trading days | latest | 40 min | - |
| `fo_eod_load` | `backtest.tools.fo_bhavcopy` | close + 30 min | trading days | latest | 90 min | - |
| `research_rules` | `backtest.research_rules` | close + 30 min | trading days | latest | 255 min | - |
| `decay_monitor` | `backtest.research.decay` | close + 30 min | trading days | latest | 5 min | - |
| `alert_confidence` | `ideas.alert_confidence_job` | close + 30 min | trading days | latest | 5 min | - |
| `second_opinion_retrain` | `ideas.second_opinion_job` | close + 30 min | trading days | latest | 5 min | - |
| `pullback_outcomes` | `jobs.pullback_outcomes` | close + 30 min | trading days | latest | 15 min | market-data |
| `pullback_prompt_eval` | `jobs.pullback_prompt_eval` | close + 30 min | trading days | latest | 55 min | - |
| `fundamentals_refresh` | `fundamentals.job` | close + 30 min | trading days | latest | 30 min | - |
| `fundamentals_news` | `fundamentals.news_stream` | close + 30 min | trading days | latest | 30 min | - |
| `jump_risk` | `ideas.jump_risk.job` | close + 30 min | trading days | latest | 15 min | - |
| `time_profile` | `backtest.tools.research_night` | close + 30 min | trading days | latest | 30 min | - |
| `day_state` | `backtest.tools.research_night` | close + 30 min | trading days | latest | 15 min | - |
| `coverage` | `backtest.tools.research_night` | close + 30 min | trading days | latest | 15 min | - |
| `mood_history` | `ideas.mood.history_job` | close + 30 min | trading days | latest | 30 min | - |
| `research_loop` | `ideas.research_loop` | close + 30 min | trading days | latest | 165 min | - |
| `fo_bhavcopy_fetch` | `backtest.tools.fo_bhavcopy` | close + 30 min | trading days | latest | 10 min | - |
| `chain_summary` | `jobs.chain` | close + 30 min | trading days | latest | 2 min | - |
<!-- /batches-table -->

### Where it runs (Docker)

The `jobs` container runs `python -m jobs.loop` (`deploy/docker/compose.yaml`): each due job is a child
process on the schedule above, in this container only. Status and a forced run: `docker exec marketmind-prod-jobs sh -c
"cd /opt/core && python -m jobs.cli status"` (more in [`COMMANDS.md`](COMMANDS.md)); log: `docker logs --tail 50
marketmind-prod-jobs`. The old units `mia-batches.service` / `mia-batches.timer` are deleted (T-1162 / T-1204).
