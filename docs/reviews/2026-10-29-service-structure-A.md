# Service structure review A: market-data, live-signals, server, jobs, shared libraries (29 Oct 2026)

Owner request, 29 Oct: "go through each service entirely to analyse, understand and structure things in modular form".
This is half A: market-data (`mia/insight_data`), live-signals (`mia/signal_engine`), server (`mia/server`), jobs
(`mia/batch_scheduler`, `mia/replay_lab`, `mia/data_quality`) and the shared libraries (`mia/market_schedule.py`,
`mia/kite_limiter.py`, `mia/market_observability`, `mia/market_contracts`). It is an analysis only: no code was changed,
nothing was run against Kite or the live stack, and no secret file was read.

Method: develop at `2286df63b`. Line counts by `wc -l` on non-test `.py` files. The import graph, import cycles, the
longest functions and the modules nobody imports came from an AST script over `mia/` (top-level and function-level
imports, tests and `deploy/docker/.docker-context` left out). Callers of routes and modules were found with `git grep`
over tracked files (`mia/web`, `mia/orchestrator`, `mia/trade_tracker`, `aiad`, `scripts`, `mia/config`, tests left out).
"No caller in the repo" does not mean "no traffic". Every deletion below needs a 7-day zero-hit check in the live request
telemetry first.

Target conventions follow `docs/architecture/MODULAR-ARCHITECTURE.md` (api / dto / services / domain / repositories,
"no empty folders"), with one addition: an `adapters/` layer for Kite, HTTP clients of other services and file stores.
Ownership follows `docs/architecture/owners.yaml`. Any move of a file named there changes owners.yaml, `batches.yaml` or
`settings_registry.yaml` in the same commit. A moved file that needs a NEW exception must go to the owner for review
(the guards are shrink-only).

---

## 0. Summary

| Service | Code (lines / files) | Tests | Biggest structural problem |
| --- | --- | --- | --- |
| market-data `insight_data` | 6,291 / 18 | 52 files, 6,686 lines | `InsightData` in `chain.py` (1,222 lines) is one class for cache, indices, last session, chain build, previous-session OI, option quotes from the stream and REST, and REST quote persistence |
| live-signals `signal_engine` | 10,439 / 29 | 52 files, 8,632 lines | 2,845 lines of offline research and batch code ship inside the collector image; `service.py` (1,576) and `collector.py` (1,385) each hold 5 or more jobs |
| server `mia/server/src` | 30,079 / 122 | 119 files | a second market-data, scanner, alert gate, backtest and AI stack beside the owners; `ticker_intelligence_service.py` is 3,300 lines with a 628-line function |
| jobs `batch_scheduler` + `replay_lab` + `data_quality` | 2,391 + 22,918 + 300 | batch_scheduler has no tests folder (46 test files elsewhere); replay_lab 58 | `replay_lab/tools` mixes 12 nightly production jobs with about 20 one-off studies; 143 in-process imports of `orchestrator` |
| shared | market_schedule 1,177; kite_limiter 361; market_observability 2,332 / 17; market_contracts 973 / 14 | 68 / 22 / 14 / 43 test files touch them | `market_observability` is also the SQLite and HTTP-security package; three YAML readers; session-state helpers rebuilt in four services |

No module-level import cycles exist. With function-level (lazy) imports counted, there are 9 cycles in scope (section 6).

---

## 1. market-data (`mia/insight_data`, compose `market-data`, :8004)

### 1.1 What it does today
- **Entry point:** `uvicorn insight_data.api:create_app --factory` (compose.yaml:526).
- **Routes (36):** `/health`, `/version`, `/api/market/{session,indices,instrument-master,instruments/{ex}[/as-of/{day}],quotes,historical/{token}/{interval},option-chain-symbols,option-chain/{sym},option-quote/{ts},option-quotes}`,
  `/api/instruments/{sym}`, `/api/oi/analytics/{sym}`, `/api/snapshots/status`, `/api/option-chart/{active-strikes,candles}/{sym}`,
  `/api/fyers/status`, `/api/provider/status`, `/api/account/{name}`, `/api/diagnostics/kite` (account_api.py), `/api/signals/{atm-signals,decision/{sym},smart-money/{sym}}`, `/api/confluence/{sym}` (signals_api.py, atm_api.py),
  `/api/smart-oi/*`, `/api/buildup-lab/*`, `/api/price-vs-oi/*` (history_api.py), WebSocket `/ws/live`.
- **Background tasks (api.py:84-124):** the minute snapshot `Recorder` (in session), `keep_last_sessions_held` (daily
  candles before the token expires), the signal warm-up, and the chain warm-up.
- **Stores written:** `snapshots.db` (snapshots.py), `instrument_master.sqlite3`, `history_days.sqlite3`, the disk cache
  under `INSIGHT_DATA_CACHE` (including `rest_quotes_quiet.json`), and the quote tape (`quote_tape`).
