# Service structure review B: decisions, trades, web, AI (29 Oct 2026)

Owner request (29 Oct): "go through each service entirely to analyse, understand and structure things in modular
form". This is half B: **decisions** (`mia/orchestrator`), **trades** (`mia/trade_tracker`), the **web app**
(`mia/web`) and **AI** (`aiad`). Half A covers server, market-data, live-signals and jobs.

Read-only analysis of `develop` at 2286df63b. Nothing was changed, run against the live stack, or committed. Line
counts are `wc -l` on non-test source; function sizes and import cycles come from an AST pass over each package
(function-level imports counted separately from top-level ones). It builds on the 26 Oct service-level review
(`docs/reviews/2026-10-26-architecture-review.md`), which settled *which* services exist. This review is about the
structure *inside* each service.

## 0. Summary

| Service | Size (src / tests) | Top 3 problems | Safe in this release (pure moves) |
|---|---|---|---|
| decisions | 57.9 k / 65.4 k lines, 130 modules | (1) two god functions: `ideas/router.py` `build_router` is 1,815 lines and `api.py` `create_app` is 1,456 lines; (2) a 16-module import cycle hidden by 441 function-level imports; (3) the flat top level mixes 9 domains (ideas, alerts, backtest, journal/review, desk, NIFTY engine, ops, personal proxies, AI) | D1: move the router's pure view shapers into `ideas/read_views.py`. D2: one IST constant. D3: one tracker HTTP client (pure move of the fetch code) |
| trades | 8.2 k / 7.2 k | (1) `personal_trades.py` is 3,310 lines, with `PersonalTracker` holding 85 methods across 6 jobs; (2) it imports decisions modules in-process 9 times (risk_budget, stop_check, daily_budget, option_guide, provenance); (3) 5 private IST constants and repeated fill grouping | T1: move the pure rule and level functions (lines 252-1060) into `personal_rules.py` |
| web | 45.1 k lines, 15 pages, 9 route handlers | (1) three fetch and poll layers, plus 28 files that call `fetch(` directly; (2) about 12 rupee formatters and two "one age rule" modules; (3) giant components: `AccountsView.jsx` 1,557 lines, `PortfolioPage.jsx` 1,410 lines | W1: split `AccountCard` out of `AccountsView.jsx`. W2: split the holdings tables out of `PortfolioPage.jsx` (tests that read source text updated in the same commit) |
| AI (aiad) | 13.9 k lines, 60 test files | (1) `api/app.py` `create_app` is 980 lines with 48 routes, and three knowledge routes are served twice; (2) Ollama HTTP calls sit outside `providers/`; (3) storage bypasses its owner: a raw `sqlite3.connect` and callers using the private `_connect_db` | A1: move the duplicate UI knowledge routes and the service-client routes into `api/knowledge_routes.py` (no path change) |

**Rule for every step.** A move keeps every route path, response, store and config key. It updates every caller and
test import in the same commit, with no re-export shims, because "retire means delete". It changes no assertion. Three
things make even a pure move fail if they are forgotten:

1. **`docs/architecture/owners.yaml` exceptions are keyed by file path.** Moving a line that carries a fact (a foreign
   import, a calendar function, a `while True` worker, a foreign route) means editing that file. Only Claude does that,
   and the owner reviews it in the PR. Every step below chooses pieces that carry no fact.
2. **Some tests read source text.** There are 72 web tests with `readFileSync` and 12 or more Python tests that read
   `ideas/router.py` and similar files. Before any move, grep the old path and every moved name in `mia/web/tests`,
   `mia/*/tests` and `tests/ops`.
3. **Tests patch module attributes.** There are 40 `monkeypatch.setattr` calls on `ideas/router.py`, for example
   `MONITOR_REUSE_SECONDS` 13 times. A patched name must stay in the module that reads it.

---

## 1. Decisions (`mia/orchestrator`)

### 1.1 What it does today

- **Entry point.** `main.py` (21 lines) calls `api.create_app()`. That function is the composition root: it builds the
  repository, `IdeaStore`, `IdeasService`, `DecisionEvents` (the SSE bus), the supervisor and about 35 routers.
- **Routes.** There are 45 inline `@app` routes in `api.py`: health and readiness, decision, history, replay, ban list,
  market indices and quotes. There are about 160 more in the router modules. `ideas/router.py` alone has 25 (ideas,
  inbox, approve and reject, monitor, links, process notes). Everything is under `/api/orchestrator/`, except two
  `/api/market/*` exceptions (owners.yaml:437-438, T-1251).
- **Background tasks.** These are supervisor workers, spawned in `api.py` lines 224-265: `deliver_equity_handoffs`,
  `operations_probe`, `lapse_sweeper`, `capital_snapshot`, `decision_scheduler`, `loop_watchdog`, `ideas_worker`
  (scans, staged and option lanes, stop watch), `picks_board`, `early_exit_worker`, `observed_outcomes`,
  `market_context_warm` and `contract_facts`.
- **Stores.** Everything lives in one `orchestrator.sqlite3`, with about 75 tables created from **24 modules**. For
  example, `ideas/store.py` creates 18 tables, `storage.py` 9 and `ideas/persistence_migrations.py` 12. A second store
  is the side store `orchestrator-observability.sqlite3` (`side_stores.py`). It also reads the `replay_lab` ledgers and
  gate store in-process (48 imports), `batch_scheduler` state (13), `market_events` (5), `insight_data` (2) and
  `strategy_lab` (2).
