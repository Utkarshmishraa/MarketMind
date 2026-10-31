# Architecture (updated 29 Oct 2026, develop `667dc2f3`)

This file describes the code as it is on `develop`. **Live** today is build `e2d17931` (27 Oct, read from the running
containers' `MARKETMIND_BUILD_SHA`); everything marked *merged, not yet live* below is on `develop` and reaches the
live app with the next release. The target is the owner's architecture of 21 Oct (`docs/architecture/target-2026-10/`)
and the 26 Oct review (`docs/reviews/2026-10-26-architecture-review.md`, Option C: protected collector project plus the
hardened Python app). Generated pictures of the running system (every box read from its source file):
`docs/architecture/diagrams/` (`python scripts/architecture_diagrams.py`). Section 2 is generated; never edit it by hand.

## 1. Services and deploy model (Docker Desktop on the PC utkarsh-1)
```mermaid
flowchart LR
  browser["Browser / phone (Tailscale)"] --> web["web :4000 (only published port)"]
  web --> broker & ideas & trades & mdata["market-data"] & ai
  ls["collector (the one Kite WebSocket)"] --> ideas
  mdata --> ideas
  broker --> trades
  jobs["jobs (batches.yaml loop)"] -.reads.-> ideas
  ai -.-> ollama["Ollama on Windows (local Qwen)"]
```
- **Containers (prod, `deploy/docker/services.json`):** web, broker, ideas, trades, market-data, collector,
  jobs (tier 1) and ai (tier 3; on this PC `ai-mode always`, it is the news writer). `capture: true` = collector and
  jobs (never rebuilt or restarted in session). One name per service: compose service, image `marketmind/<role>:<tag>`,
  container `marketmind-prod-<role>` and in-stack address (`http://ideas:8001`, ...) are the same role name.
- **Roles:** AIAD (`ai`) is backend only; every screen is in MIA (`core/web`). Two environments only
  (`deploy/docker/environments.json`): production `marketmind-prod` (127.0.0.1:4000) and the local copy
  `marketmind-dev` (localhost:3000, replay or mirrored data, Kite login refused). Every browser route is in
  `core/web/lib/front-door-routes.json` ([routes and environments](architecture/routes-and-environments.md)).
- **Deploy model (today):** `scripts/mm.ps1 deploy <sha>` after the change-impact release gate on that commit
  (T-2123); it reuses commit-tagged images, recreates only changed services, runs the post-deploy check (each covered
  container healthy + its `services.json` `health_reads` over HTTP, `scripts/post_deploy_check.py`; no browser) and
  rolls back by itself. In
  market hours only `mm hotfix <sha> <service>` (changed-area checks, one service, auto rollback); capture services are
  refused, except market-data with the owner's typed reason (`-OwnerReason`, `services.json` `emergency_hotfix`, lane
  `emergency`; T-2208). Every deploy, rollback and hotfix is a row in `local-data\deploy-smoke\deploy-log.tsv`.
- **Collector isolation (T-2123, *merged, not yet live*):** collector runs in its own compose project
  `<stack>-feed` (`deploy/docker/compose.feed.yaml`) with its own image and build context (`scripts/feed_context.py`:
  the import closure of `collector`, `core/config`, the requirements), on the app project's `backend` network and
  named volumes (external there; read-only mounts for what it only reads) and a liveness healthcheck (`/health/live`;
  capture-down is the watchdog's stream alert, never a restart). Only `mm deploy collector <sha>` changes it, refused in
  the change freeze with no override; app deploys, rollbacks, `--remove-orphans` and watchdog restarts never touch it.
  The first `deploy collector` (off-market) moves the old container over; until then a full app up is refused. The
  minute Recorder still runs inside market-data (`market_data/api.py`, not contained enough to split): market-data is
  a capture service (T-2105), so it is not rebuilt or restarted in session either.
- **Day cycle (owner 29 Oct, T-2099):** the host watchdog starts both projects and Ollama by itself on a trading
  morning from `deploy/ops.conf` MORNING_START (a schedule anchor, 08:00 on a regular day) and on its first run after a
  PC restart before that day's rest (`rest_cycle.py start_step`: idempotent, one rest-log line per action, a failed start
  retried with back-off and reported as service down); the PC itself is never shut down.
  `mm start` (morning: last good release, health, readiness checks, waits for the Kite login; a missing
  or failing Ollama never stops the trading stack, *merged, not yet live*), the after-close chain in jobs from 16:00
  (T-2063), then `mm rest` stops the stack and the local AI for the night. The watchdog runs the rest only when the
  chain summary is done and every `critical: true` job in `batches.yaml` (insight and Kite archives, backtest fetch and
  run) succeeded; otherwise one plain `rest_held` reason and the stack stays up (T-2098, *merged, not yet live*).