- **Reads:** Kite REST (only `kite.py`, through `kite_limiter`), the live-signals stream (`/ticks/latest`,
  `chain.py:915`), `config/instruments.yaml`, `insight_signals.yaml`, `session_schedule.yaml`, and the Kite session file.
- **Batch entry points run by jobs in-process:** `insight_data.archive` and `insight_data.settle_reconcile` (batches.yaml).
- **Called by:** decisions (HTTP, plus the in-process `orchestrator/market_context.py -> insight_data.signals`), server
  (`insight_data_client.py`), jobs (`insight_data.gateway_client`, 7 replay_lab files), web.

### 1.2 Internal structure
| File | Lines | Responsibility |
| --- | --- | --- |
| chain.py | 1,222 | session label + SWR cache + indices + last session + instruments + chain + prev-OI + option quotes (stream and REST) + `/quotes` + quiet-spell persistence |
| signals.py | 868 | Insight analytics maths (confluence, trade guide, smart money, walls, max pain, PCR windows); `compute()` alone is 250 lines (:580) |
| kite.py | 563 | Kite REST client, caller tag, queueing, instruments CSV, history cache, credential reader |
| history_days.py | 512 | day-piece history cache (SQLite) |
| archive.py | 499 | nightly snapshot archive (a jobs batch) |
| snapshots.py | 479 | snapshot store + recorder loop |
| api.py | 460 | `create_app` is 327 lines (:69): wiring, lifespan, health, 18 routes as closures |
| signals_api.py / atm_api.py / history_api.py | 380 / 259 / 302 | route installers + payload shaping |
| options.py | 256 | Black-Scholes, implied volatility, max pain, walls, buildup |

Longest functions: `api.create_app` 327, `signals.compute` 250, `signals_api.install` 112, `signals_api.confluence_payload` 97,
`chain.InsightData.option_quotes` 83 (:831), `history_days.get` 75 (:339), `atm_api.symbol_entry` 73.

### 1.3 Problems
1. **God class.** `InsightData` (chain.py:369-1222) keeps 25 pieces of mutable state (chain.py:370-406) for eight separate
   jobs. Any change to quotes risks the chain cache, and the reverse.
2. **The same maths in several places.** Max pain is written 4 times with **different rules for missing open interest and for ties**:
   `insight_data/options.py:146` (first minimum wins), `insight_data/signals.py:300` (ties go to the lower strike),
   `orchestrator/market_context.py:158` (needs 3 rows and treats missing OI as 0), and `server/src/engines/max_pain.py:20` (needs one expiry).
   Black-Scholes is written 4 times: `insight_data/options.py:46`, `signal_engine/validation.py:106`, `orchestrator/ideas/options.py:20` and
   `orchestrator/option_guide.py:126`. `_norm_cdf` is in `insight_data/options.py:42` and `orchestrator/ideas/options.py:16`.
   PCR is in `insight_data/signals.py:316`, `orchestrator/market_context.py:97` and `server/src/engines/positioning.py:24`.
3. **A second "signals" engine.** `/api/signals/decision`, `smart-money` and `confluence` compute verdict-like answers inside
   market-data. owners.yaml gives "Signals" to live-signals. decisions also imports `insight_data.signals` in-process.
4. **Exact copy of the Kite session-file reader.** `insight_data/kite.py:131-151` and `signal_engine/collector.py:101-121`
   are the same lines (the comment at collector.py:100 says so).
5. **Market-data HTTP client in two copies.** `insight_data/gateway_client.py:8,21` (async; used only by jobs) and
   `server/src/services/insight_data_client.py:11,19` (sync) have the same `base_url` and `historical` validation. The
   client sits inside the server-side package, so 7 replay_lab files need import-boundary exceptions (owners.yaml `JI`).
6. **Two lazy import cycles:** `archive <-> snapshots` and `signals_api <-> atm_api`.
7. **Probably dead code (no caller in the repo):** `insight_data/replay.py` (T-827 replay service: no compose service, no
   script; the "Test a day" sandbox replaced it; only its test imports it), and WebSocket `/ws/live` (api.py:379, a
   heartbeat for the retired :4173 Insight UI).
8. **Route ownership is incomplete.** owners.yaml market-data `routes` has no `/api/signals/`, `/api/account/` or `/api/diagnostics/`.