- **Calls out.**
  - market-data over HTTP: quotes, chain and candles (`adapters/insight.py`, `providers.py`, `ideas/liquidity.py`).
  - trades over HTTP: **9 call sites in 7 files** (see 1.3).
  - AIAD: `desk_ai_router.py`, `aiad_validation.py` and `aiad_text.py`.
  - the server: health and margins.

### 1.2 Internal modules by domain (lines)

| Domain (proposed) | Today's files | Lines |
|---|---|---|
| ideas engine: scan, lanes, levels, lifecycle, store | `ideas/` (54 files) | 22,296 |
| ops and read models for System: operations, ops board, batch health, status, storage, restart, settings, perf, supervisor | 15 top-level files | 5,179 |
| alerts: one alert service, budget, acks, history, review, candidates, inbox | `alerts/` + 11 top-level `alert_*`/`inbox` files | 4,793 |
| NIFTY decision engine: engine, pipeline, direction, regime, forecast, providers, storage, risk, replay, adapters, scheduler, nifty context | 15 files | 4,690 |
| journal and review: journal, review, day review, personal day review, session outcomes, paper ledger/replay/scores, held track, tuning | 12 files | 4,250 |
| personal proxies and risk display: personal_* routers, risk budget, daily budget, guardrails, exposure, capital | 9 files | 2,489 |
| desk: desk_day, desk_watch(+router), desk_ai_router, ideas/desk_* | 6 files | 2,210 |
| backtest gate: gate, freshness, summary, version watch | 4 files | 1,776 |
| API composition | `api.py`, `main.py` | 1,583 |
| AI glue | `desk_ai_router.py`, `aiad_*` | 1,124 |

**Largest files.** These are `ideas/router.py` 2,565; `ideas/store.py` 2,275; `ideas/service.py` 2,058;
`ideas/monitor.py` 1,941; `api.py` 1,562; `ideas/liquidity.py` 1,247; `ideas/picks.py` 1,104;
`ideas/backtest_gate.py` 1,103; `alerts/service.py` 985; `alert_review.py` 984.

**Largest functions.**

| Lines | Function | Note |
|---|---|---|
| 1,815 | `ideas/router.py:751 build_router` | 25 routes plus about 60 nested helpers, including the approval policy `approval_decision` (:1335, about 105 lines) and the annotation pipeline `_annotate_rows` (:1606, 276 lines) |
| 1,456 | `api.py:107 create_app` | |
| 399 | `pipeline.py:176 run_analysis` | |
| 368 | `desk_ai_router.py:233 build_router` | |
| 320 | `ideas/store.py:710 save_ideas` | |
| 315 | `signal_router.py:235 build_router` | |
| 251 | `engine.py:97 create_decision` | |
| 224 | `ideas/backtest_gate.py:162 evaluate` | |
| 213 | `ideas/monitor.py:1589 _monitor_read` | |
| 200 | `direction.py:68 _determine_direction` | |

**God classes.**

- `IdeasService` (`ideas/service.py:279`): 1,780 lines and 66 methods. It holds the scan, the slow pass, the staged
  pass (163 lines), the option lane, the stop watch and the worker.
- `IdeaStore` (`ideas/store.py:365`): 1,911 lines and 69 methods. One class covers scans, ideas, events, position
  links, notify log, quarantine, conflicts, side cap and handoffs, which together are 18 tables.

**Import cycles.** Top-level imports have no cycle. With function-level imports counted (441 of the 873 edges),
there are six cycles:

- **16 modules:** `ideas.service`, `ideas.store`, `ideas.monitor`, `ideas.backtest_gate`, `ideas.journal`,
  `ideas.liquidity`, `ideas.early_exit`, `ideas.stop_watch`, `ideas.plain_facts`, `ideas.persistence_migrations`,
  `alerts.service`, `alerts.feed`, `alerts.ops_facts`, `inbox`, `aiad_validation`, `aiad_text`.
- `alert_candidates`, `alert_review`, `paper_replay`, `paper_scores`, `tuning_decisions`.
- `batch_health`, `operations`, `ops_board`.
- `held_track` and `paper_ledger`.
- `ideas.ban_gate` and `ideas.risk_gate`.
- `ideas.messages` and `ideas.staged`.

The lazy imports work at runtime, but they hide the layering. The store, the service and the alert service all
reach into one another.

**Modules with more than one job.**

- `ideas/router.py` has four:
  - read-model shaping at lines 82-633: `desk_view`, `alerts_view`, `list_row`, `desk_row`, `project`,
    `render_monitor`;
  - approval policy at :1335;
  - the annotation pipeline at :1487-1950;
  - personal position links at :2343-2535 (adopt, enter, skip, unlink).
- `ideas/monitor.py` has three: the lapse sweeper, the link bookkeeping and the `/monitor` read model.
- `api.py` is the composition root, but it also holds 45 routes and the worker definitions.
- `signal_router.py` is a router that also creates the `engine_signals` table.

### 1.3 Duplicated logic

