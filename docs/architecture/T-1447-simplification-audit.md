# T-1447 Architecture simplification audit: verified gaps (25 Oct 2026, develop 36c3dcc8)

Read-only audit. Every gap below was checked in the source with a search and has file:line evidence. Items that could
not be checked on this run are listed as NOT CHECKED, never guessed. Nothing here changes code.

## Verified gaps
1. **Fixed-offset IST constants outside the decisions engine (rule: one IST via orchestrator.clock / market_schedule).**
   22 modules outside `mia/orchestrator` build their own `timezone(timedelta(hours=5, minutes=30))`. The t1530 guard
   (`tests/ops/test_t1530_one_set_per_concept.py:181`) scans only `mia/orchestrator/` (since T-1852 also
   `mia/replay_lab/sandbox/`). Examples: `mia/market_schedule.py:44` (the session owner itself),
   `mia/market_contracts/session_date.py:8`, `mia/insight_data/kite.py:27`, `mia/insight_data/options.py:16`,
   `mia/insight_data/history_days.py:52`, `mia/server/src/services/market_state_service.py:24`,
   `mia/server/src/controllers/session_controller.py:26`, `mia/signal_engine/service.py:32`, `mia/signal_engine/bars.py:31`,
   `mia/signal_engine/rules.py:22`, `mia/trade_tracker/analytics.py:24`, `mia/trade_tracker/manual_trades.py:22`,
   `mia/stream_quote.py:29`, `mia/replay_lab/alert_check.py:51`, `mia/data_backup/storage_survey.py:39`. Inside
   orchestrator there are 23 more on the shrink-only list (`IST_CONSTANT_KNOWN`, t1530:132).
   Proposed ticket: widen the guard to all of `mia/` with a shrink-only known list, then move each module with its own
   output check (fixed offset vs ZoneInfo differ in tzname).
2. **Raw `sqlite3.connect` outside connect_db / Repository.connect (rule: WAL + busy_timeout).** 46 calls in non-test
   code, e.g. `mia/server/src/services/wealth_db.py` (3), `mia/data_backup/snapshot.py:221,234`,
   `mia/batch_scheduler/store_move.py:126`, `mia/orchestrator/option_guide.py:304`, `mia/insight_data/settle_reconcile.py:41`,
   `mia/orchestrator/storage.py` (2). Most of them open read-only (`mode=ro`) on purpose. The architecture rules check store
   ownership (`tests/ops/architecture/rules.py:73` kind `sqlite_store`), not which opener is used, so a new raw writer
   would pass. Proposed ticket: one read-only opener in the shared plumbing, plus a guard on the opener.
3. **Readers of the retired TEST store remain in config (follow-up of T-1851).** `mia/config/backtest.yaml:43`
   (`idea_databases: [replay.sqlite3, ...]`) and `mia/config/selection.yaml:13` (`idea_database: replay.sqlite3`) still
   read the old replay database. No code writes it any more. The volume descriptions still name it:
   `deploy/docker/data-volumes.json:12`, `mia/config/storage_stores.json:113`, `docs/architecture/owners.yaml:253`.
   Proposed ticket: point the backtest and selection readers at Test-a-day run stores or the live store, then delete
   the names.
4. **Runtime loop inventory has no single list.** 66 `while True` loops in non-test service code (orchestrator 10 files,
   e.g. `mia/orchestrator/api.py:160,190,210,233`, `mia/orchestrator/decision_scheduler.py:164`,
   `mia/orchestrator/ideas/service.py:1729,1787`, `mia/orchestrator/ideas/early_exit.py:653`,
   `mia/orchestrator/ideas/picks.py:1087`; trade_tracker 4, aiad api 4, insight_data 3, signal_engine 2, server 4).
   `tests/ops/architecture/index.py` records schedulers as facts, but no document lists each loop with its owner,
   cadence and off-market behaviour (the time-aware rule). Proposed ticket: generate the loop list from the index.

## NOT CHECKED on this run (need the live machine or more time)
- Import / service cycles (SCC): not computed. `tests/ops/architecture/test_import_boundaries.py` covers the service
  boundaries, but cycles inside a service were not checked.
- Volume writer/reader matrix: `tests/ops/architecture/test_store_mounts.py` exists. It was not compared line by line
  with `deploy/docker/compose.yaml`.
- Decisions memory growth and Windows memory after `wsl --shutdown`: need live measurements. `wsl --shutdown` would
  stop the live stack, so it was not run.

## Scope items from the ticket (owner 23 Oct) that are not built yet
These are already-agreed small tickets, not gaps: a research-only gate bypass in the day sandbox, after-close
stop/start of containers that are not needed (host Task Scheduler), System page lifecycle controls (no shell) and the
release-without-agent doc check.