### 1.4 Target structure
```text
mia/insight_data/
  api/            app.py (create_app: wiring only), market_routes.py, option_routes.py, analytics_routes.py,
                  history_routes.py, account_routes.py, health.py          # thin FastAPI routers
  dto/            payload shapes now built inline (label_chain, label_indices, option-quote body)
  services/       index_service.py, chain_service.py, option_quote_service.py, quote_service.py,
                  last_session_service.py, snapshot_recorder.py, analytics_service.py (signals.compute)
  domain/         chain_view.py (serve_window, quiet_rows, build_is_final, completed_days, kite_time, tick_quote,
                  equity_quote, label_*), session_view.py (market_session until it moves to market_schedule),
                  analytics.py (walls, PCR windows, buildup); option maths -> market_contracts/options_math.py
  adapters/       kite_rest.py (kite.py), engine_stream.py (chain.py:915-978), cache.py (the SWR _cached /
                  _refresh_in_background / _store)
  repositories/   snapshot_store.py, instrument_master.py, history_days.py, rest_quote_file.py
  jobs/           archive.py, settle_reconcile.py   # batch entry points (or move to the jobs package, section 4.5)
```
Making it work for any segment: chains and quotes take an `Instrument` (section 5.3) rather than an index-option string.
Futures quotes and an option-selling view become new services that use the same adapters. They come with no empty folders.

---

## 2. live-signals (`mia/signal_engine`, compose project `marketmind-prod-feed`)

### 2.1 What it does today
- **Entry point:** `python -m signal_engine` (compose.feed.yaml:46) -> `service.main` (CPU guard first).
- **Routes (16, service.py:1314-1530):** `/health/live`, `/health`, `/state`, `/signals`, `/research`, `/scanner`,
  `/indicators/{sym}`, `/bars/{token}`, `POST/GET /leases`, `/orders/updates`, `/orders/stream`, `/ticks/latest`, `/ticks/stream`.
- **Background tasks (service.py:294-299):** collector, session loop, tick loop, lease loop, plus backfill, delivery and
  contract-bar writes started on demand.
- **Stores:** spool `spool/YYYY-MM-DD/ticks-HH.ndjson`, Hive Parquet `bars_1m` and `ticks` (store.py), `engine.sqlite3` (state.py).
- **Reads:** the one Kite WebSocket (collector.py `KiteTickerAdapter`), the Kite session file, `signal_engine.yaml`,
  nightly minute history (warm-up), market-data for missing minutes.
- **Calls:** decisions (gateway.py, observe-only signals).
- **Called by:** market-data (ticks), server (price stream), decisions (`/bars`, `/leases`, `/scanner`), trades (`/orders/stream`).
- **Offline modules in the same package:** `replay_report.py` 1,010, `validation.py` 664, `variants.py` 580,
  `outcomes.py` 249 (a jobs batch), `backfill.py` 212, `reconcile_sample.py` 130. Together that is 2,845 lines (27% of the package).

### 2.2 Internal structure
Longest functions: `replay_report.build_report` 219, `service.create_app` 215 (:1314), `rules.evaluate` 194 (:158),
`replay_report.run_symbol_variants` 152, `validation.build_report` 140, `state.step` 119, `collector.Collector.__init__` 117 (:574),
`variants.build_report` 105, `indicators._load_kernels` 102.

`service.Engine` (service.py:159-1312) does six jobs: session lifecycle, warm-up and backfill, leases, the bar-to-signal
pipeline, delivery, and the read views (health, state, scanner, indicators). `collector.py` does five: Kite adapter and
credentials, tick parsing, gap tracking, watch and bar leases, and universe loading.

### 2.3 Problems
1. **Offline code in the live image.** The feed build context copies all of `signal_engine` (scripts/feed_context.py).
   A change to a research report therefore changes the collector image, and the collector deploys only off-market
   (T-2123). `validation.py:106` also has its own Black-Scholes copy.
2. **Clock helpers kept in the engine.** `service.py:51-121` (`load_calendar`, `is_trading_day`, `session_open`,
   `closer_active`, `retry_window_open`) and `collector.py:498-524` (`market_open`, `stream_due`) are each made from
   `market_schedule`. The comment at service.py:50 ("the engine must not import another service") is stale:
   `market_schedule` is shared. owners.yaml keeps T-904 exceptions for bars.py, collector.py and service.py.
3. **Seven copies of the same `_emit` log helper:** backfill.py:43, bars.py:95, collector.py:92, service.py:46, spool.py:34,
   store.py:36, warmup.py:24.
4. **Lazy import cycles:** `bars_read <-> service`, `collector <-> universe_rank`, and `backfill -> replay_report -> warmup -> backfill`.
5. **Probably dead or unlisted routes:** no `/research` or `/orders/updates` caller in the repo (`/orders/stream` is used
   by trades). owners.yaml lists only `/ticks/` and `/bars/` for this service. `mia/signal_engine/user_rules/` is an
   untracked folder with only `__pycache__` (local debris).