| What | Copies (file:line) |
|---|---|
| IST zone | **Two "one" constants disagree in type:** `mia/market_schedule.py:44` is a fixed offset named "IST", while `orchestrator/clock.py:31` is `ZoneInfo`. There are also 18 private copies in decisions: `alerts/model.py:18`, `alert_budget.py:16`, `ban_list.py:95`, `budget_report.py:30`, `candles.py:27`, `config_snapshot.py:18`, `data_integrity.py:34`, `desk_ai_router.py:36`, `guardrails.py:25`, `http_perf.py:29`, `ideas/series.py:8`, `option_guide.py:32`, `personal_closed_router.py:27`, `personal_day_review.py:33`, `replay.py:14`, `session.py:18`, `settings_overview.py:38`, `storage_view.py:33`, `system_status.py:39`. Inline copies: `api.py:479`, `stop_check.py:49`, `alert_budget.py:73`, `providers.py:56`/`:132`, `forecast.py:13`, `insight_options.py:71`, `option_charts.py:39`. No code depends on `tzname`/`%Z` (checked), so making one constant changes nothing. |
| HTTP client for trades (each repeats loopback check, timeout and error mapping) | `ideas/router.py:1239`, `ideas/router.py:2204`, `ideas/monitor.py:849`, `personal_closed_router.py:45`, `personal_summary_router.py:146`, `personal_prices_router.py:31`, `risk_budget_router.py:142` and `:174`, `pipeline.py:621`, plus the health probe at `api.py:790`. `getattr(config, "trade_tracker_url", None)` appears 16 times in `api.py`. |
| Table DDL defined twice | `alert_acks` at `alert_acks.py:138` and `ideas/persistence_migrations.py:22`; the index `idx_alert_acks_at` exists only in the first, so the two have already drifted. `alert_history`, `alert_history_marks` and `ui_prefs` at `alert_history.py:139/156/163` and `persistence_migrations.py:27/34/38`. `idea_position_links` at `ideas/store.py:33` and `persistence_migrations.py:114`. |
| Segment rule | `inbox.py:32 segment_of` (by category) and `ideas/ranking.py:42 idea_segment` (by `kind == "OPTION"`). The literal `"OPTION"` appears 437 times across decisions and trades. |
| AI output guard | `desk_ai_router.py:68-72` (approve, sizing and execution wording) duplicates `aiad/src/aiad/intelligence/safety.py:79-85` (trade instruction, advice, prediction). |
| Gate verdict, server against web | The server decides approvability in `ideas/router.py:1335 approval_decision`. The web re-derives the verdict in `mia/web/lib/desk-logic/desk-format.js:148 gateVerdict`: it turns a server PASS into UNAVAILABLE when any check is unavailable. |
| Tracker P&L | Handled correctly: `pnl_contract.py` only copies the tracker's contract (`trade_tracker/fills_basis.py:617`). Keep it that way. |

**Config read in many places.**

- `risk.yaml` is opened by literal path in 12 files across two services: `alert_budget`, `config_context`,
  `ideas/levels`, `ideas/picks`, `ideas/risk_gate`, `ideas/router`, `option_guide`, `release`, `risk`,
  `settings_overview`, `trade_tracker/order_history` and `trade_tracker/personal_trades`.
- `ideas.yaml` is opened in 6 files and `alerts.yaml` in 5.
- 16 files call `yaml.safe_load` directly, while only 22 use `config_cache`.

**Dead or retiring code.** No unimported module was found. Two areas are retiring:

- **The NIFTY decision engine** (`engine.py`, `pipeline.py`, `direction.py`, `regime.py`, `forecast.py`,
  `providers.py`, `storage.py`, `risk.py`, `replay.py`, `adapters/`, about 4.7 k lines). Its own docstring says it
  "no longer has an entry purpose of its own" (`nifty_context.py`). Today it only feeds the NIFTY context card and the
  desk watch. Whether to keep it is an owner decision, so it is a later step.
- **Old field aliases** that `pnl_contract.py` keeps alive for older readers.

### 1.4 Target structure

Use the same four layers in every Python service: **domain** (pure rules, no I/O and no clock except a `now`
argument), **application** (use cases and workers that coordinate domain and adapters), **adapters** (SQLite
repositories and HTTP clients to other services), and **api** (FastAPI routers that parse, call one use case and
shape the response). Every module answers to one owners.yaml domain.

```text
mia/orchestrator/
  api/            app.py (composition root only: build adapters, use cases, include routers, spawn workers)
                  routers/ ideas.py inbox.py monitor.py links.py alerts.py desk.py review.py backtest.py ops.py ...
                  views/   read_views.py (desk/alerts/monitor shaping, today router.py:82-633), monitor_cache.py
  domain/
    segments/     segment.py: Segment {EQUITY_CASH, OPTION_BUY, FUTURES*, OPTION_SELL*} + SegmentPolicy registry
                  (* placeholders: policy class exists, returns NOT_SUPPORTED; no rule, no value until a primary
                  source is cited, D-004)
    ideas/        families, levels, lifecycle, staged/intraday/equity lane rules, ranking, direction arbiter
    gates/        risk_gate, ban_gate, backtest_gate (verdict maths), paper_only, approval_policy
                  (today router.py:1335)
    alerts/       model, kinds, budget (today alert_budget.py), facts
    review/       journal, review, day review, outcomes, paper scores (pure parts)
    nifty/        direction, regime, forecast (if kept)
  application/
    scan.py staged_pass.py option_lane.py stop_watch.py   (today IdeasService, split by pass)
    approve.py  (approve/reject use case, today router.py:1975-2113)
    alert_service.py  (the one creator, today alerts/service.py)
    workers.py  (each supervisor worker's loop, today api.py:150-265)
  adapters/
    store/        ideas_repo.py events_repo.py links_repo.py notify_repo.py ... (IdeaStore split by table group)
                  schema.py: the ONE migration list for orchestrator.sqlite3 (all ~75 tables, numbered)
    tracker_client.py   the one HTTP client to trades (replaces 9 copies)
    market_data_client.py  (today adapters/insight.py + providers.py quote parts)
    aiad_client.py      (today desk_ai_router transport)
    research.py         the one in-process door to replay_lab / batch_scheduler (shrinks the RL/BS exception lists)
  config.py       the one typed reader per config file (risk, ideas, alerts), on config_cache
```