- **Watchdog** (scheduled task, every minute, `deploy/docker/watchdog.py`): restarts unhealthy services within a
  budget; each problem (unhealthy, down, restarted, restart failed, budget used, collector stream down in session) is
  one incident in `service-alerts.json` that becomes one CRITICAL `SERVICE_DOWN` alert with sound, resolved when
  healthy; the alert's Restart button is never offered for the collector in session (T-2126, *merged, not yet live*).
- **Web image inputs** (T-2311, 29 Oct night): the web build stage copies no `docs/` at all (the web reads the board
  only through the server API), so a board-only commit no longer rebuilds or restarts the web container.
- **Live board** (T-2358, 30 Oct): no image carries `docs/BOARD.md`. The server mounts the checkout's `docs/` folder
  read-only at `/opt/mia/board` (`MARKETMIND_BOARD_DIR`, set by Run-Docker; store `board-docs` in owners.yaml) and
  reads `MIA_BOARD_FILE`, so a `tasks.py` write shows on the Development page within its 30 s re-read, with no deploy.
- **One single-flight rule** (T-1967 / T-2396, 30 Oct): `core/single_flight.py` (shared, owners.yaml) is the one helper for
  "join a fetch already in flight that covers my misses, else start exactly one": market-data's contract-quote fetches
  (`market_data/chain.py`) and the ideas liquidity prefetch (`ideas/ideas/liquidity.py`) both use it; the
  strike probe no longer waits for a quote (a pending quote is QUOTE_PENDING, still fail closed).
- **Morning check** (T-1211): `scripts/go_no_go.py`, 08:30 IST on trading days, writes GO / NO-GO to
  `local-data/docker/orchestrator-state/morning-check/`.
- **Secrets** stay in the machine env files and the service-token file; containers get them by mount, never in images
  or logs.

### Name map (T-2508 R1, owner 31 Oct 2026: one name per job, folder = compose service = docs)

| Was (folder / compose service) | Now |
|---|---|
| `core/server` / `server` | `core/broker` / `broker` |
| `core/insight_data` / `market-data` | `core/market_data` / `market-data` |
| `core/signal_engine` / `live-signals` (project `<stack>-feed`) | `core/collector` / `collector` (same project) |
| `core/orchestrator` / `decisions` | `core/ideas` / `ideas` |
| `core/trade_tracker` / `trades` | `core/trades` / `trades` |
| `core/batch_scheduler` / `jobs` | `core/jobs` / `jobs` |
| `core/replay_lab` (its `backtest/` subpackage) | `core/backtest` (`backtest/core/`) |
| `core/market_contracts`, `core/market_observability`, `core/market_schedule.py` | `core/shared/contracts`, `core/shared/observability`, `core/shared/session.py` |