### 2.4 Target structure
```text
mia/signal_engine/                 # live process only: what the feed image needs
  api/            app.py (routes from service.create_app), streams.py (ticks/orders SSE)
  services/       engine.py (wiring), session_lifecycle.py, warmup_backfill.py, lease_manager.py,
                  signal_pipeline.py (_on_1m/_on_5m/_dispatch/_deliver), views.py (health/state/scanner/indicators)
  domain/         bars.py, rules.py, state.py (step), tiers.py, types.py, indicators.py (accelerator), scanner.py (pure parts)
  adapters/       kite_ticker.py (KiteTickerAdapter), tick_parse.py, gateway.py (to decisions)
  repositories/   spool.py, store.py (Parquet), state_store.py (engine.sqlite3)
  telemetry.py    the one _emit
mia/replay_lab/engine_research/    # jobs-owned: replay_report, validation, variants, outcomes, reconcile_sample, backfill
```
Making it work for any segment: `tiers.py` and `Universe` already take Kite tokens. Futures and option contracts come
in through leases (`leases.ContractRuntime`). A future selling-side rule set plugs in beside `rules.evaluate(side=...)`.

---

## 3. server (`mia/server/src`, compose `server`, :8000)

### 3.1 What it does today
- **Entry point:** `uvicorn src.app_factory:create_app --factory` (compose.yaml:225). `create_app` is 310 lines (app_factory.py:217).
- **Routers:** `api/routes.py` is one line that re-exports `news_controller.router`. That file (`controllers/news_controller.py:77-84`)
  mounts system, knowledge, ticker, finance, holdings, broker, prices and research. Separately mounted: `/wealth` (23 routes),
  `fno`, `development` and `session`. About 135 routes in all.
- **Background work:** the trade-journal fill capture, `gateway_shadow`, the parsed-cache warm-up (lifespan, app_factory.py:190-205),
  the ticker scanner loop (`ticker_intelligence_service._scanner_loop`, :3214), and the rollback news clock
  (`market_feed`, only when `MARKETMIND_NEWS_WRITER=server`).
- **Stores:** `news.db` (through `wealth_db.connect_db`), shared by about 10 service modules and 19 inline `CREATE TABLE`
  statements (for example `ticker_intelligence_service._ensure_db`, 139 lines); JSON snapshots (`holdings_snapshot.json`,
  `candles_{SYM}_day.json`, `broker_accounts.json`, ...); the Kite session env file (owner of `kite_account`).
- **Calls:** Kite REST directly (broker_positions, trade_journal, kite_auth, the diagnostics probe; T-1520 / T-1554 exceptions),
  Kite MCP (candle and holdings fallbacks), market-data, decisions (regime), AIAD (`ai_gateway`, `knowledge_client`), NSE and Yahoo (`data_fetcher`, `market_data/yf_client`).

### 3.2 Internal structure (largest)
`ticker_intelligence_service.py` 3,300 (`run_ticker_scan` 628 lines at :1671, `_process_symbol_result` 229, `scan_single_ticker` 217,
`_evaluate_alert_gate` 120), `position_intelligence.py` 1,239 (`build_position_intelligence` 332), `market_feed.py` 1,212,
`market_data_service.py` 1,144 (`analyze_ticker` 232), `data_fetcher.py` 1,026, `signal_calibration_service.py` 959,
`company_research_service.py` 939, `chart_history_service.py` 834, `broker_positions.py` 827, `holding_analysis_service.py` 719
(`get_holding_analysis` 285), `technical_decision_service.py` 410 (`build_technical_decision_envelope` 300).

### 3.3 Problems
1. **It does the work of other owners.** A candle and chart stack (`data_fetcher`, `chart_history_service`, `candle_sync`,
   `offline_data_store`, `market_data/*`) belongs to the market-data candles domain (T-1176). A scanner with its own
   alert gate and candidates (`ticker_intelligence_service._evaluate_alert_gate` :984, `_persist_alert_candidate` :1550)
   overlaps decisions' alerts. A backtest and calibration stack (`backtest_service`, `signal_calibration_service`,
   `signal_feedback_service`) overlaps the jobs research domain. F&O analytics engines (`src/engines/*`, `fno_analytics_service`)
   overlap market-data's `option_chain`. An AI skill registry (`services/ai_orchestrator/*`) overlaps AIAD
   ("new AI features go to AIAD").
2. **A five-module lazy import cycle:** `backtest_service -> market_data_service -> holding_analysis_service ->
   signal_calibration_service -> ticker_intelligence_service -> ...`. The 9 controllers are also cyclic through `news_controller`.
3. **Production code checks for tests:** `'pytest' in sys.modules` / `PYTEST_CURRENT_TEST` at app_factory.py:192,450,483
   and ticker_intelligence_service.py:1649.
4. **Config is scattered:** 54 distinct environment variables, 64 reads, only 13 of them in `core/settings.py`
   (kite_auth_service 14, ticker_intelligence 13, market_feed 9).