**Segment-generic placeholders.** Today a segment is decided either by category or by `kind == "OPTION"`, in two
places. The target is one `Segment` value on every idea and position, plus a `SegmentPolicy` with the hooks every lane
and gate calls:

- `levels(…)`
- `costs(…)`, which reads `option_charges` or costs.yaml
- `margin_facts(…)`
- `exit_rules(…)`
- `display_name(…)`

`OPTION_BUY` and `EQUITY_CASH` wrap today's code. `FUTURES` and `OPTION_SELL` exist as classes that return
`NOT_SUPPORTED` and are UNVALIDATED in the settings registry, so adding futures or option selling later means writing
one policy, not touching 437 string checks. The `Segment` enum and the policy interface (not the rules) belong in
`market_contracts` so that trades and the web read the same vocabulary.

### 1.5 Migration steps

Each step is one commit. It is undone with `git revert` and has no data migration unless the table says so.

| # | Step | Files | Risk | Proof (targeted tests, `docs/COMMANDS.md`) | This release? |
|---|---|---|---|---|---|
| D1 | Move the pure view shapers from `ideas/router.py:82-633` (`actionable_row` … `_monitor_idle`, `_TTLCache`) into `ideas/read_views.py`. The router imports them by name. The Pydantic models and `per_call_inputs` (:731, which imports `replay_lab`) stay. Update tests that use `ideas_router.desk_view` / `desk_row` / `desk_trim` / `project` / `shape_monitor` / `backtest_summary` / `render_monitor` / `alerts_view` to import the new module. | `ideas/router.py`, new `ideas/read_views.py`, about 8 test files | low: there are no monkeypatch targets in that block, and it carries no owners.yaml fact | `test_t566_monitor_desk_diet.py`, `test_t1565_list_deltas.py`, `test_t1564_read_etags.py`, every test importing `orchestrator.ideas.router`; `tests/ops/architecture` | **yes** |
| D2 | One IST constant: `clock.IST = market_schedule.IST` (or the reverse, after checking `ZoneInfo`-only uses such as `.key`), and replace the 18 private constants and inline copies with `from orchestrator.clock import IST` | 20 files | low: the offset is the same and nothing reads `tzname` (checked); some fixed-offset tests compare `isoformat`, which is unchanged | the whole `orchestrator/tests` time tests (`-k "clock or session or ist or schedule"`), `test_t1641_special_sessions_everywhere.py`, architecture guards | **yes** (one commit, decisions only) |
| D3 | One `adapters/tracker_client.py` with `get_positions(status)`, `get_trades(day)`, `get_prices()` and `get_risk_day()`, keeping today's timeouts and error tuples exactly. Replace the 9 call sites. | `ideas/router.py`, `ideas/monitor.py`, `personal_*_router.py` (3), `risk_budget_router.py`, `pipeline.py` | medium: each copy maps errors a little differently, so first diff the copies and keep a per-call `error_label` | `test_t1323_day_review.py`, personal_* router tests, `risk_budget` tests, monitor tests | **yes, but only if** the diff shows identical behaviour. Otherwise it is later work with a ticket. |
| D4 | One schema list: delete the duplicate DDL in `alert_acks.py:138` and `alert_history.py:139-166` so `persistence_migrations` owns it, and add `idx_alert_acks_at` as migration N+1 | 3 files | medium: changes startup schema creation on old databases | `test_t948_*` (startup schema), alert acks and history tests, a copy of the live DB opened read-only | later (next release) |
| D5 | Split `api.py create_app`: move each group of inline routes (health and readiness, decision/history/replay, ban list) into `api/routers/*.py` and the worker bodies into `application/workers.py` | `api.py` plus new files; owners.yaml (the api.py WORKER and route exceptions move) | medium: closures over `app.state` and owners.yaml edits | 514 test files touch `create_app`; a health probes test; architecture guards | later |
| D6 | Split `ideas/router.py` by resource: `inbox.py` (approve/reject plus `approval_decision` moved to `domain/gates/approval_policy.py`), `monitor_routes.py` (plus the `MONITOR_*` constants, retargeting the 26 monkeypatch calls), `links.py` | router plus about 40 tests | medium: patch targets move | all the router tests listed above | later |
| D7 | Split `IdeaStore` into repositories by table group, sharing one connection factory; `IdeasService` passes become application modules | store, service, about 90 test files | high: the most-imported code | full decisions suite in the release gate | later, over several releases |
| D8 | Break the 16-module cycle: the store depends on nothing above it, and `alerts.service` receives facts instead of importing `ideas.monitor`/`journal` | after D7 | high | full suite | later |
| D9 | `Segment` + `SegmentPolicy` in `market_contracts`, with the two segment rules (`inbox.py:32`, `ranking.py:42`) answering through it | new contract plus 2 callers first | medium | segment tests, inbox/ranking tests | later |
| D10 | Owner decision: keep, shrink or retire the NIFTY engine (4.7 k lines) | — | — | — | owner decision |