Kept on purpose (no historical data moves, and the web app changes in R2): the Docker volume names
(`orchestrator-state`, `tracker-state`, `insight-data-state`, `server-state`, `server-candles`, `replay-data`), the data
folders and mount points (`/opt/mia/server/data`, `/opt/mia/orchestrator/data`, `/opt/mia/replay_lab/data`, and on a
checkout `core/server/data`, `core/orchestrator/data`, `core/trade_tracker/data`, `core/replay_lab/data`,
`core/insight_data/.cache`; one list: `core/shared/data_dirs.py`), the SQLite file names (`orchestrator.sqlite3`, ...), the
secret file path (`SERVER_KITE_ENV_FILE`), every environment variable name (`ORCHESTRATOR_URL`, `SIGNAL_ENGINE_URL`, ...),
the web routes (`/mia-backend/server|orchestrator|tracker/...`, `/api/orchestrator/...`), and the values stored in logs
and records: the telemetry `service` field (`ORCHESTRATOR`, `SERVER`, `SIGNAL_ENGINE`, `INSIGHT_DATA`, `TRACKER`,
`BATCH_SCHEDULER`), logger names, Kite-limiter caller tags (`orchestrator`, `signal-engine`) and the
`MARKETMIND_NEWS_WRITER=server` value. A stored row that says `orchestrator` / `server` / `signal_engine` means ideas /
broker / collector.

## 2. Source of truth: one owner per domain
Each dataset, decision and setting has exactly one owner. Everything else reads it and is non-authoritative.
Rows marked GAP have a second owner today; the ticket removes it.
The table is generated from `docs/architecture/owners.yaml` (the one ownership file, T-1233); the guards in
`tests/ops/architecture` fail when code puts a domain's facts outside its owner or a listed exception.

<!-- owners-table: generated from docs/architecture/owners.yaml by scripts/owners_table.py; do not edit -->
| Domain | Owner (container) | Store | Readers | GAP / ticket |
|---|---|---|---|---|
| Kite session, login, account (holdings, positions, orders, fills) | broker | server env + Kite | ideas, trades, web | - |
| Kite live ticks (one WebSocket) | collector (`collector/collector.py`) | Parquet bars/ticks, `engine.sqlite3` | server price stream, ideas option quotes | dropped ticks leave no gap: T-1174; a mid-session restart replays the spool on the event loop: T-2067; collector in its own compose project: T-2123 |
| Kite market REST (quote, instruments, history) | market-data (`market_data/kite.py`) via the shared limiter (`core/kite_limiter.py`) | instrument master, snapshots.db | ideas, server charts, collector warm-up, jobs | server probe goes direct (P3); one market-data owner stage 3+: T-1520; minute Recorder runs inside market-data: T-2105 / T-2123; direct callers: owners.yaml kite_gateway |
| Candles | target: collector bars + one market-data history endpoint | Parquet `bars_1m`, `minute_history` | all | GAP: 4 builders (ideas ideas/pipeline, server chart cache): T-1176 (owner) |
| Indicators | target: one module per language (T-958) | - | all | remaining copies are the listed exceptions below (T-958 DONE); guard T-1180 stops new ones |
| Option chain, OI, PCR, walls, max pain | market-data | snapshots.db | ideas, web | - |
| Signals | collector (observe-only) | `engine.sqlite3` | ideas (copy in `engine_signals`) | GAP: stored twice (ideas keeps a copy in `engine_signals`); no fix ticket yet |
| Decisions, ideas, risk and alert gates, approval inbox | ideas (`ideas/`) | orchestrator SQLite | web, Desk, trades | - |
| Alerts, acks, in-app notifications | ideas (T-911 alert service) | orchestrator SQLite | Desk, web | - |
| Personal trades (actual fills, P&L) | trades (`trades/fills_basis.py`) | tracker SQLite | Desk (read-only evidence), web | GAP: link stored 3 ways (T-1044, blocked); notes in server `trade_journal.py` |
| Desk-to-trade association | target: trades, INFERRED/CONFIRMED | tracker SQLite | Desk | T-1044 |
| Strategy configs, research, certification | jobs (`backtest`, `strategy_lab`) + `core/config` | trial and certification ledgers | ideas (backtest gate) | no single registry; CERTIFIED cell needs owner approval: T-1152 |
| Settings and risk policy | `core/config/*.yaml` + `settings_registry.yaml` | git | all | client parses YAML itself (T-1161); code constants outside the registry: T-1192 |
| Market calendar and session schedule | `core/shared/session.py` + `config/session_schedule.yaml` | git | all | read in 15+ client files (T-904) |
| Schedules (batch jobs) | jobs (`batches.yaml`, its `loop:` section is the only schedule, T-1162) | - | - | AIAD news clock runs in ai outside batches.yaml (listed exception; T-1178 superseded) |
| Logs | `shared.observability` (one plain-text format) | central collector | System | - |
| News ingestion, dedup and news store (T-1158/T-1159) | ai (AIAD `aiad.news`), the one writer; switch MARKETMIND_NEWS_WRITER (server = rollback) | AIAD `news.sqlite3` (aiad.news.v1, one dedup key) + RAG | server /news read adapter (`news_reader.py`); AIAD off = last stored server headlines, read-only, labelled STALE | stored-news copy check T-1257; market_events from AIAD news T-1259 |
| AI analysis | ai (AIAD), optional | AIAD stores | server and ideas adapters (degrade when off) | AI-off wording: T-1195 |
| Screens (every page a person opens; owner 22 Oct: one role per component, no page in two places) | web (core/web) only; AIAD is backend only (models, news ingestion, knowledge/RAG, AI APIs) | - | the owner (browser, phone over Tailscale) | - |
| Service token on every write route (ideas, trades, server) | shared (`shared/observability/service_token.py`); web server side `lib/server/service-token.server.js` | token file (`MARKETMIND_SERVICE_TOKEN_FILE`, data root `secrets/`) | web, server, ideas, trades, market-data, collector, jobs (not ai) | - |
<!-- /owners-table -->