5. **Probably dead routes:** 19 of the 23 `/wealth/*` routes have no caller in the repo. Only `/wealth/backtest/*` is used
   (web renames `/api/backtest` to it, `front-door-routes.json:20`). Without callers: recommendations, portfolio/optimise,
   macro, sentiment, regime, fact-check, signals/feedback and calibration. Their services (`portfolio_optimizer`,
   `macro_collector`, `sentiment_collector`, `fact_checker`, `signal_feedback_service`, `recommendation_service`) are
   imported only by `wealth_routes.py`. `/fno/analytics` has no UI (web redirects `/fno` to `/dashboard`), so
   `src/engines/` (5 files) and `fno_analytics_service` would go with it.
6. **One store for many domains:** news.db holds scanner, calibration, research, finance and news tables. The domains
   cannot be split or backed up apart.

### 3.4 Target structure (bounded contexts inside the one server process)
```text
mia/server/src/
  api/            app.py (wiring), routes.py (the one router aggregator, moved out of news_controller)
  account/        kite_auth (STAYS), broker_positions, margins, trade_journal, holdings_sync -> reads move to market-data per T-1520
  portfolio/      portfolio_service, holding_analysis, position_intelligence, manual_holdings, finance, wealth backtest view
  news/           news_reader, news_events, news_consolidation, market_feed (rollback writer only)
  research/       company_research, grounded_research, knowledge_client/repository
  scanner/        ticker_intelligence split into universe.py, scan_runner.py, alert_gate.py, store.py; liquidity, technical_decision
  charts/         chart_history, candle_sync, data_fetcher, offline_data_store, market_data/*   # transitional: retire onto market-data (T-1176)
  platform/       core/settings (all env reads), core/swr, logging_config, wealth_db -> per-context repositories
  # each context: api.py (router), services.py, domain.py, repository.py (its own tables / file)
```
Deleted rather than moved: the unused `/wealth/*` routes and their services, `/fno/analytics` with `src/engines`,
`services/ai_orchestrator` (move anything still needed to AIAD). All of these first need the 7-day telemetry check.

---

## 4. jobs (`batch_scheduler`, `replay_lab`, `data_quality`; compose `jobs`)

### 4.1 What it does today
- **Entry point:** `python -m batch_scheduler.loop` (compose.yaml:598). The loop runs `batch_scheduler.cli run` at its
  slots, plus hard-coded commands: ban list (`market_events.cli`), the Test-a-day worker (`replay_lab.sandbox.day_runs`)
  and the session recorder (loop.py:64-75).
- **Jobs (batches.yaml):** 29 modules, among them `replay_lab.backtest.cli` (3 jobs), `replay_lab.tools.{kite_archive,
  vix_history,scoreboard,fetch_*,catalogue,forward_paper_trial}`, `replay_lab.sandbox.candidates`, `replay_lab.backtest.{certify,stale_check}`,
  six `orchestrator.*` jobs, `insight_data.{archive,settle_reconcile}`, `signal_engine.outcomes`, `strategy_lab.user_replay`,
  `data_quality.reconcile_day` and `batch_scheduler.chain`.
- **Stores:** the jobs-state volume (runner state, chain summaries; T-1640), `replay_lab/data` (gate.sqlite3,
  alerts_replay.sqlite3, catalogue, caches).
- **Reads:** decisions stores (read-only copies), market-data over HTTP (`gateway_client`), signal_engine Parquet.

### 4.2 Problems
1. **Production jobs and one-off studies share one folder.** `replay_lab/tools` has 41 files and 9,571 lines: 12 are
   nightly or ingest jobs and the rest are studies. Studies with no batch entry, no test and only a README line:
   `tools/inspect_history.py` and `tools/reverse_engineer.py` (also listed in T-370 dead-code candidates). Studies used
   once for a written result: `late_trigger_study`, `stop_slippage_study`, `dte_floor_study` (no test),
   `opening_window_study`, `idea_rules_study`.
2. **Coupling to decisions.** replay_lab makes 143 in-process imports of `orchestrator`, with about 45 import-boundary
   exceptions (`JO`). This is by design (replaying the live rules), but there is no single facade: each study reaches
   into private decision modules (for example `orchestrator.inbox.Inbox._row` in sandbox/day_runs.py).
3. **Batch code sits in other services' packages** (`insight_data.archive`, `insight_data.settle_reconcile`,
   `signal_engine.outcomes`) and runs in the jobs container in-process.
4. **batch_scheduler.** It has its own calendar wrapper `ExchangeCalendar` (jobs.py:499, T-904 exception) and loop
   helpers (`session_day`, `recording_day`, loop.py:93-99). Its tests live in other packages (28 files in
   `orchestrator/tests`, 10 in replay_lab, 7 in tests/ops). `runner._run_one` is 182 lines (:405). There is a lazy cycle `chain <-> runner`.
5. **data_quality.** `coverage.py` has no caller (only a 2026-10 board-archive line). `reconcile_day` imports
   `signal_engine.{types,store,reconcile_sample}` (exception `JS`).