---

## 2. Trades (`mia/trade_tracker`)

### 2.1 What it does today

- **Entry point.** `api.py:86 create_app` (282 lines) starts the supervisor (it imports `orchestrator.supervisor`,
  owners.yaml TO) and the workers: `PersonalTracker.worker` (session, local and off-hours passes),
  `order_updates_worker`, `live_ticks` and the outbox delivery.
- **Routes.** There are 24: `/api/trades`, `/api/equity-ideas` (MIA's own tracked setups), `/api/tracker/*` (risk-day,
  outbox, status, performance, analytics, manual trades) and `/api/tracker/personal/*` (positions, prices, day, trades,
  plan, idea link, sync).
- **Stores.** These are the tracker DB (`storage.py`, `migrations.py`, `personal_migrations.py`, `manual_trades.py`,
  `trade_advice.py`), and fills read-only (`carry_repair.connect_ro`).
- **Calls out.** The server for Kite positions, fills and GTTs (read-only); decisions `POST /api/orchestrator/levels`
  and the inbox (events are PERSONAL_TRADE); and decisions code in-process (9 imports). `console_compare.py` imports
  the server's `wealth_db` and is an ops CLI.

### 2.2 Internal modules

| File | Lines | Job |
|---|---|---|
| `personal_trades.py` | 3,310 | the user's broker positions against MIA rule levels (see below) |
| `fills_basis.py` | 685 | legs from fills, the P&L contract (the one owner of leg P&L) |
| `analytics.py` (+ router) | 583 | performance and behaviour stats; `behaviour` alone is 136 lines |
| `order_history.py` | 523 | order updates |
| `storage.py` + `migrations.py` + `personal_migrations.py` | 650 | schema |
| `live_ticks.py` | 469 | prices from the Kite stream |
| `console_compare.py`, `carry_repair.py` | 666 | ops tools (CLI / `scripts/repair_carried_legs.py`) |

`PersonalTracker` (`personal_trades.py:1062-3241`) has 85 methods covering six jobs:

1. broker reads: `_fetch_positions`, `_fetch_fills`, `_fetch_gtts`, `sync_once` (77 lines);
2. leg assembly and carry: `_legs` (105), `_overlay_leg`, `_mark_carried_in`, `_repair_closed`, `_reconcile_observed_records`;
3. checks and events: `_apply` (82), `_check` (82), `_watch_lost*`, `_time_check`, `_profit_steps`, `deliver_pending`;
4. plans and levels: `set_plan`, `_ensure_levels`, `_levels`;
5. risk display: `_risk_inputs`, `_stop_near_inputs`, `_day_budget`, `_risk_now`;
6. views: `_view` (113), `_closed_view`, `_day_net`, `positions`, `closed_trades`.

The module level (lines 252-1060) holds about 45 pure rule and level functions, such as `verdict_for`, `sizing_for`,
`advisory_rules`, `closed_rule_review` (95), `peak_give_back`, `stop_in_force`, `level_sources` and `own_plan`.

**Cycles.** `personal_trades`, `order_history` and `live_ticks` form a cycle through function-level imports.

**Duplicated logic.**

- Fill grouping by contract: `personal_trades.py:1447-1449` and `fills_basis.py:121-123 build_legs`.
- IST constants in five files: `analytics.py:24`, `carry_repair.py:31`, `console_compare.py:28`, `fills_basis.py:31`,
  `manual_trades.py:22`. `market_schedule.IST` is importable without crossing a service boundary.
- `risk.yaml` is opened directly in `order_history.py` and `personal_trades.py`.
- Decisions rules run in-process: `risk_budget` :2044, `stop_check` :2062, `daily_budget` :2163/:2180/:3058,
  `option_guide` :2273/:2293/:3047, `provenance` :92.