## 3. Data flows
```mermaid
flowchart LR
  ws["Kite WS"] --> ls["collector: ticks, bars, signals"]
  rest["Kite REST"] --> md["market-data: quotes, chain, history (limiter lanes)"]
  acct["Kite account"] --> srv["server: session, holdings, fills"]
  ls --> dec["ideas: ideas, gates, desk_action"]
  md --> dec
  srv --> trd["trades: positions, day net"]
  dec --> mon["/monitor + alerts"] --> desk["Desk / web"]
  trd --> desk
```
- **Desk take or watch** (T-2111, T-2112, *merged, not yet live*): ideas stamps every queue row with `desk_action`
  `TAKE` only when every check passes (backtest, time window, liquidity, risk gate, entry triggered on the right side),
  else `WATCH` with its one plain reason and a paper line. The worker pass raises one `READY_TO_TAKE` alert per idea and
  session (`ready_since`); the Desk shows the lanes My trades, Ready to take, Watch only, Finished, and chimes only on
  `READY_TO_TAKE`. The browser never decides take or watch.
- **Shared monitor facts** (T-2131, T-2128, *merged, not yet live*): `/monitor` sends market-wide facts once per body
  in `body.shared` (India VIX, option-quality limits, risk config stamp, backtest build stamp, guardrails policy,
  calendar events by id); the Desk's `joinSharedFacts` puts them back on each card. Default body 457.7 -> 437.5 KB,
  `view=desk` 398.9 -> 377.2 KB.