6. **Config read in many places.** `costs.yaml` is read by name in 38 files, `validation.yaml` in 30, `backtest.yaml` in 22,
   `signal_engine.yaml` in 15 (including 3 decisions files) and `instruments.yaml` in 12. There is no typed accessor per
   file (T-1192 gap).

### 4.3 Target structure
```text
mia/batch_scheduler/      scheduler/ (loop, runner, retry_policy, chain, blackout), config/ (jobs.parse_config,
                          LoopSchedule), tests/ (moved from orchestrator/tests)
mia/replay_lab/
  ingest/                 fetch_history, fetch_minute_history, fetch_universe, fetch_session_options, fetch_traded_contracts,
                          vix_history, cm_bhavcopy, fo_bhavcopy_iv, kite_archive, live_session_recorder, catalogue
  backtest/               (as is) engine split into modelled.py / real_option.py; data.py split into cache_read.py / fetch.py
  certification/          certify, approvals, manifest, gate_store, gate_rules, model_health, stale_check
  sandbox/                (as is: Test a day)
  selection/              (as is)
  engine_research/        from signal_engine (section 2.4)
  studies/                every *_study.py + study_common; finished studies with no batch get archived per T-370
  decisions_port.py       ONE facade over the orchestrator modules replay_lab uses (shrinks the JO exception list to one file)
mia/data_quality/         validators (as is); reconcile_day moves with engine_research
```
Making it work for any segment: `outcomes.py` labels long-premium trades only (its docstring says so). Add a
`PayoffModel` protocol with LONG_PREMIUM implemented and SHORT_PREMIUM / FUTURES reporting `UNSUPPORTED`. That is
analysis only, never execution.

---

## 5. Shared libraries

### 5.1 Findings
- **`market_schedule.py` (1,177 lines)** has five jobs: a YAML subset parser (:61-199), the schedule model and eras
  (:200-685), time anchors and session helpers (:686-930), the change-freeze holds (:931-1023), and loading, pinning
  and the `session_days.json` CLI (:1024-1177). It is the right owner, but each service still builds its own session-state
  answer from it:
  `insight_data/chain.py:80 market_session`, `server/src/services/market_state_service.py:62,135`,
  `signal_engine/service.py:51-121`, `signal_engine/collector.py:498-524`, `batch_scheduler/jobs.py:499`, and
  `batch_scheduler/loop.py:93-99`. These are the T-904 exceptions.
- **Three YAML readers:** `market_schedule.parse_yaml_subset` (:122; also used by `orchestrator/config_context.py:96`),
  `market_observability/settings.parse_simple_yaml` (:35) and `config_cache.parse_yaml` (:23).
- **The `IST` constant is defined 14 times** in this half alone, in three spellings
  (`timezone(+5:30)`, `timezone(+5:30, "IST")`, `ZoneInfo("Asia/Kolkata")`): insight_data history_days:52, kite:27, options:16;
  signal_engine bars:31, rules:21, service:32; server session_controller:26, broker_positions:37, chart_history:51,
  margins:32, market_state:24, wilder_indicators:33; batch_scheduler jobs:16, loop:51. `market_schedule.IST` is the owner.
- **`kite_limiter.py` (361 lines)** has one job (a budget per endpoint family, with lanes and usage). Fine as is.
- **`market_observability` (17 modules)** is the logging transport, but it also holds SQLite plumbing (`sqlite_pool`,
  `sqlite_migrations`, `compaction`, `archive`), web security (`web_guard`, `service_token`), versioning and page timing.
  The CLAUDE.md rule "SQLite connections only through connect_db() or Repository.connect()" has a second helper in the
  server (`server/src/services/wealth_db.py:90 connect_db`). There are 35 direct `sqlite3.connect(` calls in this half
  (replay_lab 23, server 4 incl. 1 docstring, insight_data 3, batch_scheduler 3, signal_engine 1, observability 1).
  Most are read-only `mode=ro` opens, which the rule does not clearly cover.
- **`market_contracts` (973 lines)** mixes inter-service contracts (`gateway_reads`, `alert_types`, `event_kinds`,
  `trades`, `aiad_client`) with domain maths (`indicators.py`, the one implementation) and Kite helpers (`kite_names`,
  `kite_session`, `kite_history`, `instrument_dump`). This is acceptable if the name is read as "shared domain"; the
  option maths of section 1.3 belongs here.
- **Service-wide stale-while-revalidate cache written twice:** `insight_data/chain.py:408-456` (async) and
  `server/src/core/swr.py` (threaded). Different concurrency models, so this is low priority.