**Two trade models.** `/api/trades` (MIA's own setups, `tracked_setups`) and the personal positions are separate
models with separate views. That is fine as long as each is labelled, but they should share one leg/P&L basis
(`fills_basis`).

### 2.3 Target structure

```text
mia/trade_tracker/
  api/        app.py (composition only), routers/ personal.py trades.py manual.py analytics.py health.py
  domain/     rules.py (today personal_trades.py:252-1060), legs.py (fills_basis leg + P&L contract),
              checks.py (stop/time/profit/watch-lost rules, pure, take `now`), carry.py
  application/ sync.py (sync_once + reconcile), events.py (_apply/_check -> outbox), plans.py, views.py, workers.py
  adapters/   broker_reads.py (server positions/fills/GTT), decisions_client.py (levels + inbox + the risk/stop/option
              facts it now imports in-process), store/ (storage + migrations, one list), live_ticks.py
  tools/      -> move console_compare.py + carry_repair.py to scripts/ (ops owner), as owners.yaml TS/TR suggest
```

The in-process decisions imports (owners.yaml TO, T-1250) are the real boundary problem. There are two ways out, and
the owner should choose because each moves a rule owner:

- **(a)** Decisions serves `risk_budget`, `stop_check`, `daily_budget` and `option_guide` facts over HTTP, and trades
  calls them through `decisions_client`.
- **(b)** The pure parts move to `market_contracts` and become shared rules.

### 2.4 Migration steps

| # | Step | Files | Risk | Proof | This release? |
|---|---|---|---|---|---|
| T1 | Move the pure module-level functions `personal_trades.py:252-1060` (`_num` … `positions_signature`, excluding the calendar functions at 177-250, which carry T-904) into `personal_rules.py`. `personal_trades` imports them by name. `_CONFIG_DIR` keeps the same `parents[1]`. | 2 files plus test imports | low: the only monkeypatch targets in this module are `market_open` and `quiet_since`, which stay, and the moved block has no foreign import | `trade_tracker/tests` (whole folder, about 7 k lines, a few seconds), `tests/ops/architecture` | **yes** |
| T2 | IST: import `market_schedule.IST` in the 5 files | 5 | low | trade_tracker tests | **yes** (with D2) |
| T3 | `_legs` uses `fills_basis.build_legs` grouping | 1 | medium: sort order differs (build_legs sorts by `at`, trade_id) | leg tests, carry tests | later |
| T4 | Split `PersonalTracker` into sync, events, views and plans collaborators (one class per job, sharing the store) | 4 new files, about 40 tests | medium/high | full trades suite | later |
| T5 | Remove the in-process decisions imports through choice (a) or (b) | trades plus decisions, owners.yaml TO | high | both suites | later (owner choice) |
| T6 | Move `console_compare.py` and `carry_repair.py` to `scripts/` (ops) | 2 plus 1 script plus owners.yaml TS/TR | low | their tests | later (owners.yaml edit) |

---

## 3. Web app (`mia/web`)

### 3.1 What it does today

- **Pages.** There are 15 App Router pages. They are already thin (the largest is `kite-callback`, 82 lines; most are
  under 30) and compose feature components under `components/<feature>/`.
- **Front door.** `lib/front-door-routes.json` is the one route table. `lib/front-door.cjs` (75 lines) feeds the
  `next.config.js` rewrites, `middleware.js` (95) and the route handlers. Writes go through
  `app/api/service-write/[backend]/[...path]`, which attaches the service token server-side. Non-owner reads go
  through `app/api/private-read` with `lib/owner-private.mjs`. This part is coherent and small; keep it as it is.
- **Route handlers (9).** Broker credentials and login, development board, market-insight relay, private-read,
  service-write, and shell health, machine and stream.
- **Data.** `hooks/query-core.ts` plus 17 domain hooks (React Query), `lib/use-live-query.js` + `lib/data-hub.js` +
  `lib/get-json.js` (one leader tab per browser), `lib/desk-logic/desk-poll.js` (the Desk's own poller) and
  `lib/api-client.js` (754 lines).
- **Shared UI.** `components/ui/*` (React primitives) and `lib/ui-core/*` (pure ES modules: age, money, plain-words,
  fact-format and layout).
- **Desk logic.** `lib/desk-logic/*` has 15 UMD/CommonJS IIFE modules (6,386 lines). They are pure (no DOM) and form
  an acyclic `require` graph, and React imports them through `components/desk/desk-core.js`.

### 3.2 Largest files

| File | Lines | Note |
|---|---|---|
| `components/system/AccountsView.jsx` | 1,557 | `AccountCard` is 405 lines, `AccountsView` 1,066 |
| `components/portfolio/PortfolioPage.jsx` | 1,410 | the page itself is about 800 lines, plus five exported tables and forms |
| `lib/desk-logic/desk-rows.js` | 1,301 | |
| `lib/desk-logic/desk-model.js` | 1,286 | |
| `components/StockAnalysisModal.jsx` | 991 | at the root of `components/` |
| `components/personal/model.js` | 822 | |
| `lib/api-client.js` | 754 | |
| `lib/desk-logic/desk-review.js` | 698 | |
| `components/market-insight/Questions.jsx` | 696 | |
| `components/chart/LiveChart.jsx` | 647 | |

**Two module systems.** `desk-logic` is CommonJS IIFE (`require`, `module.exports`), while `ui-core` is ESM.
`desk-day.js` even `require`s `../../../config/idea_carry.json`, so the web reads `mia/config` directly.

### 3.3 Duplicated logic

| What | Copies |
|---|---|
| Rupee formatting | `lib/ui-core/money.js` (the intended one) and copies at `desk-logic/desk-format.js:22`, `desk-watch.js:16`, `desk-day.js:345`, `desk-review.js:38`, `backtesting/model.js:12`, `chart/chart-kpis.js:10`, `dashboard/model.js:36`, `ManualTradeJournal.jsx:25`, `market-insight/lib/format.js:15`, `settings/model.js:244`, `StockAnalysisModal.jsx:130`. They round and sign differently, so this is not a pure move. |
| Age wording | `lib/ist-format.js:55 ageLabel` / `:118 ageText`, `lib/ui-core/age.js ageOf` (both call themselves "the one rule"), `components/personal/model.js:76 ageText`, `components/session/model.js ago` |
| Fetching and polling | React Query hooks (`hooks/query-core.ts`), `use-live-query` + `data-hub`, `desk-poll.js`, and 28 files calling `fetch(` directly (e.g. `useGlobalAlerts.js`, `DeskTools.jsx`, `useDeskActions.js`, `PortfolioPage.jsx`, `AccountsView.jsx`, `Session.jsx`, `SystemHealth.jsx`, `BatchWorkspace.jsx`, `ResearchWorkspace.jsx`). 16 files use `setInterval`. |
| Gate verdict | `desk-format.js:148 gateVerdict` re-derives what the server decides (`ideas/router.py:1335`). The server should send the final display verdict. |
| Tracker formatting | `lib/personal-trades.js` (363) and `components/personal/model.js` (822) |

### 3.4 Target structure

```text
mia/web/
  app/<route>/page.jsx          composition only (already true)
  app/api/**/route.js           controllers (already thin; keep)
  features/<feature>/           desk, alerts, personal, portfolio, system, session, chart, market-insight, backtesting,
    components/                 React views
    model/                      pure view models (today components/<f>/model.js, lib/desk-logic/* for desk)
    client/                     the feature's queries (one hook per endpoint on hooks/query-core)
  shared/
    ui-core/                    pure formatters: money, age, ist, plain-words, fact-format (ONE of each)
    ui/                         React primitives (today components/ui)
    platform/                   transport (backend-transport, get-json, data-hub, front-door), telemetry, poll-cadence
```

**Segment-generic placeholder.** Each card reads `segment` and a display policy from
`shared/ui-core/segment-words.js`, which lists EQUITY_CASH, OPTION_BUY, FUTURES and OPTION_SELL, the last two showing
"not supported yet", and does no maths (`test_ui_no_domain_math.py`).

### 3.5 Migration steps

| # | Step | Files | Risk | Proof | This release? |
|---|---|---|---|---|---|
| W1 | Split `AccountCard` + `BrokerBadge` (`AccountsView.jsx:65-490`) into `components/system/AccountCard.jsx` | 2, plus `t1057-shared-palette.test.js:8` and `ui-list-7oct.test.jsx:59` (they read the source) | low | those 2 Vitest files, `settings-page.test.jsx`, `e2e/t1068-system-kite-login.spec.ts` (targeted Playwright) | **yes** |
| W2 | Split the exported `HoldingsSummary`, `HoldingsTable`, `KiteHoldingsTable`, `KiteHoldingsBody`, `KiteAllocation` and `AddRowForm` out of `PortfolioPage.jsx` into `components/portfolio/holdings-tables.jsx`. The T-904 calendar fact stays in `PortfolioPage.jsx`, so check which function carries it first. | 2 plus importers | low/medium (owners.yaml path) | portfolio Vitest files, guards | **yes**, if the T-904 function stays put; otherwise later |
| W3 | Move `StockAnalysisModal.jsx`, `StockDecisionPanel.jsx` and `ManualTradeJournal.jsx` from the root of `components/` into their feature folders | 3 plus importers | low | their tests, `next build` | later (cosmetic) |
| W4 | One money formatter: callers move to `ui-core/money.js` with named variants (`signedWhole`, `exact2`) that reproduce each current output | 12 | medium (output changes if a variant is wrong) | a Vitest table of every current output, written before the change | later |
| W5 | One age rule: `ist-format.ageLabel` delegates to `ui-core/age.js` | 4 | medium | `t1524-one-age-rule.test.js` | later |
| W6 | Direct `fetch(` callers move to feature hooks on `query-core` | 28 | medium | per-feature e2e on mocked data | later, one feature per release |
| W7 | Server sends the display verdict, and `gateVerdict` is deleted | decisions plus web | medium | desk tests, `test_t566` | later |
| W8 | Convert `desk-logic` to ESM under `features/desk/model` | 15 plus the node tests in `mia/tests/test_desk_*.js` | medium (the Node test runner loads them with require) | node tests plus Vitest | later |

---

## 4. AI (`aiad`)

### 4.1 What it does today

- **Entry point.** `aiad/src/aiad/api/app.py:128 create_app` (980 lines, 48 routes under `/v1/`).
- **Packages.**
  - `core/` (1,848 lines): the coding-assistant half (agent, patching, apply, trials, doctor, chat).
  - `intelligence/` (2,497): market explain/ask, trade desk, safety, grounding, MIA connector.
  - `knowledge/` (1,470): store, search, intake, evaluation.
  - `news/` (1,251), `reference/` (430), `cli/` (852), `providers/` (602, Ollama),
    `hardware/` (646), `storage/` (639), `context/` (607), `tools/` (450).
- **Stores.** The AIAD DB (`storage/db.py`), the knowledge DB (`knowledge/store.py`) and the repository index
  (`context/repository.py`).
- **Calls out.** Ollama on loopback; decisions (read-only allowlist, `intelligence/connectors/mia.py`, 9 paths);
  optional Claude/Codex CLIs on opted-in machines.
- **Called by.** Decisions `desk_ai_router.py` (explain, ask, debrief), the web `/ai` pages, and MIA's jobs loop
  (knowledge intake).

### 4.2 Problems

- **Largest functions.**

  | Lines | Function |
  |---|---|
  | 980 | `api/app.py:128 create_app` |
  | 175 | `context/repository.py:338 index` |
  | 151 | `knowledge/store.py:362 ingest_document` |
  | 149 | `knowledge/store.py:703 search_knowledge` |
  | 142 | `intelligence/runner.py:72 _run_intelligence` |
  | 129 | `core/agent.py:167 propose_patch` |

- **Routes served twice.** `/v1/knowledge/search` (`app.py:488`) duplicates `/v1/data/knowledge/search` (`:793`), and
  the same goes for documents (`:798`) and metrics (`:506` and `:802`). One set is for service clients
  (`client_guard`, capability check, call log) and the other is for the UI (`guard`). The handlers are the same.
- **Ollama outside `providers/`.**
  - `api/model_warm.py:46` `GET /api/ps` duplicates `providers/ollama_discovery.py:205`.
  - `core/warm.py:148` `POST /api/generate` sits beside `providers/ollama_provider.py:132` `/api/chat`.
  - The default endpoint literal appears again at `knowledge/evaluation.py:149` and `core/doctor_guide.py:81`.
- **Storage bypass.**
  - `context/repository.py:180` uses a raw `sqlite3.connect`; CLAUDE.md requires a WAL + busy_timeout helper.
  - `knowledge/intake.py:32-113` and `api/app.py:643` call the private `store._connect_db`.
- **Cycles.** `core.local_run`, `core.warm` and `providers.ollama_provider` form one; `cli.main` and
  `core.doctor_guide` form another.
- **Two-way coupling with decisions.** Decisions calls AIAD, and AIAD calls back into decisions for evidence through
  `connectors/mia.py` and knowledge intake. AI wording lives on the MIA side too: `desk_ai_router.py` is 600 lines and
  has its own second guard at :68-72. CLAUDE.md says new AI features go to AIAD.
- **Two products in one package.** These are the coding assistant (`core`, `cli`, `tools`, `context`) and market
  intelligence (`intelligence`, `knowledge`, `news`, `reference`). They share providers, hardware and storage.

### 4.3 Target structure

```text
aiad/src/aiad/
  api/        app.py (composition), routes/ health.py models.py chat.py coding.py intelligence.py market.py
              knowledge.py (ONE handler per action; service-client and UI guards as two thin route tables)
  platform/   providers/ (ALL Ollama + CLI HTTP: chat, generate, ps, tags, show; one endpoint constant),
              hardware/, storage/ (connect_db for every AIAD DB), security/
  coding/     core + cli + tools + context  (coding assistant)
  market/     intelligence + knowledge + news + reference (market intelligence; safety + grounding are its domain)
```

Point the coupling one way. MIA sends the evidence bundle in the request, and AIAD answers from it and runs the one
output guard. `desk_ai_router.py` then shrinks to a transport adapter, `adapters/aiad_client.py` (D-step), and its
second guard is deleted once `safety.py` covers approve, sizing and execution wording, with a test for each phrase.

### 4.4 Migration steps

| # | Step | Files | Risk | Proof | This release? |
|---|---|---|---|---|---|
| A1 | Move the knowledge routes (`app.py:488-535`, `:793-804`) into `api/knowledge_routes.py`, registered from `create_app`, with paths and guards unchanged | 2 | low | `aiad/tests` knowledge and API tests (fast) | **yes** |
| A2 | `api/model_warm.py` and `core/warm.py` call provider functions (`providers.ollama_discovery.resident_models`, `ollama_provider.generate`) instead of their own HTTP | 3 | medium (timeouts differ) | warm and model tests | later |
| A3 | `context/repository.py` and `knowledge/intake.py` use a public `connect_db` | 3 | low/medium (adds WAL to the repository index DB) | context and knowledge tests | later |
| A4 | Merge the duplicate knowledge routes into one handler with two guards | 1 | medium (client contract) | API tests, the web `/ai` page e2e | later |
| A5 | Move the approve/sizing/execution guard into `safety.py` and delete `desk_ai_router.py:68-72` | aiad plus decisions | medium | both guard test sets | later |
| A6 | One-way evidence (MIA pushes, AIAD stops pulling from decisions) | both | high | intake, explain and ask tests | later (owner) |

---

## 5. What can ship in this release

These are pure moves only. Each is one commit, its targeted tests are named above, and `tests/ops/architecture` runs
after each one:

1. **D1** `ideas/read_views.py`, split out of `ideas/router.py`, about 550 lines moved.
2. **D2 + T2** one IST constant (decisions and trades).
3. **T1** `trade_tracker/personal_rules.py`, split out of `personal_trades.py`, about 800 lines moved.
4. **W1** `AccountCard.jsx` split out of `AccountsView.jsx`, about 425 lines moved.
5. **A1** `aiad/api/knowledge_routes.py` split out of `api/app.py`.
6. **D3** and **W2** only if the pre-move diff shows identical behaviour (D3) and the T-904 function stays in place
   (W2). Otherwise each gets a ticket for the next release.

Everything else changes behaviour, schema, an owners.yaml exception, or the boundary between services. It needs a
ticket and owner sign-off where owners.yaml or a rule owner moves: D4-D10, T3-T6, W3-W8 and A2-A6.

Per CLAUDE.md, each step needs a ticket (`python scripts/tasks.py add`) before work starts. No step was started by
this review.