- **Day net** (T-2113, DAY_NET_V2 from 29 Oct): one formula in the Tracker, `day.day_net` = Kite positions P&L (each
  leg closed today or open now, from its own entry: gross_since_entry at the row's shown price) - charges paid today,
  labelled LIVE / STALE / MARKET_CLOSED / NO_READ_TODAY with its source and as-of; the move from the previous close
  (pnl_today, Kite's M2M view) is the separate `day_net.m2m`. Dashboard My day, Trades Net today and Desk Today read
  only that (web `dayNetView`).
- **Expiry-aware exits** (T-2100, T-2101, *merged, not yet live*): the 15:15 plan exit applies to intraday plans only;
  a carried NRML option shows its expiry, sessions left, holding cost per lot per day and a gap note. Profit steps per
  lot (T1-T3, +Rs 1,000 / +Rs 2,500) give the exact premium after charges and the approximate underlying via delta.
- **Faster reads** (*merged, not yet live*): card-fact inputs (indicators, daily bars, VIX) cached per underlying with
  as-of; a held option chain is served and refreshed once in the background instead of waited for; ATM signals computed
  once per quote batch / snapshot minute (single flight, off the event loop); the session recorder reads the light
  `view=events` inbox; sessions-to-expiry is arithmetic (Desk first build 1,723 -> 179 ms). Streams are timed to their
  first event only, never as slow reads (T-2110).
- **Kite limiter** (T-1976, T-1973, *merged, not yet live*): priority lanes per caller tag in `kite_limits.yaml` (urgent
  capture repair and open-position quotes before bulk candle refreshes, same budget); every Kite-backed market-data read
  writes one `market_data_upstream` record (caller, key, cache outcome, queue wait, data age).
- **Data collection** (T-2124, *merged, not yet live*): `GET /api/operations/data-collection` (ideas) gives per
  dataset (ticks, 1m/5m/15m bars, daily, option quotes, VIX and more) the sessions held, gaps in the last 20 sessions,
  today's ticks and reject reasons (from collector `/health`) and a plain verdict; shown on System > Services (T-2445; System > Health says it in one plain line).
- **Trading mode and house rules removed** (T-2122, *merged, not yet live*): the SHADOW / PAPER / ALERT mode, the NIFTY
  ALERT release gates, the 15-minute opening block, the stock-options block, the owner's own-rules feature and the
  never-set kill switches are deleted. The rails are: no order code, a read-only Kite allowlist, the alert-quality
  gates and owner-approved certification.
- **Decisions and ideas** are stamped with `code_commit` and `config_id` (T-365). Past-dated items found in the live
  store are quarantined as `REPLAYED_INTO_LIVE` and never deleted.
- **Index option expiry** settles at 15:30. The cash-market closing auction for F&O stocks runs 15:15-15:35, and
  derivatives trade to 15:40, from 3 Aug 2026 per NSE CMTR/74466 and FAOP/74467 (`docs/designs/T-360-session-schedule.md`).
- **AIAD** reads MIA's public HTTP API (evidence only, after decisions are final) and never writes trading state.

## 4. Stores and writers
One writer per store; only the owner mounts its volume read-write (`tests/ops/architecture/test_store_mounts.py`).
Volumes are listed in `deploy/docker/data-volumes.json`, stores in `core/config/storage_stores.json`.

| Volume | Writer | Main stores | Read-only readers |
|---|---|---|---|
| `orchestrator-state` | ideas | ideas/ideas/alerts/inbox, evidence, operations log | jobs |
| `jobs-state` | jobs | paper ledger, job history, market events, archive | ideas, market-data |
| `tracker-state` | trades | your trades (`tracker.sqlite3`) | jobs |
| `insight-data-state` | market-data (jobs for nightly history) | option-chain snapshots, instruments, history-days cache | collector |
| `replay-data` (shared volume; per-store writer in `owners.yaml`) | collector (ticks, bars, spool, signals), market-data and ideas (quote tapes), jobs (history, backtest cache, day checks) | Parquet ticks / bars, `engine.sqlite3`, minute history | server |
| `server-state`, `server-candles` | server | news (rollback writer), broker fills, chart candle cache; `signal_runtime_*` tables of the retired signal calibration (T-2455, 30 Oct 2026): no writer, kept as history (the scan values are fixed in `core/broker/src/services/signal_params.py`) | - |
| `aiad-state` | ai | news, knowledge (incl. the point-in-time revision index `rag_revision_chunks` / `rag_revision_fts`, T-2493), AI requests, Ask MarketMind history `ask_messages` (T-2450) | - |

- **Indexes** (T-2125, T-2130, *merged, not yet live*): hot queries no longer scan: ideas per session and newest
  first, inbox event-time order and a status + provenance covering index for `counts()`, engine-signal status, tracker
  lifecycle / outbox (migration 4) and first_seen / closed_at (migration 5), snapshot day reads range `captured_at`
  instead of `LIKE 'day%'`, alert acks read the last two sessions on an `acked_at` index, journal idea-id expression
  index. Before/after in the T-2125 / T-2130 index audit docs.
- **Copies:** hourly safety copy 09:00-16:00 into `marketmind-prod-safety` (keep 3), after-close copy into
  `local-data/volume-backup/<date>` (keep 2), nightly snapshot reads the volumes. Secrets, the Kite env file,
  morning-check, watchdog and archive outbox stay bind mounts. Migration and rollback: `docs/COMMANDS.md` "Data volumes".

## 5. AI routing
- **MIA:** no direct LLM calls in Orchestrator decision paths. Older server AI services are scheduled to move to AIAD
  (`AI_MIGRATION_PLAN.md`).
- **AIAD:** local Qwen through Ollama. Cloud CLIs run only where `AIAD_ANALYSIS_PROVIDERS` opts in, with evidence only
  and each answer labelled with its provider.
- **Kite MCP:** the server's client is limited to a read-only tool allowlist; order tools are permanently excluded.

## 6. Remote access and service token
Tailscale Serve forwards private tailnet HTTPS to `http://127.0.0.1:4000` (no Funnel, no router forwarding;
`docs/DOCKER-LOCAL.md`). Every write route of ideas, trades and broker needs the machine's service token (T-1190):
the web server attaches it to proxied browser writes, ai (internet access) does not hold it.

## 7. Release and quality pipeline
- **Dev gate** (`scripts/dev-gate.sh`, every develop push): syntax checks plus the architecture lane, the guard
  manifest `tests/guards.txt` through `scripts/guards.sh` (ownership, imports, UI maths, citations, store mounts, the
  architecture-docs guard), budget 60 s. Agents hand back with `scripts\mm.ps1 guards <sha>` (GUARDS PASSED).
- **Release gate** (T-2123, `scripts/mm.ps1 gate` -> `scripts/impact-gate.sh`, before every deploy, on a `git
  archive`): the guard manifest, syntax of the changed files, the tests the change reaches since what runs live
  (`scripts/hotfix_plan.py impact`: Python import graph, web vitest, node, PowerShell stubs) and always
  `tests/impact-always.txt` (safety; integrity on a schema change; collector continuity on capture code); 26-65 s.
- **Nightly full suite** (`scripts/mm.ps1 nightly`, started by the night rest): `scripts/release-gate.sh` with every
  suite incl. Playwright on mocks, as a report; failures become `[nightly] <suite> failed` tickets
  (`scripts/nightly_report.py`), never a release blocker.

## 8. UI: one layout for the whole app (T-1394)
Spec `docs/designs/T-1394-layout-system.md`. Every screen (the React Desk in `core/web/components/desk` on
`core/web/lib/desk-logic`, and every web page including the AI tab) uses the same zones: header with the page tabs, a
KPI strip, an equal-height card grid with a detail drawer, and the right rail (Market & status panel, Alert box:
CRITICAL pinned, newest first). The shell reads `GET /api/market/indices` once per poll for the whole app. Visual
values come from `core/config/ui/` (generated `ui-tokens.css`, `ui-layout.js`); shared logic in `core/web/lib/ui-core/`.
Budgets in `core/config/ui/perf-budget.json` are enforced by the gate. Tests check behaviour, never pixels.

## 9. Alert quality loop
- **Backtest gate:** `risk.yaml backtest_gate.mode: enforce_negative`: an entry is held only when its family's
  expectancy after costs is negative; on a version mismatch the last complete negative figure still holds. Held cards
  are approvable with a written reason (`backtest/core/gate_store.py`, `gate_rules.py`).
- **Alert review** (T-1343): nightly flaw tags per live alert with paper outcomes; board in Desk Review.
- **Test a day** (T-1383): a sealed sandbox (`backtest/sandbox`: no network, no subprocess, no live DB) runs the live
  engines on a recorded day.
- **Automatic tuning with one-click approval** (T-1346): nightly candidate search, holdout scored once, forward paper
  track; only proven winners reach the owner, whose click is the only switch.
- **Option alerts** are on (`OPTION_PAPER_ONLY` default OFF, owner 27 Oct, live).

## 10. Open gaps (29 Oct)
Closed since 22 Oct: per-row chain freshness (T-1175), the server's second F&O gate (T-1177), one indicator module
per language (T-958) with the copy guard (T-1180), one alert view-model (T-1181), advice apart from fill facts
(T-1185), decision and Desk log lines (T-1188), AI egress (T-1258); T-1178 superseded.

Import exceptions added 30 Oct: `core/backtest/tools/strategy_research_study.py` imports the orchestrator's live rules
read-only to replay them (research report only, T-2350); listed in `docs/architecture/owners.yaml` like the other
research tools.

Structure moves of 29 Oct (no behaviour change, `docs/reviews/2026-10-29-service-structure-A.md` section 7):
- the jobs' market-data HTTP client is `shared/contracts/market_data_client.py` (was `insight_data/gateway_client.py`;
  backtest no longer imports the market-data package, 7 import exceptions deleted).
- market-data (`market_data/kite.py`, `api.py`) and the collector (`collector/collector.py`) read the server's
  Kite session file with one reader, `shared/contracts/kite_session.read_session_credentials` (two copies deleted).
- the server's one router aggregator is `core/broker/src/api/routes.py` (was the tail of `controllers/news_controller.py`;
  route table and order unchanged).