### 5.2 Target
```text
mia/market_schedule/   __init__.py (the public API, same import name), model.py, anchors.py, freeze.py, cli.py;
                       session_state(now, segment) -> one shape (state, is_open, index_frozen, era, reasons) used by
                       every service, retiring the six adapters above. YAML parsing moves to config_cache.
mia/market_contracts/  options_math.py (bs_price, implied_vol, max_pain, pcr, walls: ONE rule each, parity-tested),
                       market_data_client.py (sync + async, from gateway_client + insight_data_client),
                       kite_session.read_session_credentials (from the two copies), instrument.py (section 5.3)
mia/market_observability/  logging only; sqlite_* / compaction / archive -> mia/shared_storage/; web_guard /
                       service_token -> mia/service_security/   (a large rename: one commit, all importers, guards updated)
```

### 5.3 A segment model for any market segment (placeholders without empty folders)
Add to `market_contracts/instrument.py`: `Segment` = EQ_CASH, INDEX_OPTION, STOCK_OPTION, INDEX_FUTURE, STOCK_FUTURE
(matching `market_schedule.SEGMENTS` CM_CAS / FO / INDEX for clocks); `Instrument(exchange, segment, underlying, expiry,
strike, right)`; `Exposure` = LONG_PREMIUM, SHORT_PREMIUM, LONG_FUTURE, SHORT_FUTURE. Services take an `Instrument`.
For a segment they do not support yet, they answer `UNSUPPORTED` (market-data already maps that to HTTP 409, api.py:28)
and carry the label. `instruments.yaml` rows gain a `segment` key. Option selling and futures stay decision support
only: no order call, ever.

---

## 6. Cross-cutting tables

**Lazy import cycles in scope (function-level imports counted):** `insight_data.{archive,snapshots}`,
`insight_data.{atm_api,signals_api}`, `signal_engine.{bars_read,service}`, `signal_engine.{collector,universe_rank}`,
`signal_engine.{backfill,replay_report,warmup}`, `batch_scheduler.{chain,runner}`, `replay_lab.backtest.{engine,incremental}`,
`src.services.{backtest,holding_analysis,market_data,signal_calibration,ticker_intelligence}_service`, and the 9 `src.controllers` modules.

**Duplicated logic (file:line pairs):**
| Logic | Copies |
| --- | --- |
| Kite session-file reader | insight_data/kite.py:131-151 = signal_engine/collector.py:101-121 |
| market-data client | insight_data/gateway_client.py:8,21 ~ server/src/services/insight_data_client.py:11,19 |
| max pain (rules differ) | insight_data/options.py:146; insight_data/signals.py:300; orchestrator/market_context.py:158; server/src/engines/max_pain.py:20 |
| Black-Scholes | insight_data/options.py:46; signal_engine/validation.py:106; orchestrator/ideas/options.py:20; orchestrator/option_guide.py:126 |
| PCR | insight_data/signals.py:316; orchestrator/market_context.py:97; server/src/engines/positioning.py:24 |
| session-state adapters | insight_data/chain.py:80; server/.../market_state_service.py:62,135; signal_engine/service.py:51-121; signal_engine/collector.py:498-524; batch_scheduler/jobs.py:499; batch_scheduler/loop.py:93-99 |
| YAML readers | market_schedule.py:122; market_observability/settings.py:35; config_cache.py:23 |
| SQLite connect helpers | server/.../wealth_db.py:90; market_observability/sqlite_pool.py; 35 direct connects |
| `_emit` log helper | 7 in signal_engine (section 2.3) |
| `IST` constant | 14 (section 5.1) |
| stale-while-revalidate cache | insight_data/chain.py:408; server/src/core/swr.py |

**Dead-code candidates (confirm with 7 days of live request telemetry or a batch log before deleting):**
insight_data/replay.py (+ test_t827_replay_service.py); insight_data `/ws/live`; signal_engine `/research` and `/orders/updates`;
server `/wealth/*` except `/wealth/backtest/*` (19 routes, 6 services); server `/fno/analytics` + `src/engines/` +
`fno_analytics_service.py`; server `services/ai_orchestrator/` (only finance, news_consolidation and zerodha import it;
check whether it does anything live); data_quality/coverage.py; replay_lab/tools/inspect_history.py and reverse_engineer.py.

---

## 7. Migration plan (small, reversible steps)

Rules for every step: one commit per step, by explicit path; the targeted tests of the area (docs/COMMANDS.md WSL pytest
form); `tests/ops/architecture` (owners, import boundaries, store mounts); `bash scripts/cleanup-check.sh`; no shims or
re-export aliases (retire means delete); and a revert of the single commit as the rollback. "This release" means a pure
move or split with no behaviour change, already covered by tests, and no NEW owners.yaml exception. Everything else is "later".