- the pure helpers of market-data's chain / quotes service (serve and settle windows, Kite timestamps, engine ticks as
  quotes, last-session move, chain-derived OI and ATM views) are `market_data/domain/chain_view.py`; `chain.py` keeps
  the `InsightData` service, `market_session` and the labels that read it (the T-904 calendar copy stays in one file).
- collector logs its structured events through one helper, `collector/telemetry.py` (`emitter(log)`, read by
  shared.observability's handlers); the 7 copies are deleted, every module keeps its logger name.
- the jobs scheduler's own tests are `core/jobs/tests` (12 files moved from `ideas/tests`; the release
  gate runs the folder as its own suite). Tests that mainly check ideas code reading batch results stay there.

Structure moves of 29 Oct, half B (no behaviour change, `docs/reviews/2026-10-29-service-structure-B.md`, T-2159):
- one IST zone: `shared.session.IST`; `ideas.clock.IST` is that object, ideas import `ideas.clock.IST`
  and trades `shared.session.IST` (28 ideas and 6 trades copies deleted; the T-1530 guard keeps the list empty).
- the pure view shapers of the ideas HTTP surface (list rows, light / compact shapes, desk and alerts views, the monitor
  body encoding and ETag, the TTL memo) are `ideas/ideas/read_views.py`; the routes, the request models and the
  cache windows are the `ideas/router/` package (T-2146, 30 Oct: `build_router` keeps the shared state and registers
  the route groups in their old order: `idea_lists`, `idea_review`, `inbox_reads`, `inbox_decisions`,
  `config_personal`, `monitor_view`, `links`, `process_notes`; the card annotation is `card_annotation`, the windows two
  groups read are `shared`; route table unchanged).
- the pure personal-trade rule and level functions (lots, verdict and sizing, advisory limits and rules, leg anchor,
  stop in force and its sources, closed-trade R and rule review, give-back, re-entry, entries history, own plan) are
  `trades/personal_rules.py`; `personal_trades.py` keeps `PersonalTracker`, its routes, the session calendar
  functions (T-904) and the patched `market_open` / `quiet_since`.
- AIAD's knowledge routes are `ai/api/knowledge_routes.py`, registered by `create_app` at their old places (route
  table and order unchanged): the service-client set `/v1/knowledge/*` and the UI set `/v1/data/knowledge/*`. The two
  sets differ in guard and default limits, so both stay until a client-contract change merges them (review A4).

| Gap | Why it matters | Ticket |
|---|---|---|
| Collector shares the app's compose project; the minute Recorder runs in market-data | an app deploy or market-data restart can interrupt recording | T-2123, T-2105 |
| Live-signals restart replays the day's spool on the event loop | ticks / latest stall 8-27 s mid-session | T-2067 |
| Dropped ticks (queue overflow) leave no gap event | a hole in the bars nobody refills | T-1174 (in review) |
| Four candle builders | two answers for one bar | T-1176 (in review, owner) |
| One market-data owner, stage 3+ | the same data fetched twice | T-1520 |
| Signals stored twice (ideas `engine_signals`) | two copies can disagree | no ticket yet |
| Desk-to-trade link stored three ways | ambiguous association | T-1044 (blocked) |
| Server news store still kept | rollback copy only | T-1257, T-1259 |