### Safe for this release
| # | Step | Files | Risk | Proof (tests) |
| --- | --- | --- | --- | --- |
| A1 | Move `insight_data/gateway_client.py` -> `market_contracts/market_data_client.py`; update its 7 replay_lab importers and `tests/ops/architecture/test_sandbox_no_kite.py`; **delete** the 7 `JI` import-boundary exceptions it makes stale (fo_bhavcopy_iv stays: it imports `insight_data.options`) | 1 move, about 9 edits, owners.yaml shrink | low: jobs image only | replay_lab/tests (fetch / catalogue / backtest data), tests/ops/architecture |
| A2 | Extract the identical session-file reader into `market_contracts/kite_session.read_session_credentials`; `insight_data/kite.py` and `signal_engine/collector.py` call it; delete both copies | 3 files | low; the collector picks it up at its next off-market feed deploy (T-2123) | insight_data/tests (kite credentials), signal_engine/tests (collector credentials) + one new test showing both callers give the same answer |
| A3 | Move the router aggregation out of `controllers/news_controller.py:77-84` into `api/routes.py` (today a 1-line re-export) | 2 files | low | server tests/test_api_endpoints.py (route table unchanged: compare `app.routes` paths before and after) |
| A4 | Split the pure helpers out of `insight_data/chain.py` (`serve_window`, `quiet_rows`, `build_is_final`, `completed_days`, `kite_time`, `tick_quote`, `equity_quote`, `label_chain`, `label_indices`, `last_session_*`, `oi_analytics_from_chain`, `active_strikes_from_chain`) into `insight_data/domain/chain_view.py`. **Leave `market_session` in chain.py**: it matches the calendar family, so moving it would need a new exception | chain.py, providers.py, snapshots.py, about 31 test references | low-medium: update monkeypatch targets in the same commit | insight_data/tests (all 52 files), orchestrator tests that import from chain |
| A5 | signal_engine: one `telemetry.py` `_emit`, deleting the 7 copies | 8 files | low; collector image on its next feed deploy | signal_engine/tests |
| A6 | Move the batch_scheduler tests from `orchestrator/tests` into `mia/batch_scheduler/tests` (tests only) | about 28 test files | low; check that the change-impact gate maps the new folder | the same tests pass from the new folder; `scripts/dev-gate.sh` lane |
| A7 | Delete files with no importer and no runtime effect, **only after the lead confirms**: `data_quality/coverage.py` (+ its test), `replay_lab/tools/inspect_history.py` and `reverse_engineer.py` (+ remove the inspect_history T-958 exception), `insight_data/replay.py` (+ its test) | 4-7 files, owners.yaml shrink | low (no caller); confirm T-827 is not wanted | the full test list for each package still collects; tests/ops/architecture |

### Later (behaviour changes, new exceptions, or several deploy lanes)
| # | Step | Why later | Proof needed |
| --- | --- | --- | --- |
| L1 | One option-maths module (`market_contracts/options_math.py`: max pain, BS, IV, PCR, walls) with ONE missing-OI and tie rule; delete the 4+4+3 copies | changes numbers on screen (ties and missing OI) | parity fixture tests for every caller, showing where the old rules differ; owner sign-off on the rule |
| L2 | `market_schedule.session_state(now, segment)`; delete the six adapters; delete the T-904 exceptions | touches every service image; labels must stay byte-identical | per-service snapshot tests of the state labels across a calendar fixture (regular, Muhurat 8 Nov 2026, holiday, unverified) |
| L3 | Move signal_engine offline modules -> `replay_lab/engine_research/` (batches.yaml `signal_engine.outcomes`, settings_registry refs, the variants T-958 exception path) | new jobs->signal_engine import exceptions need owner review; jobs and feed lanes both change | signal_engine + replay_lab tests; feed image file list no longer has the moved files |
| L4 | Split `service.Engine` and `collector.py` per section 2.4 | live tick path; deploys off-market only | signal_engine tests + a recorded-session replay (sandbox run_day) whose bars and signals are identical before and after |
| L5 | Split `InsightData` into services and adapters per section 1.4 | live quote path; cache semantics | insight_data tests + a timing probe (quotes/chain p95 unchanged) on the local copy |
| L6 | Server contexts per section 3.4; break the 5-module cycle; one settings module for all env reads; remove the pytest checks in production code | large; many routes | server tests (119 files) + route-table snapshot + Playwright smoke of the Portfolio and Tickers pages |
| L7 | Delete the dead-code candidates of section 6 (routes) | needs 7-day zero-hit telemetry | request-telemetry query showing zero hits; route-table test updated |
| L8 | Split `market_observability` (storage, security) and turn `market_schedule.py` into a package; one YAML reader | repo-wide import rename; feed_context.py names files | all service suites + tests/ops/architecture + a feed context build |
| L9 | replay_lab regroup (ingest / certification / studies) + a `decisions_port.py` facade | batches.yaml module paths + about 45 owners.yaml exception paths | runner `cli list` shows the same jobs; replay_lab tests; architecture guards |
| L10 | Segment model (`market_contracts/instrument.py`) and `UNSUPPORTED` answers for futures and option selling | new contract | DTO tests; no behaviour change for index and stock options |
