# Architecture (updated 14 Nov 2026)

This file describes the code as it is on `develop`.
- **Latest reviewed source commit:** develop `049f1e2ab` (14 Nov 2026).
- **The live build is not written here** (T-4096, 19 Nov 2026: a commit kept by hand in this line was five releases
  old). Read it where it is recorded: per service in `local-data\deploy-smoke\desired.json` (what each service should
  run; deploy, rollback and hotfix write it), `last-good.txt` / `last-good-collector.txt` beside it, each running
  container's `MARKETMIND_BUILD_SHA` (System > Health shows it; `docker inspect`), and the release notes in
  `docs/CURRENT_STATE.md`. `main` is whatever the last merged develop -> main pull request made it.

Everything marked *merged, not yet live* below is on `develop` and reaches the live app with the next release. The target is the owner's architecture of 21 Oct (`docs/architecture/target-2026-10/`)
and the 26 Oct review (`543472879:docs/reviews/2026-10-26-architecture-review.md`, Option C: protected collector project plus the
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
- **Roles:** ai (`ai`) is backend only; every screen is in core (`core/web`). Two environments only
  (`deploy/docker/environments.json`): production `marketmind-prod` (127.0.0.1:4000) and the local copy
  `marketmind-dev` (localhost:3000, replay or mirrored data, Kite login refused). Every browser route is in
  `core/web/lib/front-door-routes.json` ([routes and environments](architecture/routes-and-environments.md)).
- **Deploy model (today):** `scripts/mm.ps1 deploy <sha>` after the change-impact release gate on that commit
  (T-2123); it reuses commit-tagged images, recreates only changed services, runs the post-deploy check (each covered
  container healthy + its `services.json` `health_reads` over HTTP, `scripts/post_deploy_check.py`; no browser) and
  rolls back by itself. In
  market hours (T-3802, owner 17 Nov 2026) the same `mm deploy <sha>` restarts only the app services the change reaches
  (`scripts/hotfix_plan.py session`); market-data only with the owner's written reason (`-OwnerReason`, `services.json`
  `session`; T-2208); the collector never. Every deploy and rollback is a row in `local-data\deploy-smoke\deploy-log.tsv`.
- **Session window in the containers:** the deploy passes deploy/ops.conf FREEZE_START / FREEZE_END to ideas and jobs as
  `MIA_FREEZE_*`, and the owner's dated rebuild setting REBUILD_IN_SESSION_ON as `MIA_REBUILD_IN_SESSION_ON` (owner 18 Nov
  2026: on that one date the backtest stale rebuild may run in session; `shared.session.rebuild_in_session_today`).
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
- **Live releases** (T-2589, 1 Nov): the server also mounts the host's `local-data/deploy-smoke` read-only at
  `/opt/mia/deploy-log` (`MARKETMIND_DEPLOY_LOG_DIR`, set and created by Run-Docker; store `deploy-log`) and reads
  `MIA_DEPLOY_LOG_FILE`: GET /development/summary serves the newest releases (one row per deploy, rollback or hotfix)
  and today's activity. Each `deploy-log.tsv` row carries `commits <sha8,...>` (column 9: the commits since the previous
  passed release, from git on the host), so what shipped = the tickets whose notes name one of them; no git in a
  container. The folder holds deploy records, smoke results and test logs only, no secret.
- **Research registry** (MVP 028, 12 Nov): ideas mounts the host's `local-data/research/registry` read-only at
  `/opt/mia/research-registry` (`MARKETMIND_RESEARCH_REGISTRY_DIR`, set and created by Run-Docker; store
  `research-registry`, owner jobs) and reads it through `MM_RESEARCH_REGISTRY`: System › Settings shows its strategies
  and experiments, labelled post-initial-tuning. Write-once JSON entries the research tools write; no secret.
- **Model round results** (T-3650, 15 Nov): ai mounts the host's `local-data/models/eval` read-only at
  `/var/lib/aiad-eval` (`MARKETMIND_MODEL_EVAL_DIR`, set and created by Run-Docker; store `model-eval`, owner ops) and
  reads it through `AIAD_MODEL_EVAL_DIR`: GET /v1/model/rounds (`aiad.intelligence.model_rounds`, relayed by the server
  at /ai/model/rounds) feeds the AI page's training-round cards. One `mm.ai_round.v1` file per fine-tune round (scores
  and settings, no weights, no secret), written by the training runs on the host.
- **One single-flight rule** (T-1967 / T-2396, 30 Oct): `core/single_flight.py` (shared, owners.yaml) is the one helper for
  "join a fetch already in flight that covers my misses, else start exactly one": market-data's contract-quote fetches
  (`market_data/chain.py`) and the ideas liquidity prefetch (`ideas/ideas/liquidity.py`) both use it; the
  strike probe no longer waits for a quote (a pending quote is QUOTE_PENDING, still fail closed).
- **Morning check** (T-1211): `scripts/go_no_go.py`, 08:30 IST on trading days, writes GO / NO-GO to
  `local-data/docker/orchestrator-state/morning-check/`. T-3509: its service, Kite and data lines are the stages of the
  one readiness view (`core/ideas/system_view/readiness.py`: services started, services ready, Kite login verified,
  market data stream, start-up reads, ready for the session; optional sources never block), the same view System >
  Health draws (`GET /api/ideas/view/system/readiness`).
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
the web routes (`/api/broker|orchestrator|tracker/...`, `/api/ideas/...`), and the values stored in logs
and records: the telemetry `service` field (`ORCHESTRATOR`, `SERVER`, `SIGNAL_ENGINE`, `INSIGHT_DATA`, `TRACKER`,
`BATCH_SCHEDULER`), logger names and Kite-limiter caller tags (`orchestrator`, `signal-engine`). A stored row that says `orchestrator` / `server` / `signal_engine` means ideas /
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
| Candles | target: collector bars + one market-data history endpoint | Parquet `bars_1m`, `minute_history` | all | fetch: one path (T-1176 DONE); 1m -> N-min maths: one resampler shared.contracts.engine_bars.resample with a named anchor (T-2988), except the collector's own bar builder (collector lane, guard test_t2988_one_resampler PENDING); the server chart's today comes from collector /bars when the contract is on the stream, never stored (T-3051) |
| Indicators | target: one module per language (T-958) | - | all | remaining copies are the listed exceptions below (T-958 DONE); guard T-1180 stops new ones |
| Option chain, OI, PCR, walls, max pain | market-data | snapshots.db | ideas, web | - |
| Option pricing and strategy math (Black-Scholes, IV, Greeks, payoff, stress) | `core/shared/contracts/option_facts.py` + `strategy_math.py` | none (pure functions) | ideas, trades, market-data, collector, jobs (backtest) | - |
| Signals | collector (observe-only) | `engine.sqlite3` | collector only (delivery log: dedupe, cooldown restore, /health counts, shadow outcomes); the record of a delivered signal is ideas `engine_signals` | GAP: rows stored before T-2837 still hold both copies (their removal is a migration of live data, an owner decision); outcomes computed twice (collector signal_outcomes, read by nothing; ideas observed_signal_outcomes): T-2989 |
| Decisions, ideas, risk and alert gates, approval inbox | ideas (`ideas/`) | orchestrator SQLite | web, Ideas, trades | - |
| Alerts, acks, in-app notifications | ideas (T-911 alert service) | orchestrator SQLite | Ideas, web | - |
| Personal trades (actual fills, P&L) | trades (`trades/fills_basis.py`) | tracker SQLite | Ideas (read-only evidence), web | GAP: link stored 3 ways (T-1044, blocked); notes in server `trade_journal.py` |
| Desk-to-trade association | target: trades, INFERRED/CONFIRMED | tracker SQLite | Ideas | written by ideas (idea_position_links) and trades (personal_idea_link_events, idea_match): T-1044 (blocked) |
| Strategies (one parent, its legs, its events; the owner confirms groupings) | trades (`trades/strategies.py`) | tracker SQLite (strategy_instances, strategy_legs, strategy_events) | web (owner-only), ideas (later phases) | - |
| Order intents (dry run only: the Kite order request built, never sent) | trades (`trades/dry_run_orders.py`) | tracker SQLite (dry_run_orders, append-only, mode DRY_RUN) | web (later), the owner through /api/trades/dry-run | no live mode by design (CLAUDE.md: no order execution) |
| Strategy configs, research, certification | jobs (`backtest`, `strategy_lab`) + `core/config` | trial and certification ledgers | ideas (backtest gate) | no single registry; CERTIFIED cell needs owner approval: T-1152 |
| Company research: identity, versioned statements, order books, metric calculators, filing intake | jobs (`core/fundamentals`, after-close job `fundamentals_refresh`) | `fundamentals.sqlite3` in the jobs-state volume (facts and short quotes only, no document bodies) | ideas, read-only (fundamentals.view: GET /api/ideas/companies*, Research > Companies, T-3801); the extraction it stores comes from ai (POST /v1/news/extract) | audit 2026-11-16 Phase 0, owner 16 Nov 'work on missing': replaces the broker research_* store later (retire = delete) |
| Market mood per index and per F&O stock: its measurable parts, the label and its measured record (information only, never a gate) | ideas (`ideas/mood/`) | `mood.sqlite3` in the ideas data folder (live fixed-time reads, wall and IV marks, news events per class); `mood_history.sqlite3` in jobs-state (reads rebuilt from the chain archive by the after-close job mood_history, run by jobs, read-only in ideas) | ideas (GET /api/ideas/mood*); web (News Insights, Home, Option chain, Charts, the Ideas chip) | home (T-3747/T-3748): ideas owns what is shown with ideas; market-data owns the data. The mood reads market-data, ai and the stored day bars over their routes and owns only the composition and its record |
| Jump risk per index and F&O stock: measured jumps, overnight gaps and volatility from the stored day bars, the Merton model only where stable (information only, never a gate) | ideas (`ideas/jump_risk/`, after-close job `jump_risk`) | `jump_risk.sqlite3` in jobs-state (written by the after-close job jump_risk, run by jobs; read-only in ideas) | ideas (GET /api/ideas/jump-risk); web (Research > Jump risk) | T-3801 (owner 17 Nov 2026): the maths is backtest.quant (jump, jump_risk); ideas owns the composition, its store and its read |
| Settings and risk policy | `core/config/*.yaml` + `settings_registry.yaml` | git | all | client parses YAML itself (T-1161); code constants outside the registry: T-1192 |
| Market calendar and session schedule | `core/shared/session.py` + `config/session_schedule.yaml` | git | all | read in 15+ client files (T-904) |
| Schedules (batch jobs) | jobs (`batches.yaml`, its `loop:` section is the only schedule, T-1162) | - | - | ai news clock runs in ai outside batches.yaml (listed exception; T-1178 superseded) |
| Logs | `shared.observability` (one plain-text format) | central collector | System | - |
| Studied option-alert channel watch (read-only: posts from the owner's Chrome extension, parsed, checked on our system, measured; decision support only) | ai (`aiad.channel_watch`), the one parser, evidence and store of the channel's posts | `channel_watch.sqlite3` in the ai data folder (raw posts, one record per trade life, evidence, one report row a day; never committed, owner only at the front door); the channel's measured record `channel_base_rates.json` (aggregates of the R-117 audit store, no post text) | ideas (thin relay: GET /api/ideas/channel-ideas, /channel-report, the extension's GET /api/ideas/channel/window and POST /api/ideas/channel/ingest); web (owner-only Ideas card, Research day line) | the extension's selectors for web.telegram.org were written without a live page: the first live day checks its self-test (badge FIX = selectors need updating) |
| News ingestion, dedup and news store (T-1158/T-1159) | ai (`aiad.news`), the one writer (T-1257: no switch, no server collector) | ai `news.sqlite3` (aiad.news.v1, one dedup key) + RAG | server /news read adapter (`news_reader.py`); ai off = last stored server headlines (news.db, `market_feed.py` read-only), labelled STALE; the local copy runs no writer and says so | market_events from ai news T-1259 |
| AI analysis | ai, optional | ai stores | server and ideas adapters (degrade when off) | AI-off wording: T-1195 |
| Screens (every page a person opens; owner 22 Oct: one role per component, no page in two places) | web (core/web) only; ai is backend only (models, news ingestion, knowledge/RAG, AI APIs) | - | the owner (browser, phone over Tailscale) | - |
| Service token on every write route (ideas, trades, server) | shared (`shared/observability/service_token.py`); web server side `lib/server/service-token.server.js` | token file (`MARKETMIND_SERVICE_TOKEN_FILE`, data root `secrets/`); T-3415: the telemetry token (`MARKETMIND_TELEMETRY_TOKEN_FILE`, data root `telemetry/`) opens only the events intake, for AI rows | web, server, ideas, trades, market-data, collector, jobs (not ai); the telemetry token: ai and ideas | - |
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
  dec --> mon["/monitor + alerts"] --> desk["Ideas / web"]
  trd --> desk
```
- **Ideas take or watch** (T-2111, T-2112, *merged, not yet live*): ideas stamps every queue row with `desk_action`
  `TAKE` only when every check passes (backtest, time window, liquidity, risk gate, entry triggered on the right side),
  else `WATCH` with its one plain reason and a paper line. The worker pass raises one `READY_TO_TAKE` alert per idea and
  session (`ready_since`); Ideas shows the lanes My trades, Ready to take, Watch only, Finished. The browser never decides take or watch.
- **Every idea notifies** (T-3092, T-3093, owner 6 Nov 2026, `docs/DECISIONS.md`): a new idea and its entry reached are action-tier alerts in
  the one alert service whatever the card's status, stating verification and direction exposure; the rail lists them from the alert rows.
  `alerts.yaml idea_flow` + `ideas/ideas/idea_rank.py` (shown first, not quality) decide only how loud: per window the first ones ring, the
  rest share one notice with one sound; Ready, verified always rings. No count blocks an idea. Delivery is in-app (a tab that is open).
- **Shared monitor facts** (T-2131, T-2128, *merged, not yet live*): `/monitor` sends market-wide facts once per body
  in `body.shared` (India VIX, option-quality limits, risk config stamp, backtest build stamp, guardrails policy,
  calendar events by id); the Ideas page’s `joinSharedFacts` puts them back on each card. Default body 457.7 -> 437.5 KB,
  `view=desk` 398.9 -> 377.2 KB.
- **Day net** (T-2113, DAY_NET_V2 from 29 Oct): one formula in the Tracker, `day.day_net` = Kite positions P&L (each
  leg closed today or open now, from its own entry: gross_since_entry at the row's shown price) - charges paid today,
  labelled LIVE / STALE / MARKET_CLOSED / NO_READ_TODAY with its source and as-of; the move from the previous close
  (pnl_today, Kite's M2M view) is the separate `day_net.m2m`. Home My day, Trades Net today and Ideas Today read
  only that (web `dayNetView`).
- **Expiry-aware exits** (T-2100, T-2101, *merged, not yet live*): the 15:15 plan exit applies to intraday plans only;
  a carried NRML option shows its expiry, sessions left, holding cost per lot per day and a gap note. Profit steps per
  lot (T1-T3, +Rs 1,000 / +Rs 2,500) give the exact premium after charges and the approximate underlying via delta.
- **Faster reads** (*merged, not yet live*): card-fact inputs (indicators, daily bars, VIX) cached per underlying with
  as-of; a held option chain is served and refreshed once in the background instead of waited for; ATM signals computed
  once per quote batch / snapshot minute (single flight, off the event loop); the session recorder reads the light
  `view=events` inbox; sessions-to-expiry is arithmetic (Ideas first build 1,723 -> 179 ms). Streams are timed to their
  first event only, never as slow reads (T-2110).
- **Kite limiter** (T-1976, T-1973, *merged, not yet live*): priority lanes per caller tag in `kite_limits.yaml` (urgent
  capture repair and open-position quotes before bulk candle refreshes, same budget); Kite calls and Kite-backed
  market-data reads are counted per caller and written once per 5-minute window (`kite_market_request_window`,
  `market_data_upstream_window`: calls or reads, statuses, average and longest answer and queue wait, oldest data;
  T-3872), and a refused or unanswered call or a failed read keeps its own row (`kite_market_request`,
  `market_data_upstream`).
- **Data collection** (T-2124, *merged, not yet live*): `GET /api/ideas/operations/data-collection` (ideas) gives per
  dataset (ticks, 1m/5m/15m bars, daily, option quotes, VIX and more) the sessions held, gaps in the last 20 sessions,
  today's ticks and reject reasons (from collector `/health`) and a plain verdict; shown on System > Health (its Data collection card; T-3274).
- **Trading mode and house rules removed** (T-2122, *merged, not yet live*): the SHADOW / PAPER / ALERT mode, the NIFTY
  ALERT release gates, the 15-minute opening block, the stock-options block, the owner's own-rules feature and the
  never-set kill switches are deleted. The rails are: no order code, a read-only Kite allowlist, the alert-quality
  gates and owner-approved certification.
- **Decisions and ideas** are stamped with `code_commit` and `config_id` (T-365). Past-dated items found in the live
  store are quarantined as `REPLAYED_INTO_LIVE` and never deleted.
- **Index option expiry** settles at 15:30. The cash-market closing auction for F&O stocks runs 15:15-15:35, and
  derivatives trade to 15:40, from 3 Aug 2026 per NSE CMTR/74466 and FAOP/74467 (`543472879:docs/designs/T-360-session-schedule.md`).
- **ai** reads core's public HTTP API (evidence only, after decisions are final) and never writes trading state.
- **ai** switches (compose env of the ai service): `AIAD_ANALYSIS_PROVIDERS=local` (Qwen on the owner's Ollama), `AIAD_NEWS_EMBED_BESIDE_MODEL=1`, the Drishti news run (`AIAD_NEWS_DRISHTI=1`, once a day, credit-guarded with a 700 reserve; fails closed until the key file is mounted), and since 20 Nov 2026 `AIAD_CHANNEL_WATCH=1` (T-4238: the studied channel's posts arrive from the owner's DOM-only Chrome extension through ideas' token-checked ingest route, only inside the session's watch window; nothing arrives until the extension is paired; no Telegram bot, token or login exists).

## 4. Stores and writers
One writer per store; only the owner mounts its volume read-write (`tests/ops/architecture/test_store_mounts.py`).
Volumes are listed in `deploy/docker/data-volumes.json`, stores in `core/config/storage_stores.json`.

| Volume | Writer | Main stores | Read-only readers |
|---|---|---|---|
| `orchestrator-state` | ideas | ideas/ideas/alerts/inbox, evidence, operations log | jobs |
| `jobs-state` | jobs | paper ledger (incl. outcome records, research loop, tomorrow's watchlist), job history, market events, archive | ideas, market-data |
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
- **Dry-run order book** (T-4130, owner 19 Nov 2026, algo readiness): `dry_run_orders` in `tracker.sqlite3` (Tracker
  migration 19), written only by `core/trades/dry_run_book.py`: for each idea the paper ledger entered or exited, the
  exact Kite order request (or protective GTT) built by `core/trades/dry_run_orders.py` (the one owner of order intents)
  and its SIMULATED response, mode `DRY_RUN` only (a CHECK), one order per idea and leg (unique index), append-only
  (triggers). Its input is the ideas service's paper-ledger session read over HTTP. NOTHING IS SENT: no live mode exists,
  the kill switch `tracker.dry_run_orders.dry_run_only` (default true) can only refuse. Read: `/api/trades/dry-run/*`.
- **NSE F&O end-of-day prices** (T-3449, research only): `<data root>/fo_eod/fo_eod.sqlite3`, written only by the
  backtest tools run by hand or by the night jobs: `fo_bhavcopy.py` (tables `fo_eod`, `fo_files`, from NSE's published
  F&O bhavcopy files) and `fo_iv.py` (`fo_iv`, `fo_term`: Black-76 implied volatility from those prices). Read by the
  backtest (REAL_PRICES label) and `fo_model_check.py`; no live service reads or writes it. The older
  `fo_bhavcopy_iv.py` and its market-data import exception are deleted.
- **Kite history, fetched once then appended** (owner 16 Nov 2026): one rule, `core/shared/contracts/history_gaps.py`,
  says what is still missing: a day is final once its bars cannot change (shared.session), and a final day held, or
  answered empty when asked after it settled (from the next morning, `day_close_settled_at`; market-data: twice), is never asked again;
  an empty answer of the evening or night is asked once more. Only sessions a request window wholly covered are
  recorded. The answers sit beside the bars: the `history_asked` table of market-data's `history_days.sqlite3`
  (never trimmed; rows on /health), `universe/options_minute/_asked/` for the option archive jobs, and an `asked` map
  in the replay universe and minute history files; reset paths are in the module text. The replay universe re-reads
  the 7 days before its newest day (provisional close, re-adjustment). The quiet session's day candle is held for
  every reader until midnight, read once more after midnight, and read again when final (next morning); the no-Kite
  fallback (`held`) never returns it.
- **Copies:** hourly safety copy 09:00-16:00 into `marketmind-prod-safety` (keep 3), after-close copy into
  `local-data/volume-backup/<date>` (keep 2), nightly snapshot reads the volumes. Secrets, the Kite env file,
  morning-check, watchdog and archive outbox stay bind mounts. Migration and rollback: `docs/COMMANDS.md` "Data volumes".

## 5. AI routing
- **core:** no direct LLM calls in Orchestrator decision paths. Older server AI services are scheduled to move to ai
  (`AI_MIGRATION_PLAN.md`).
- **ai:** local Qwen through Ollama. Cloud CLIs run only where `AIAD_ANALYSIS_PROVIDERS` opts in, with evidence only
  and each answer labelled with its provider.
- **Kite MCP:** the server's client is limited to a read-only tool allowlist; order tools are permanently excluded.

## 6. Remote access and service token
Tailscale Serve forwards private tailnet HTTPS to `http://127.0.0.1:4000` (no Funnel, no router forwarding;
`docs/OPERATIONS.md`). Every write route of ideas, trades and broker needs the machine's service token (T-1190):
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
Spec `543472879:docs/designs/T-1394-layout-system.md`. Every screen (the React Ideas page in `core/web/components/desk` on
`core/web/lib/desk-logic`, and every web page including the AI tab) uses the same zones: header with the page tabs, a
KPI strip, an equal-height card grid with a detail drawer, and the right rail (Market & status panel, Alert box:
CRITICAL pinned, newest first). Alerts have one job per surface (owner 16 Nov 2026,
`core/web/components/alerts-global/surfaces.js`): the banner shows only a new act-now alert once (what, entry, stop, T1,
one action; sounds follow the same rule), the bell is today's history with each alert's state now, the rail (the Live
button) is the live working list; all three read one Alert box answer and one acknowledgement. The shell reads `GET /api/market/indices` once per poll for the whole app. Visual
values come from `core/config/ui/` (generated `ui-tokens.css`, `ui-layout.js`); shared logic in `core/web/lib/ui-core/`.
Budgets in `core/config/ui/perf-budget.json` are enforced by the gate. Tests check behaviour, never pixels.

**How to build a page (owner 16 Nov 2026: "no two UI pages should look completely different"; System is the reference).**
- *Frame:* render through `PageLayout` (`@/components/ui`): `kpis` (KpiStrip), `cards` (CardGrid: 3 columns, 4 on a light
  page, levelled, no holes; act now, watch, info order by `urgency`, `lead` for your own open trades, `calm` / `empty`
  rank info), `top`, `list` (SideNav), `state` = loading / error / empty / closed (one state line), `drawers`. A card is
  a `GridCard` (`scroll` only for an unbounded list, `empty` gathers into "Nothing yet", `provenance` draws the chip).
  New tabs that are not built yet render `BeingBuilt`. Routes outside the frame are listed with a reason in
  `core/config/ui/one-design.json` `frameExempt` (Charts, Development board, Kite callback).
- *Components (one each, `@/components/ui`):* card = CardGrid / GridCard; section header = `Section` / `FoldHead`; table
  = `DataTable` (`face` columns, stacked rows on a phone, never sideways); chip = `Chip` (tones ok / act / crit / dec /
  info), `StatusChip`, `ProvenanceChip`, `AiLabel` for AI output; stat tile = `StatTile` / `FactTiles` / KpiStrip;
  key-value row = `KeyValueRows` / `FactRows` / `GlanceRows`; drawer = `useDrawer` / `DrawerEntry`; empty = `EmptyState`
  / `EmptyLine`; loader = `Loading`; error = `ErrorState` / `ReadError` / `UnavailableState`.
- *Words and values:* names through `lib/plain-words.js` (`displayName`, `scenarioName`, `familyName`, `jobName`,
  `gttWords`, `taskName`, `modelName`, `runTitle`, `withoutCodes`); days through `lib/ist-format.js` (`dayWords`,
  `dayRange`, `isoDaysInWords`); off-market values through `lib/data-freshness.js` (`valueFreshness`, `CLOSED_CHIP`).
- *Tokens only:* spacing, type scale, colours and radii come from `core/config/ui` through `scripts/ui_tokens.py`.
  `core/web/tests/ui-one-design.test.js` fails on a new raw colour, px font size, grid rule, inline style, raw table or
  own chip / tile / dialog outside `components/ui` (existing debt per file in `one-design.json` `debt`, which only goes
  down; `allow` = charts and the Option chain's full- and half-width content), and on a route outside the frame.
  `tests/ui-wp1-screen-guard.test.jsx` holds every page model's text to `SCREEN_GUARD` (no codes, ticket ids, paths
  or ISO dates on screen): add your page there.

## 9. Alert quality loop
- **Backtest gate:** `risk.yaml backtest_gate.mode: advisory` (D-013: a label, never a hold; the holding modes are
  deleted). The jobs step `backtest_verdicts` (`backtest/core/live_verdict.py`) writes the next session's verdict of
  every family x side x symbol; the ideas service only reads that file (`ideas/ideas/backtest_gate.py`, contract
  `shared/contracts/backtest_verdict.py`): missing, stale or other-settings reads "Backtest not available" (T-3591).
- **Chrome notifications** (T-3102): the owner's tab that owns sound (`components/alerts-global/chrome-notify.js`, one call in
  `useGlobalAlerts` ingest) shows what the sound step says rings; no service worker and no server send. The record is the alert's
  own log (`alerts/service.py` `record_delivery`, `delivery_read`; `/api/ideas/alerts/delivery`, owner only).
- **Alert review** (T-1343): nightly flaw tags per live alert with paper outcomes; board in Ideas Review.
- **Outcome intelligence** (T-2642, *merged, not yet live*): the nightly `outcome_records` job writes one record per
  idea (lifecycle state, failure reasons, the signal-time facts copied from the idea store and the paper ledger row)
  and the daily / weekly research summary into the paper-ledger file (`idea_outcome_records`, `research_summaries`);
  `GET /api/ideas/performance*` serves the matrix (paper live, replay and modelled backtest kept apart) to Research ›
  Paper. Review labels and reports only (`ideas/outcome_records.py`, `ideas/performance.py`).
- **Tomorrow's watchlist** (T-2771, RESEARCH, advisory): the after-close `tomorrow_watchlist` job (after
  `outcome_records`) ranks the F&O stocks and indices on their stored closes (the scanner shortlist scoring on day bars,
  the equity setup detectors, NR7, 52-week high, next-session events), keeps the top N with each pick's idea type,
  level, backtest / paper record and lifecycle stage, and records which picks of the previous list became ideas and
  how they ended; one row per session in the paper-ledger file (`tomorrow_watchlist`, jobs writes, ideas reads). The
  premarket plan serves it with the GIFT NIFTY gap of its session: Morning brief, a Ideas line before 09:15, Home.
- **Evening stream list** (owner, 7 Nov 2026): the after-close `evening_stream_list` job writes the stocks without options
  that the next session's passes will watch (the scan's watchlist and open stock ideas, each with why) to
  `universe/evening_stream_list.json` on the shared data volume (`shared/contracts/evening_stream_list.py`). The
  collector reads it at start for its stream-only stocks; a missing or stale file falls back to the turnover ranking, and
  health `capacity.stream_list` says which is in use. Tomorrow's watchlist shows the list.
- **Market mood** (T-3747 / T-3748, INFORMATION ONLY, UNCALIBRATED): `core/ideas/mood/` composes one labelled read per
  index (every `kite_names` root) and per F&O stock from measurable parts (option positioning of the recorded index chain,
  breadth of the NIFTY 50 list or of all F&O stocks, India VIX, the GIFT NIFTY gap in the first hour, main-subject news
  tone, a stock's move against its VWAP), each with its reason and record; weights and cut-offs in `core/config/mood.yaml`.
  `GET /api/ideas/mood[?symbol=|/indices|/stocks|/insights]`; the recorder stores the indices' reads at the fixed read
  points with what followed (`mood.sqlite3`), the after-close job `mood_history` rebuilds the positioning part from the
  chain archive (jobs-state `mood/mood_history.sqlite3`). Shown on News › Insights, Home's index cards, the Option chain
  header, the Charts side card and as a chip on Ideas rows; it never gates, sizes, approves or silences an idea. The
  after-close job `fundamentals_news` extracts facts from the stored news of the watch names (shown in Insights).
- **Test a setup** (T-3103): Research > Test a setup edits every parameter of the alert filter (`shared/contracts/setup_evaluator.py`, moved from backtest/alert_filter.py by T-3503) and
  reruns it over the recorded ideas as a job: ideas writes one request (`setup_test_router`, owner only), the jobs loop runs
  `backtest.setup_runs` outside the change freeze, one heavy run at a time, read-only over the stores (`alert_filter_lab`, no Kite).
  Each new setup adds trial rows (`trial_ledger`) and the result page (`setup_view`) reads the one proof verdict. It changes no alert.
- **Research rules** (T-3231, RESEARCH, NOT CERTIFIED): `core/backtest/studies/research_rules.yaml` is the one list of pre-registered research
  rules (one row each: source, pre-registration, the study's own detector `module:function`, universe, timeframe, costs, registration day). The
  after-close `research_rules` job (`backtest/research_rules.py`) runs every row on the development sessions (holdout never read; cached while the
  span does not move) and forward on the sessions after the row was fixed, and writes each line's tier (PROVEN / SMALL EDGE / NO EDGE after costs,
  Holm over every counted try / BH over the primary lines) and the session's fired list to `<replay data root>/backtest/research_rules/`; Research >
  Tuning shows it through the research-loop read. Every rule x reading x layer is a try in the trial ledger. Never an idea, alert or order: a rule
  becomes a family only through `strategies.yaml`, certification and the owner's approval. Measured 6 Nov backup: 5 rules in 2.1 min, 282 MB.
- **Test a day** (T-1383): a sealed sandbox (`backtest/sandbox`: no network, no subprocess, no live DB) runs the live
  engines on a recorded day: each trading day by itself in the after-close chain (`test_day_run`, T-3101), or any
  recorded day from the button.
- **Automatic tuning with one-click approval** (T-1346): nightly candidate search, holdout scored once, forward paper
  track; only proven winners reach the owner, whose click is the only switch.
- **Option alerts** are on (the global `OPTION_PAPER_ONLY` switch was deleted, T-3744; a lane source in paper mode alone is labelled "Paper").

## 9a. Alert lifecycle: never alerted and then untold; looking forward (T-3549, owner 14 Nov 2026)
Owner rule: the user is never alerted and then has the alert removed; an alert sounds only after its checks held, and
once sent it is history: every later change is an update linked to it. The system also looks forward (holds over
several sessions, expiry and settlement windows, rolls, events ahead).

**Retraction paths found (develop `d0323ec58`, before this change).** What the user saw, what changed later, and how:
1. Options lane alert, `ideas/ideas/option_lane/record.py:239` (inbox `accept_in` -> alert service at the candle close,
   sound). Ideas re-judges the row on every build: `desk_action.py:675 lane_verdict` / `:697 _lane_live` (T-3489) flip
   TAKE -> WATCH on the next quote. The row stays but its status flips (and can flip back) with no time or record; the
   alert's words change in place (`:792 alert_verification`, `:808 stamp_alert_verification`: "Not verified: ...").
2. `READY_TO_TAKE`, `alerts/service.py:1178 report_ready_in` on the FIRST Ideas pass that said TAKE (no confirmation);
   a later WATCH re-words it in place to "No longer ready: ..." (`desk_action.py:798/805`); not recorded anywhere.
3. Entry alerts of an idea that ended, `alerts/service.py:236 _resolve_idea_entries` (T-1315) and the generic
   supersede loop `:181`: RESOLVED / SUPERSEDED at once, even when the closing fact was silent (an INFO expiry or
   withdrawal note, a closer in its cooldown). The alert left the open feed (`read(open_only)` `:696`,
   `alerts/feed.py:33`) with no word to the user: a silent disappearance.
4. Ideas row removal: the queue is PENDING rows only (`ideas/monitor.py:1960`); a due lapse leaves at once on a GET
   (`project_lapses` `:350`, `:1963`) and in the sweep (`_sweep` `:318`); approved / rejected rows leave too. Lane
   alerts came back as "Ended" info rows (T-3472, `desk_view.py:392`); every other idea whose alert sounded vanished.
5. Intake `NEW_IDEA` (owner decision T-3092: every new entry alerts, `alerts/facts.py:25`, `:76`): sounds labelled
   "Not verified"; then case 3 removed it when the idea ended. Kept by decision; the words did not say "not ready".
6. Shown as history, not retraction: `expire_due` (TTL, `service.py:301`), the user's own dismiss (`:490`),
   `resolve_position_closed` (`:271`, the user closed the trade). Paper ledger: a nightly rebuild replaces a session's
   paper rows (`ideas/paper_ledger.py:448`): a derived read, not an alert (a changed paper figure is a separate ticket).

**Lifecycle (implemented).** One rule, `ideas/alerts/lifecycle.py` (`step`, pure); one writer, `alerts/service.py`
(`lifecycle_in`, `close_track`); store = migration 12 (`alert_lifecycle`: one row per idea and IST session, its
current state; `alert_updates`: append-only, triggers refuse UPDATE / DELETE, each row linked to the alert). States:
CONFIRMING (Ideas says TAKE, not yet confirmed, silent) -> READY (the one sound) -> NO_LONGER_TAKEABLE(reason, time) /
STILL_VALID (silent updates) -> CLOSED / EXPIRED; NOT_CONFIRMED = ended while still confirming (never sent);
SETTING_UP = the intake NEW_IDEA of T-3092.
- *Confirmation before the first sound*: the Ideas page’s one rule must pass on `confirm_passes` consecutive Ideas worker
  passes spanning `confirm_seconds` (config/alerts.yaml `lifecycle`, UNCALIBRATED 2 / 10 s, registry
  `alerts.lifecycle`); every pass re-reads a fresh judged quote (liquidity OK, stop / T1 bounds, chase check: the
  T-3489 rule), so "bar closed + fresh OK quote + two passing re-checks" holds. A failing pass restarts the count and
  says nothing. An options lane alert is held at intake on the live store (`confirm_lane`, payload `confirm_first`,
  `service._hold_for_confirmation`): its NEW_IDEA is sent by Ideas pass once confirmed, stated "Ready, verified".
  The gate fails closed: an invalid block uses the committed values; nothing makes an idea Ready, it only delays and
  records the sound. Trade-off: about 10-20 s later than the lane's 10 s target (`option_lane.target_delay_s`
  measures the lane's decision, unchanged); bought: no 13 Nov style flip within seconds of the sound.
- *A sent alert is immutable*: later changes are `alert_updates` rows ("Was ready at 10:02. No longer takeable since
  10:08: Premium 7.50 is through the stop 8.00"; "Ended 10:40: the stop was hit"); the alert row is never changed by an
  update (its audit gets `UPDATE_<STATE>` events); `read()` attaches `lifecycle`; the feed's verification text is that
  line (`desk_action.lifecycle_verification`); Ready is still only said from a Ideas row judged TAKE now (T-3114).
  Failing is immediate (safety is never confirmed first); takeable again needs the same confirmation (no flapping sound).
- *T-3554 follow-ups (built)*: (1) each READY's full message as sent (the alert row's title and detail at that moment)
  and its evidence (checks passed, the judged quote with its own time, contract and legs, strategy and rule version,
  the confirmation it held through, valid until) is stored once in `alert_sent_messages` (migration 13, append-only,
  written only by `service._write_sent_message`; `service.sent_messages`, and `read(ids=...)` carries it);
  (2) DATA_UNAVAILABLE: a failing pass whose check could not run on its data (`desk_action.data_fault`: no quote, an
  unjudged quote, `no_price` / `unreadable` groups; a THIN quote is a setup failure) is its own update ("Data unavailable
  since 10:05: ... The setup itself was not re-checked"), never NO_LONGER_TAKEABLE; data back through the confirmation
  is STILL_VALID ("Still ready") on the same alert; (3) after NO_LONGER_TAKEABLE / CLOSED / EXPIRED / NOT_CONFIRMED a
  later setup that holds through the confirmation opens a NEW episode: a new READY_TO_TAKE alert that sounds (its own
  subject `idea:<id>:episode:<n>` and ref), linked (`detail.episode`: previous alert, first time), "Ready again,
  verified at 10:30: second time today, first at 10:02"; Ideas says "Confirming" until it sounds, then "Ready again";
  the earlier alert keeps its own last update; `alert_updates.episode` numbers them. T-4054 (owner 17 Nov 2026: one
  contract = one card and one alert): a READY whose contract and side (`desk_action.contract_key`) already has a sent
  alert that has not reached its own exit (its own earlier episode after NO_LONGER_TAKEABLE, or another idea's track
  still sent) is an UPDATE on that alert (`service.contract_alert`; "Ready again, verified at ..." or "Another rule
  agrees on this contract, ..."), no new alert and no sound; only after CLOSED / EXPIRED does a new episode get its own
  alert. The options lane joins a second rule's signal on a contract with a running lane alert at record time
  (`option_lane.agree.alerted_contract`, a SAME_SIDE log row), and Ideas folds every row of one contract into one card
  (`desk_view.one_per_contract`: a "N rules agree" chip, the names under "Rules that agree" from
  `agree.agreeing`, "Signals today"); (7) the paper-ledger rebuild
  writes `paper_ledger_revisions` (append-only, old and new value) for every stored figure it changes (a settling OPEN
  row is not a revision; a dropped row is) and the session read labels the row ("Revised 17 Nov: net R was +1.20 R,
  now +0.95 R").
- *T-3594 first-bar note (built)*: when the signal engine replaces a stock's tick-built first bar with Kite's settled
  candle (T-3593) after an alert of that stock went out, the alert gets ONE `alert_updates` row `FIRST_BAR_CORRECTED`
  ("First bar corrected at 09:21, after this alert was sent: ... high 805.00 -> 806.50. This alert keeps the levels it
  was sent with"), read from GET /bars' `first_bar` block (`bar_source.first_bars`); it is a note, never the alert's
  state (`service.NOTES`). Until settled, the decisions' opening-range text (confirmation, the lane's qualification and
  scenarios) says "opening range provisional (live ticks)".
- *Closing*: a closing fact first writes the CLOSED update; the entry alerts move to history only when the closing fact
  itself reached the user above INFO (a new alert of the same idea); a silent close keeps them open with the update
  until their TTL or the user's dismissal. ACTIVATED still replaces NEW_IDEA as the idea's next stage (both rang).
- *Ideas*: rows carry `lifecycle` (status "Confirming" / "No longer takeable" / "Ready again" with the line,
  `desk_view.idea_row`); an idea whose alert was sent and whose row left the queue stays as an info / watch row with
  its last state (`queue.why_none.lifecycle_rows`, `desk_view.lifecycle_row`; lane "Ended" rows take its words).
- *Intake (T-3092 kept)*: the NEW_IDEA text ends "Setting up, not ready yet" (`verification.lifecycle` SETTING_UP), so a
  later "not takeable" is never a reversal of a "take it".
- *Replay*: `backtest/sandbox/lifecycle_replay.py` runs the same `step` over a recorded day's Ideas verdict log
  (`card_verdict_log`, now in the day snapshot with `alert_lifecycle` / `alert_updates`) and the Test-a-day report
  carries `alert_lifecycle` (RECONSTRUCTED: a change log has no pass count; a verdict still holding the confirmation time
  later is observed once more). It compares replayed sends with the live `alert_updates` when present.
- *Multi-leg (design, not yet built)*: a strategy alerts as ONE unit (one lifecycle track per strategy id, the legs'
  quotes judged together: `trades/strategies.py` + `shared/contracts/strategy_math`); any leg stale or illiquid after
  the sound is an update of the package (NO_LONGER_TAKEABLE with LEG_STALE / LEG_ILLIQUID in the words), never a
  per-leg alert; protective long legs are listed before shorts; a roll is two linked events (close old, open new).
  Today every alert is single-leg, so the idea id is the track key; the package key waits for package alerts.

**Forward view (first slice, implemented).** `shared/contracts/forward_view.py` (pure, information only) over
`shared.session` (trading sessions to each expiry with its counting basis, exchange holidays ahead),
`shared/contracts/fo_settlement` (the dated stock-option delivery-margin window: "enters the 4-session window on Tue
17 Nov") and `config/event_calendar.yaml` (official URL and read date per row; UNVERIFIED rows say so). The trades
strategies read serves `forward` on every open strategy and single leg (`trades/strategies.forward_of`, carried through
the workbench read) and Trades > Strategies shows it as "Ahead". The F&O ban list is said only when the caller passes
NSE's list (else "not read for this view", never "not banned").

**Forward event calendar (T-3552, implemented).** One feed, `shared/contracts/forward_events.py` (contract
`forward_events/1`: each event has `event_id`, `kind`, `symbol`, `effective_at`, `source_url`, `published_at`,
`retrieved_at`, `verified`, `version`, `revisions`; each source a row KNOWN / UNKNOWN with its reason / NOT_COVERED),
built by `ideas/ideas/event_check.forward_feed` and served by ideas `GET /api/ideas/forward-events`
(`ideas/forward_events_router.py`). Trades reads it once per strategies read (`trades/strategies.ideas_feed`,
`forward_inputs`; 4 s timeout, a good answer reused 60 s; a failed read = every source UNKNOWN). Sources: expiries from
the daily instrument master (the cached Kite NFO list, never a weekday rule; stale after the previous session's close =
UNKNOWN), the NSE F&O ban list and NSE Clearing's MWPL levels (ban entry above 95%, normal trading again at 80% or
below: NSE Clearing Position Limits), results and board meetings (the NSE event-calendar / board-meeting downloads),
corporate actions (new `market_events` source `nse_corporate_actions`, NSE `/api/corporates-corporateActions`), the RBI
MPC schedule and `config/event_calendar.yaml` (the Budget only once announced). The store revises an upcoming
corporate action or result that moved (version + 1, the old date in `revisions`). The horizon is the longest open
strategy's remaining life and at least the next listed expiry (`forward_events.horizon_end`); the premarket plan's
21-day Events card stays a display. Act-now lines: a corporate action NSE adjusts contracts for (bonus, split, rights,
merger / de-merger, extraordinary dividend at 2% or more: NSE "Adjustments in case of Corporate Actions") on an open
leg's stock before the leg's expiry, and a leg whose strike or lot in the instrument master no longer matches.
**Not covered:** index rebalances (no NSE Indices reader) and the Union Budget date until announced.

## 10. Open gaps (29 Oct)
Closed since 22 Oct: per-row chain freshness (T-1175), the server's second F&O gate (T-1177), one indicator module
per language (T-958) with the copy guard (T-1180), one alert view-model (T-1181), advice apart from fill facts
(T-1185), decision and Ideas log lines (T-1188), AI egress (T-1258); T-1178 superseded.

Import exceptions added 30 Oct: `core/backtest/tools/strategy_research_study.py` imports the orchestrator's live rules
read-only to replay them (research report only, T-2350); listed in `docs/architecture/owners.yaml` like the other
research tools.

Import exceptions added 10 Nov (T-3291): `core/backtest/sandbox/lane_matrix.py` and `lane_evening.py` read the stored
evening lists and rebuild the evening ranking with the ideas service's own readers and ranker (research reports on
copies, never the live store); the options lane's regime router reads the backtest's one intraday regime classifier
(`backtest.core.regime_report.regime_at`) instead of a copy.

Import exception deleted 12 Nov (T-3004): the batch result file contract moved to `shared.contracts.batch_result`, so
the paper ledger no longer imports the jobs package. Eleven ideas -> backtest/jobs exceptions remain (gate version,
lookup, freshness, batch health); they need a jobs-written state file with a fail-closed reader.

Store added 19 Nov (T-4117/T-4118, v2 folded in): ai's `drishti.sqlite3` (aiad.providers.drishti: the Drishti credit
ledger, reservations and answer cache; domain ai_analysis) and Drishti news as one more source of the one news writer,
OFF by default (AIAD_NEWS_DRISHTI). Open: the Drishti key file is not mounted into the ai container (owner decision on
where the machine-only file lives), so nothing is sent until it is.

Exceptions deleted 15 Nov (T-3023): the session-options job and the nightly Kite archive read the option chains from
market-data's verified nightly archive (`shared.contracts.snapshot_archive`, the read side of `market_data.archive`),
and the Kite archive and the raw capture retention read the account rows over the trades API
(`GET /api/trades/personal/day-archive`, `trades.day_archive`, read through `shared.contracts.tracker_day_read`); each
fails closed (UNAVAILABLE with its reason, never an empty day). `DailyContext` (`shared.contracts.daily_context`) and the
risk.yaml reader (`shared.contracts.risk_rules`) moved to shared, so `backtest/selection/features.py` and
`backtest/core/certify.py` no longer import ideas. The collector's engine ledger read (`ideas/strategy_register.py`)
stays until a collector deploy serves it.

Import exception added 12 Nov (T-3299, MM-MVP-005): `core/backtest/tools/raw_ticks.py` reads the raw capture day with
the collector's own row rebuild (read-only replay query, no second copy of the schema).

`core/ideas/ideas/market_regime.py` reads NIFTY's closed day and week trend through the one research rule in backtest
(the morning market regime word; it replaced the deleted live alert filter's facts module, 8 Nov). In
`docs/architecture/owners.yaml`.
`core/backtest/tools/tomorrow_watchlist_side_study.py` imports the ideas service's watchlist ranking read-only to rebuild past lists (research only, T-3215); the live watchlist no longer imports backtest.
`core/backtest/tools/my_strategy_rules.py` imports the live My strategies pass (`ideas.ideas.my_strategies.scan`) so each live My strategy's nightly research rule is the rule that alerts (T-3244, owner 8 Nov 2026); backtest reads ideas, never the reverse.
The options alert lane (T-3266, 8 Nov 2026) is one package, `core/ideas/ideas/option_lane/` (watch, fire, contract, check, record, runner), run once per 1-minute close from the ideas worker; its day-replay acceptance lives in `core/backtest/sandbox/` (`lane_pass.py`, `lane_expected.py`, `lane_check.py`, `words.py`), which import the lane so the replay judges the rule that alerts (ticketed import exceptions in owners.yaml).

Structure moves of 29 Oct (no behaviour change, `543472879:docs/reviews/2026-10-29-service-structure-A.md` section 7):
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

Structure moves of 29 Oct, half B (no behaviour change, `543472879:docs/reviews/2026-10-29-service-structure-B.md`, T-2159):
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
- ai's knowledge routes are `ai/src/aiad/api/knowledge_routes.py`, registered by `create_app` at their old places (route
  table and order unchanged): the service-client set `/v1/knowledge/*` and the UI set `/v1/data/knowledge/*`. The two
  sets differ in guard and default limits, so both stay until a client-contract change merges them (review A4).

| Gap | Why it matters | Ticket |
|---|---|---|
| Collector shares the app's compose project; the minute Recorder runs in market-data | an app deploy or market-data restart can interrupt recording | T-2123, T-2105 |
| Live-signals restart replays the day's spool on the event loop | ticks / latest stall 8-27 s mid-session | T-2067 |
| Dropped ticks (queue overflow) leave no gap event | a hole in the bars nobody refills | T-1174 (in review) |
| Four candle builders | two answers for one bar | T-1176 (in review, owner) |
| One market-data owner, stage 3+ | the same data fetched twice | T-1520 |
| Signal rows stored before T-2837 hold both copies (new rows: the collector keeps a delivery log) | old rows only, nothing reads the old copy | removal needs a migration of live data: owner decision |
| Desk-to-trade link stored three ways | ambiguous association | T-1044 (blocked) |
| Server news store still kept | rollback copy only | T-1257, T-1259 |

## 11. Interfaces (short form; the code and its tests are the full contract)
Folded from the retired contract docs (T-2529, 31 Oct 2026; old text in git history, see `docs/PROCESS.md` section 10).
- **Change events** (T-586, `core/ideas/events.py`, route in `core/ideas/api.py`): `GET /api/ideas/events` is a
  server-sent stream (never gzipped, `Cache-Control: no-cache, no-transform`; browsers only through the web app's
  `/api/ideas` proxy). Frames: `: connected`, `: heartbeat` after 15 s idle (no frame for 30 s = reconnect),
  `event: change` (`type`, `ids` up to 50 else `truncated`, `seq`, `epoch`, `at`, `schema` 1) and `event: resync`
  (`slow_consumer`, `gap`, `restarted`, `bad_last_event_id`). Types: `new_idea`, `idea_state_changed`, `inbox_changed`,
  `alert_raised`, `alert_acked`, `position_changed`, `quote_freshness_changed`, `monitor_changed` (T-1380: the one
  `/monitor` re-read hint), `desk_view_changed` (T-3266: the Ideas page’s one prepared read `GET /api/ideas/desk/view`,
  core/ideas/desk_view.py, rebuilt from the monitor build while a Ideas is open). Hints go out only after COMMIT, one per type per transaction, in `seq` order; a 256-frame
  queue per subscriber and a 256-frame ring for `Last-Event-ID` resume; replay stores never publish. An event says
  what changed, never what it now is: polling stays the fallback and the data source. In the browser one leader tab
  holds the stream (`core/web/lib/data-hub.js`); `desk-poll.js` maps types to reads; covered reads poll every 120 s
  while the stream is open. Alert ids (T-911): `sha256(kind|subject|IST session)[:24]`, repeats `<alert_id>#n`.
- **Platform health** (T-491, `core/ideas/system_status.py`): `GET /api/ideas/system/status`, schema `mm.system_status.v1`,
  always HTTP 200, read-only, cached `SYSTEM_STATUS_CACHE_SECONDS` (5 s; callers never wait, a refresh serves the old
  snapshot with `refreshing: true`), each source in a worker thread with its own timeout (2 s). Sources `workers`,
  `services`, `kite`, `data`, `incidents`, `watchdog`, `http_5xx`, each `OK | WARN | FAULT | UNAVAILABLE` with
  `observed_at`, `age_seconds`, `reason`; `overall` is FAULT if any source is, else DEGRADED on any WARN or UNAVAILABLE.
  Nothing reads OK without evidence; UNAVAILABLE shows as unknown, never green. Alarm codes: `WORKER_NOT_READY`,
  `WORKER_DEGRADED`, `SERVICE_DOWN`, `KITE_EXPIRED`, `INCIDENT_NEEDS_HUMAN`, `WATCHDOG_STALE`.
- **Logs, every service in one place** (T-3414, `core/ideas/operations_logs.py`, page System › Logs `/logs`):
  `GET /api/ideas/operations/logs?service=&level=&since=&until=&q=&limit=`, owner-only at the front door, read-only.
  It reads the one observability store (`operational_events`: every service's WARNING+ records and named INFO events
  through `shared.observability`; successful request rows and `page_timing` are not log lines, a 5xx that is not an
  expected unavailable state is an ERROR) joined with the watchdog's `incidents.jsonl`, the deploy marks and the
  probe's restarts. `since` = `15m` / `1h` / `today` (IST) / ISO (IST when naive); `level` = the lowest level shown.
  Answer: `items` newest first, `pinned.errors` / `pinned.incidents`, `counts` per service x level over the whole
  window, `truncated` past 20,000 rows, `not_collected` (ai, the web server's own console, batch programs' plain output).
  No new storage: retention is the store's archive-before-prune.
  **Whole day** (T-3477): every container's full docker log, both compose projects, copied by the host watchdog every
  run and by `Run-Docker.ps1` right before a recreate or removal (`deploy/docker/log_copy.py`: per-container cursor in
  `<state>/log-copy.json`: last time + the identities of its lines, a journal so a crash never copies a line twice,
  T-3537; credentials, e-mails, phone numbers and id values redacted when written) into
  `local-data/docker/logs/<IST date>/<service>/<IST hour>.log`, kept `deploy/ops.conf` `LOG_COPY_KEEP_DAYS` (14) days and
  under `LOG_COPY_MAX_MB` (older hours cut to their error lines first); a failed pre-recreate copy is tried once more,
  then printed as a red WARNING; the copy time and size in `storage.json` `day_logs`. ideas reads it
  read-only (`MARKETMIND_DAY_LOGS_DIR`): `GET /api/ideas/operations/logs/day?day=&service=&hour=&before=&q=&limit=` (one
  hour part a page at a time, newest lines last, at most 2,000 lines and 4 MB read per answer; owner-only like `/logs`).
- **Slow pages and APIs** (T-1661, `shared/observability/page_timing.py`): `GET /api/ideas/operations/slow`, schema
  `mm.operations_slow.v1`, cached 30 s. Items: `page` (settled time from the web beacon `core/web/lib/page-timing.js`),
  `read` (a browser `/api/*` read), `api` (a service route from `http_request` rows); streams are never items. Over
  budget = sample-weighted p95 above the budget in `core/config/ui/perf-budget.json` with enough samples; INCIDENT =
  over budget for the last 15 min (`over_s >= 900`); `kind` + `name` is the auto-ticket key. Start windows (T-2216): a
  row inside `operations.startup_grace_seconds` after a restart (the probe's `restart_events` and this process's
  restart signal, `ops_board.start_windows`) is never judged against a budget; the answer's `startup` block shows the
  rule, the windows, `requests_left_out` and `over_budget_in_start` (items over budget only during a start). Switch:
  `deploy/ops.conf` `PERF_CAPTURE_ENABLED` (off = no beacon, no rows, `enabled: false`). **Retire the dev perf
  capture** by deleting, in one commit, the beacon and its Shell loader, `SlowPages.jsx`, `page_timing.py`, the `/slow`
  route and its ops-board cause, the `capture` section of perf-budget.json and their tests; keep `nearest_rank`, the
  request telemetry's `route` / `caller` fields and the budget defaults (the smoke and the probe read them).
- **Personal trades** (`core/trades`): your own Kite positions, tracked read-only as evidence beside core's rule
  levels ("decision support, not advice"). Every per-leg figure comes from the day's fills, computed once in
  `trades/fills_basis.py` (`FILLS_FIFO_V1`, T-253; Kite's day average is never used). A leg is one flat-to-flat run in
  one contract; a trade is a completed leg. Realised is FIFO; `anchor_entry` (first fill) anchors the rule levels.
  The P&L contract (T-620, `pnl_contract`, `TRACKER_PNL_CONTRACT_V1`): `gross_since_entry`, `charges_since_entry`,
  `net_since_entry`, `pnl_today`, `charges_today`, `net_today`, each with a `_reason`; unknown is null, never 0; every
  service passes these through and never recomputes them. An open leg whose fills were never stored gets
  `gross_since_entry` ESTIMATED from Kite's average entry at the row price (basis `ESTIMATE_AVERAGE_ENTRY_NO_FILLS`)
  and `net_since_entry_estimate` (entry + exit charges as one order per side); its `pnl` / `unrealised` stay null. A
  read with no fills for a contract (journal not captured yet, or after midnight the new day's empty journal) never
  wipes the fills a leg kept from an earlier read of the same session: the leg is rebuilt from them while they add up
  to Kite's quantity (`leg_from_stored`, T-2804). The Tracker's journal read names the broker session
  (`session_date`, `_journal_day`: after midnight the previous session until Kite resets its book), never the server's
  calendar day (T-2809). A leg carried from an earlier session is seeded with its own entry fills from the broker
  service's stored fills (`carried_entries`: net quantity added back over the stored sessions to Kite's overnight
  quantity proves where the leg started; FIFO remainder, each fill listed with its `session`, carry basis
  `STORED_SESSION_FILLS_FIFO_V1`); only when the store does not hold them is its entry Kite's average, said in
  `fills_reason` with the store's reason (Kite `/trades` is today only). The Trades calendar (`analytics.booked_calendar`,
  T-3089) shows the P&L booked each day from those stored fills (`fills_basis.booked_by_day`: every exit on its own day,
  FIFO from the legs' own fills, minus that day's orders' charges); today's open legs are a separate figure, and the
  equity curve, overview and "Daily figures" stay per closed trade. The
  open risk at the stops (day block, `/risk-day`) sums each open leg's `risk_now` inputs (since entry, `since_entry` in
  `risk_inputs`), a locked-profit leg counting 0. Personal trades never count in core's risk-day state. Kite
  returns only today's orders; older history comes from the daily `trade_journal` capture and a Console tradebook CSV
  import. Costs (`config/costs.yaml`) cover bought options only; other kinds report gross. Tracker settings are
  environment variables read in `trades/personal_trades.py` (defaults there).
- **Strategies: one parent, its legs** (T-3525, owner 14 Nov 2026, multi-leg platform Phase 0). Any trade is a
  strategy of one leg or several, with one combined P&L. Owner: trades (`trades/strategies.py`, store = the Tracker
  database, migration 14; `owners.yaml` `strategies`); the vocabulary and the one combination rule are
  `shared.contracts.strategy_legs` (pure), so ideas and trades say a leg the same way.
  `strategy_instances` (strategy_id, source IDEA / PERSONAL / PAPER + source_ref, thesis, underlying, direction
  BULLISH / BEARISH / NEUTRAL, horizon, family, status = last event, account_id, origin, suggestion_id);
  `strategy_legs` (leg_key `<ref kind>:<id>` UNIQUE, so a leg is in one strategy only; ref_kind PERSONAL_LEG /
  IDEA / PAPER + leg_ref: a reference to the personal_positions row, idea or paper row, never a copy of its fills;
  transaction_side BUY / SELL, position_effect OPEN / CLOSE, instrument_type EQUITY / FUTURE / OPTION, option_right
  CE / PE (required with the strike for an option, CHECK), role SINGLE / BASE / PROTECTION / LONG_WING / SHORT_WING /
  UNDERLYING / OTHER, quantity_ratio, lot_size, expiry, strike, exchange, tradingsymbol, instrument_token);
  `strategy_events` (PROPOSED, QUALIFIED, PAPER, ENTERED, ADJUSTED, CLOSED, EXPIRED, SETTLED). Rules: a side contrary
  to the quantity's sign is refused (a short put is SELL + PE, never a long put); the strategy P&L is its legs'
  realised + open P&L added once each (`combine`; a leg listed twice is refused), and one unknown leg figure makes
  it unknown with the leg named; it is a view of the legs, never added to a day total beside them. A single leg is
  its one-leg strategy derived on read (IMPLICIT; personal legs in the strategies read, ideas in the idea case read's
  `strategy` subject): nothing is stored or migrated for it. Groupings the system finds are SUGGESTED, never stored:
  each protective hedge (`trades.hedges` groups carry `strategy`, family PROTECTIVE_HEDGE; their monitoring is
  unchanged) and open legs of one account and underlying opened within `SUGGEST_WINDOW_MINUTES`; the owner confirms
  one with `POST /api/trades/personal/strategies` (the web write proxy + service token; one account, one
  underlying), read at `GET /api/trades/personal/strategies[/{id}]` (owner-only, under `/api/trades/personal`).
  Later phases, named and served as unknown until built (`LATER_PHASES`): stored per-leg marks, Greeks and margin
  snapshots, research runs. No order code: nothing here places, modifies or cancels an order.
  **Phase 2 workbench** (T-3527): the same POST stores an idea's or paper strategy (`source` IDEA / PAPER, legs stated
  in full and checked like a personal leg; migration 15 keeps their quantity, entry price and underlying, NULL for
  personal legs, and allows DISSOLVED). `StrategyBook.settle` (run before each read) writes CLOSED (every leg closed
  before the last expiry instant), EXPIRED (`shared.session.option_expiry_at` passed) and SETTLED (expired, every leg
  closed), each once. The owner ungroups with `POST /api/trades/personal/strategies/{id}/dissolve` (a DISSOLVED event
  keeps the legs; the legs are free again). `GET /api/trades/personal/strategy-workbench` (`trades/strategy_workbench.py`,
  read only) joins every stored strategy, single leg and suggestion with `shared.contracts.strategy_math`: payoff (net
  debit / credit, max profit / loss, `UNLIMITED` in words, breakevens, curve; EXACT), mark (quotes labelled LIVE / STALE
  / OFF_MARKET / MISSING, Greeks MODELLED), stress, Kite's basket margin calculation through market-data for every
  stored strategy and open single leg (T-3551: 1 to `kite_api_catalogue.CALCULATION_LEGS` legs; kept
  `kite_calcs.MARGIN_SECONDS`; never shown as the max loss) and the legs' charges at their entry prices from Kite's
  charges calculation (`strategy_math.read_charges`, market-data `GET /api/kite/charges/legs`; the modelled charges in
  its place, labelled MODELLED, when Kite cannot answer; entry side only). A part it cannot state is
  unknown with the reason. Page: Trades › Strategies (`/trades?tab=strategies`,
  `components/trades/strategies/`): vertical cards, payoff chart, stress table, confirm / ungroup for the owner, no
  order controls.
- **Portfolio risk** (T-3528, owner 14 Nov 2026, multi-leg platform Phase 3; supersedes T-3517). INFORMATION ONLY
  (D-006): `trades/portfolio_risk.py` at `GET /api/trades/personal/portfolio-risk` (owner-only) reads the open
  personal legs grouped as the strategy store groups them and serves: net Greeks per underlying and in total
  (`strategy_math.mark`; rupees for a 1 % move, theta per session, vega per vol point; a leg without a price or IV
  makes every sum it is in unknown with the leg named, never 0); concentration by underlying and sector (share of the
  book's rupee delta; sector from the NIFTY 500 list, `pullback_read.sector_fact`); one combined stress
  (`strategy_math.stress` once per underlying so its legs net first; every underlying together, a correlated move by
  each underlying's 60-session daily beta to NIFTY from market-data's recorded daily bars, IV shifts, one session of
  decay, a correlated gap by the measured gap beta, `at_open.leg_beta`); the margin now per account (Kite's basket
  margin calculation via `kite_calcs.BasketMargins` of all the account's open legs, one leg or many; unavailable stays
  unavailable); each protective hedge's stressed
  loss with and without the protection and its cost. The correlation (and beta) is the one shared rule
  `shared.contracts.correlation` (moved out of `ideas/exposure.py`, which uses it). The stress is a modelled change,
  not a drawdown: certification `max_dd_r` (R, entry order) and research rupee drawdown (exit minute) are different
  measures and the read shows neither. No gate imports it (test `trades/tests/test_t3528_portfolio_risk.py`); the
  Trades page shows it as the "Portfolio risk" card.
- **Spreads, fills and one net** (T-3132, 6 Nov): an unquoted side reads the measured table `config/friction_table.json`
  (`option_charges.friction_for`; built by `backtest.tools.friction_table` from recorded Kite quotes: not independent, one
  rising market). A quoted side pays no spread on top of its fill. An entry fills at the first quote at or after its trigger,
  floored at it; a stop at the first quote showing it broken; a target at its level only on a recorded bid touch, else the
  first bid after, or labelled `touch, no quote`. `option_charges.trade_net` is the one net of a trade for every screen; the
  cost filter reads the live spread, else the table. Old paper sessions keep their own cost base (`config/paper_ledger.yaml`).
- **Initial and current stop** (T-543, 9 Oct): a long option's initial stop is always below entry (`staged_levels` and
  `premium_levels` return no levels otherwise); after targets the trail moves the current stop, which may then sit at
  or above entry by design. Level checks (`level_check.annotate_levels`) validate the initial stop and report
  `stop_trailed` separately.
- **Order updates** (T-1552): live-signals passes Kite's WebSocket order updates through read-only at
  `GET /orders/updates?after=<seq>` and `/orders/stream` (500-update ring, `missed: true` when it dropped unread ones;
  user ids dropped; memory only, never logged).
- **Backtest evidence** (T-190, `core/backtest/core/`, `config/backtest.yaml`): two layers, never mixed:
  `REAL_OPTION` (real Kite 1-minute premiums of live contracts; expired contracts have no Kite history, so only the
  last 2-3 months) and `MODELLED` (the underlying's candles with a configured synthetic contract; no IV changes, today's
  lot sizes). Stats per (symbol, family, side) after costs in `<data root>/backtest/stats.json`; the most recent 25 % of
  sessions is the holdout, never used to tune (T-052, T-187); the card and the gate read development numbers. Test
  mode (`core/backtest/settings.yaml` `test_mode.enabled`; `MIA_TEST_MODE=0` forces it off) is refused while NSE is
  in session; replay runs write their own sandbox database and every message starts with "TEST / HISTORICAL REPLAY".
- **Candles and corporate actions** (T-820): Kite re-adjusts an equity's past candles on an ex-date; indices are not
  adjusted. Every kept candle store re-reads an overlap (ideas daily bars 10 sessions, the 1-minute archive 7 days,
  the chart cache 7 sessions) and replaces its series when a past close moved. T-2636: market-data serves held days
  without asking Kite, so an overlap re-read must use its `recheck=true` history read (fresh from Kite once per token,
  interval and trading session, `shared.session.session_of`; a moved held close drops every held day of the token);
  the chart check and the ideas daily check (T-2638: once per symbol and session; equities only; `readjusted` or a
  moved close refetches the series and drops its held contexts) use it. When Kite applies an adjustment is
  UNVERIFIED (not in the Kite Connect or Zerodha support docs, retrieved 2026-11-01).
- **One market-data owner** (T-1520): every Kite call goes through market-data except the named exceptions in
  `owners.yaml` `kite_gateway` (guard `tests/ops/architecture/test_kite_gateway.py`). Stage 2 (one queue per endpoint
  class, single flight, day-piece history cache) is live. Stage 3 is built behind switches: live-signals leases
  contracts, and the few stocks the morning's settled scan adds after the collector read its list (T-3195, tier C, at most
  `stream_leases.STOCK_LEASE_MAX`), (`POST /leases`, tiers D positions / C candidates, `config/signal_engine.yaml` `leases`) and builds their
  1-minute bars from the stream with one back-fill per lease; decisions read option bars by
  `ideas.option_bars_source` (`kite_history` default, `stream`, `measure`) until a recorded day passes the comparison
  harness (`core/backtest/tools/stage3_compare.py`).
- **Kite Connect v3 API audit** (T-3551, owner 14 Nov 2026: "make sure we utilise kite api for whatever use its
  available ... margin calculation and all those"). Source: the Kite Connect v3 docs, https://kite.trade/docs/connect/v3/
  and its pages user, orders, gtt, alerts, portfolio, market-quotes, historical, margins, mutual-funds, exceptions,
  retrieved 2026-11-14. Rate families (exceptions page): quote 1 req/s, historical 3 req/s, order placement 10 req/s,
  all other 10 req/s; MarketMind spaces each at 70 % (`core/config/kite_limits.yaml`, `core/kite_limiter.py`). The
  owner's screen list with switches is `core/config/kite_api_catalogue.yaml` (System > Kite and accounts). USED = a
  caller exists; NOT USED = read-only, no caller; FORBIDDEN = a write (CLAUDE.md: no order, GTT, alert or position
  write, guard `tests/ops/test_t2498_no_order_path.py`). The three calculation POSTs are the only Kite POSTs, each named
  with its source in `core/market_data/kite_calculations.py` CALCULATIONS (each calculates; nothing is ordered).

  | Endpoint | Method | Purpose | Status (where) | Family | Value for MarketMind |
  |---|---|---|---|---|---|
  | /session/token | POST | the day's access token | USED `broker/src/services/kite_auth_service.py:24` (live machine login only) | other | the session |
  | /session/token | DELETE | API log out | NOT USED (would log the live machine out) | other | none |
  | /user/profile | GET | user, exchanges, products | USED `broker/src/services/broker_positions.py:833`, `market_data/account_api.py:36` | other | which segments are on |
  | /user/margins | GET | funds of both segments | USED `market_data/account_api.py:36` (permission probe) | other | probe |
  | /user/margins/:segment | GET | funds of one segment (equity, commodity) | USED equity `broker/src/services/margins_service.py:37`; commodity NOT USED | other | opening / live balance; commodity: no MCX trading |
  | /portfolio/holdings | GET | delivery holdings | USED `broker/src/services/holdings_sync_service.py:90` | other | Portfolio |
  | /portfolio/positions | GET | net and day positions | USED `broker/src/services/broker_positions.py:792` | other | Trades tracker |
  | /portfolio/holdings/auctions | GET | held stocks in an auction | USED `shared/contracts/gateway_reads.py:19` | other | auction warning |
  | /portfolio/positions | PUT | convert a position's product | FORBIDDEN | other | - |
  | /portfolio/holdings/authorise | POST | demat (TPIN) authorisation | FORBIDDEN | other | - |
  | /orders | GET | the day's order book | USED `broker/src/services/broker_positions.py:679` | other | journal, order states |
  | /orders/:order_id | GET | one order's states | USED `broker/src/services/broker_positions.py:693` | other | rejection reasons |
  | /trades | GET | the day's fills | USED `market_data/kite_charges.py:201`, `shared/contracts/gateway_reads.py:14` | other | FIFO entries, charges check |
  | /orders/:order_id/trades | GET | one order's fills | NOT USED | other | small: /trades already joins by order id |
  | /orders/:variety, /orders/:variety/:order_id | POST / PUT / DELETE | place / modify / cancel | FORBIDDEN | order | - |
  | /gtt/triggers | GET | active and 7-day GTTs | USED `broker/src/services/broker_positions.py:599` | other | stop / target shown |
  | /gtt/triggers/:id | GET | one GTT at any age | NOT USED | other | small: an old GTT's fate |
  | /gtt/triggers, /gtt/triggers/:id | POST / PUT / DELETE | create / modify / delete a GTT | FORBIDDEN | other | - |
  | /alerts | GET | your Kite alerts | USED `shared/contracts/gateway_reads.py:19` | other | Home "Your Kite alerts" |
  | /alerts/:uuid/history | GET | when an alert triggered | USED `market_data/account_api.py:66` | other | trigger time + market data |
  | /alerts/:uuid | GET | one alert | NOT USED | other | none: the list carries each |
  | /alerts, /alerts/:uuid | POST / PUT / DELETE | create / modify / delete alerts (ATO places orders) | FORBIDDEN | other | - |
  | /quote | GET | full snapshot, depth, OI, circuits (500 names) | USED `market_data/kite.py:598` | quote | quotes, chains |
  | /quote/ltp | GET | last price (1,000 names) | USED `market_data/account_api.py:37` (probe) | quote | probe |
  | /quote/ohlc | GET | OHLC + last price (1,000 names) | NOT USED | quote | small: /quote covers it |
  | /instruments/:exchange | GET | one exchange's instrument CSV | USED `market_data/kite.py:644` (NSE, NFO, BSE, BFO, NSEIX) | other | the instrument master |
  | /instruments | GET | every exchange's CSV | NOT USED | other | small: MCX / CDS not traded |
  | /instruments/historical/:token/:interval (oi=1) | GET | candles; OI with oi=1 | USED `market_data/kite.py:738`; option OI history `market_data/chain.py:842`, `backtest/tools/fetch_history.py:79` | historical | charts, backtest, option OI research |
  | same with continuous=1 | GET | futures day candles across expiries | USED `market_data/kite.py:723` | historical | futures backtest history |
  | /margins/orders | POST (calculation) | each order's margin with positions | USED `market_data/order_margin.py:105` (Ideas one-lot margin) | other | one contract's margin |
  | /margins/basket (consider_positions, mode=compact) | POST (calculation) | a basket's margin with the spread benefit | USED `market_data/basket_margin.py:98`: hedged pairs `trades/kite_calcs.py:303`, strategy workbench `shared/contracts/strategy_math.py:548` (T-3551: single legs too), portfolio margin per account `trades/portfolio_risk.py:520` (T-3551: any leg count) | other | every strategy / book margin; never the max loss |
  | /charges/orders | POST (calculation) | virtual contract note per order | USED `market_data/kite_charges.py:176`: today's fills check, and T-3551 a strategy's legs at entry prices (`GET /api/kite/charges/legs`, `strategy_math.read_charges:573`, workbench `trades/strategy_workbench.py:124`) | other | Kite's own costs; the model (`option_charges`) stays the backtest cost and the labelled fallback |
  | /mf/holdings, /mf/sips, /mf/orders, /mf/orders/:id, /mf/instruments | GET | fund units, SIPs, fund orders, fund list | NOT USED | other | outside F&O decision support; a wealth view if the owner asks |
  | WebSocket full mode + order updates | WS | ticks, depth, OI; order messages | USED `collector/collector.py` (KiteTicker) | 3 connections / key | the live stream |
  | Postbacks, Publisher | push / JS | order postbacks; offsite order basket | NOT USED (postback needs a public URL) / FORBIDDEN (places orders) | - | - |

## 12. Code layout (MVC layers) and the route inventory
Folded from the modular-architecture note and the MVC migration ledger (T-2529). Guards:
`tests/ops/test_modular_architecture_doc.py`, `tests/ops/test_app_mvc_migration_inventory.py`.

### Current structure
Pages and views are Next.js pages such as `core/web/app/system/page.jsx` with components under `components/`;
HTTP controllers are Next route handlers such as `core/web/app/api/kite/credentials/route.js` and the FastAPI routers;
the browser's client service is `core/web/lib/api-client.js`; Python DTOs live in `core/broker/src/dto/` and services
in `core/broker/src/services/` beside `core/broker/src/controllers/`; domain logic stays with its owner
(`core/ideas/ideas/`, `core/trades/`, `core/collector/`).

### Responsibility rules
Pages render and collect input, with explicit loading, stale, unavailable and error states, and never call a broker,
a database or a risk rule. Controllers only parse, check access, call one service and map the result to a DTO and a
status. Services perform one named action and import no React, `NextResponse`, FastAPI request or another service's
private package. DTOs are explicit allowlists that omit secrets, internal paths and raw provider payloads. SQLite stays
behind the owner's repository (WAL + busy_timeout helpers).

### Target folder conventions
`core/web/features/<feature>/{components,client,server,dto,domain}` and
`core/<service>/{api,dto,services,domain,repositories,tests}` are destinations for new code and gradual extraction;
never create empty folders or move stable packages only to match the picture.

### Service and dependency boundaries
Page / view -> feature client -> same-origin controller -> service -> domain policy or repository / adapter.
Do not import Python code across service boundaries, and no browser page calls a container API directly.

### Migration sequence
One feature at a time: a characterization test first, then DTO extraction, then the service, then the page as a pure
view; URLs, methods, contracts and visible behaviour stay the same. The Settings Kite credential save was the first
flow: neither API key nor secret is ever returned to the browser or logged.

### Required checks for each extraction
A test that fails on the old behaviour; controller tests for invalid input, refusal, upstream failure and safe
mapping; service tests on fakes (never live Kite, never an order call); DTO redaction tests; logs only through
`shared.observability`.

Route inventory (the page/view -> controller -> service -> DTO boundary; the counts are guardrails kept current by the
inventory test):

| Surface | Pages / route modules | HTTP handlers | Domain owner |
| --- | ---: | ---: | --- |
| Web Next.js pages | 14 | — | web client views |
| Web Next.js API | 0 pages | 11 across 8 route modules | same-origin controllers |
| Server FastAPI | — | 79 declarations | Server |
| Orchestrator FastAPI | — | 186 declarations | Orchestrator |
| Trade Tracker FastAPI | — | 49 declarations | Tracker |
| Insight Data FastAPI | — | 49 declarations | Insight Data |

Waves: 1, the Settings credential save: Complete as part of the broker feature extraction.
2, broker and account routes: All 10 route modules delegate to a shared controller and server service with response
DTOs.
The migration remains incomplete: waves 3–6 are still open (portfolio and trades, market insight and charts, the
remaining pages, the Python routers).
The migration is complete only when every page and every declared HTTP handler of the table above is accounted for in
its target layer.

## 13. Target map: one role per module and service (T-4131, owner 19 Nov 2026)
Owner, 19 Nov 2026 night: every module and service has one role, and the v2 POC standards (request and response
logs, timings with budgets, one error shape, security middleware; v2 ADR-0002 and ADR-0003) apply to every service.
Ownership stays `docs/architecture/owners.yaml` (section 2); this map says how each owner's code is layered and in
which order the services move. Guard: `tests/ops/architecture/test_t4131_layers.py` (in the guard manifest).

**Layers inside a service** (the v2 rule, kept to the existing package names; never a move only to match the picture):

| Layer | Holds | Never holds |
|---|---|---|
| controller (a FastAPI router or a command line) | parse the request or the arguments, call ONE service function, map the answer to a DTO and a status (or a printed line) | SQL, file reads and writes, HTTP calls to providers, business rules |
| service | the business rules, one named action per function; plain Python, tested without HTTP | SQL, direct file I/O, FastAPI request objects, another service's private package |
| repository | every read and write of the service's store (SQLite through `connect_db()` / `Repository.connect()`, or files), returning DTOs | rules, HTTP |
| DTO | the shapes (TypedDict / pydantic) and the rules that belong to a shape (conversion, identity) | I/O of any kind, the clock |
| adapter | one outside system (NSE, Kite, the release calendars, another service's HTTP API) | rules about what to do with its answer |

Every public function, class and module has a docstring that says what it does for the user, what it reads and
writes, and what makes it fail.

**One HTTP chain for every FastAPI app** (`shared.observability.http_chain.install_http_chain`, extending what
existed; logging stays in `shared.observability`), outermost first: `RequestTelemetry` (request and correlation id,
the `http_request` row), `RequestLog` (one plain console line per request and answer with the correlation id, the
route time and its budget from `core/config/ui/perf-budget.json` through `page_timing.api_budget`; secrets and the
portfolio and account bodies hidden; colour only on a terminal), `SecurityHeaders`, `BodyLimit` (1 MiB unless the
service sets its own; 413), the existing cross-site guard, and the one error shape (`shared.observability.errors`:
`{action, outcome, reason, hint, detail}`; `detail` keeps FastAPI's old field while callers move to `reason`). Each
service keeps its own auth (service tokens, the web proxy's session).

**Per service: its one role, its layers today, its migration order** (the moves: T-4132). Order rule: smallest blast
radius first, the protected capture last, nothing that another agent holds that night, each service in its own release.

| # | Service (owners.yaml) | One role | Layers today | Chain | Next step |
|---|---|---|---|---|---|
| 1 | jobs: `core/market_events` | download the scheduled market events, keep the last good copy, answer as-of queries | controllers `cli`, `combined_oi`; services `service`, `mwpl_service`, `ban_retry`; repository `repository`; DTOs `dto`; adapters `sources`, `releases` (T-4131 done) | no HTTP app | stays the reference slice |
| 1 | market-data: `market_data/replay.py` (REPLAY app) | serve one recorded session's option quotes off-hours | one module (routes + tape reads) | installed (T-4131, first app) | split controller / service with the market-data API |
| 2 | jobs: `fundamentals`, `data_quality`, `strategy_lab` | company facts; data checks; strategy configs | mixed modules | no HTTP app | the same split as market_events, one package per ticket |
| 3 | market-data (`market_data/api.py`) | Kite REST market data: quotes, instruments, history, option chain | routes in `api.py` call domain modules; SQL in `snapshots` / `history_days` modules | installed (T-4132; account, margin, charges and Kite diagnostics bodies hidden) | routes to controller modules; a deploy in session needs the owner's reason, so off-market |
| 4 | trades (`trades/api.py`) | the owner's positions, fills, P&L, strategies (monitor only, never decide) | routers + `fills_basis`, `strategies` | installed (T-4132; every `/api/trades` body hidden) | the route handlers' SQL moves into `trades.storage` |
| 5 | broker (`broker/src/app_factory.py`) | Kite session, login and account reads; chart cache | already `controllers/`, `services/`, `dto/` | installed (T-4132; portfolio, account and Kite bodies hidden; body limit = its largest upload) | the controller SQL left in services moves to repositories |
| 6 | ideas (`ideas/api.py`) | decisions, gates, alerts, the approval inbox | routers under `ideas/ideas/router`; T-4133 split the files over 1000 lines by role, the code moved as it was: the idea store into `store.py` (class + save path) with `store_schema` (DTO), `store_rows` (logic) and the repository parts `store_migrations`, `store_market`, `store_offers`, `store_links`, `store_reads`; `desk_row_kinds`, `desk_why_none`, `desk_view_words`, `research_drift`, `alert_review_tags`, `ops_board_history`, `monitor_settings`, `quote_rules` out of their parents. Still over 1000: the alerts service (its one-writer guard, T-911, names one file), `liquidity.py` (the quote fetches; backtest imports it) and `api.py` (one `create_app` closure: the router moves) | installed (T-4132, outside the service-token guard and the frame headers so a refused write also gets its ids and the Desk's frame headers are kept; the capital and risk reads are hidden) | one router at a time with its repository |
| 7 | ai (`ai/src/aiad/api/app.py`) | local AI: models, news ingestion, RAG, AI APIs | its own folder rules (`ai/AGENTS.md`) | exception | chain through the shared package once ai's image carries it |
| 8 | collector (`collector/service.py`) | the one Kite WebSocket, observe-only | engine + its HTTP face | exception | last, off-market only (`mm deploy collector`), never in the session hold |

The web app (`core/web`) keeps section 12's page / feature-client / controller rules; its own chain is the Next.js
server's and is not part of this map.

## 14. Order layer (approved as the plan by the owner 21 Nov 2026, stage 0 only is built; D-015)
Stage 0 exists in code: the dry-run path (core/trades/dry_run_*) with its pre-trade controls (order_controls.py), rate planner
and broker-reply states (order_rate.py), pure risk engine (risk_engine.py) and reconciliation plan (order_reconcile.py), all
pure, all on the dry-run record, none sending anything. Stage 1 (this layer, the owner approving every order) and stage 2
(supervised automation) are NOT built and wait for the readiness gate (`python -X utf8 scripts/algo_readiness.py`) and the
owner's written yes. Values are UNCALIBRATED proposals unless a source is named; a source marked UNVERIFIED was not read in
full. The default of the running app stays: no order.

### 14.1 Where it lives and how it stays unreachable
- **Own package and service:** top-level `orders/` (beside `core/` and `ai/`), compose service `orders` in its own compose
  project `<stack>-orders` (`deploy/docker/compose.orders.yaml`, profile `orders-live`), like the collector's own project: no
  app deploy, rollback or `--remove-orphans` touches it. It imports only `shared` (session, observability, connect_db) from
  core; nothing in `core/` or `ai/` imports `orders`. No published port; the web app reaches it only through one
  owner-private route listed in `core/web/lib/front-door-routes.json`.
- **Off by default, three locks:** (1) the service is not in any default `up`, in the dev environment or in the dev gate's
  image set; (2) it refuses to start unless `ORDERS_ENABLED=true` (never committed true) AND the live-machine marker file
  matches AND the Kite token file exists (a dev machine has no token, CLAUDE.md "No Kite on the dev machine"); (3) an owner
  "arm for today" record, valid for one IST session date and ended at the session close, is needed before the first send.
- **Token:** the same daily Kite session as today (one session per API key, so no second login). The orders container mounts
  the server's Kite env file read-only, only when enabled on the live machine; the web app and the other services never see
  it. Which of the two registered Kite accounts carries orders is an owner decision (14.7).
- **Modes:** the `Gateway` interface has two implementations. `SimulatedGateway` (SHADOW: the stage-0 fill model, no network)
  and `KiteLiveGateway` (`orders/src/orders/kite_live.py`, the ONLY file that may hold an order call or an HTTP client for
  orders), imported lazily only when mode is LIVE and all three locks pass. SHADOW runs the same intent, risk, state-machine,
  reconciliation and audit code against the dry-run recorder, so the code that sends is the code that was shadowed.

### 14.2 Interface to Kite (Kite Connect v3 docs https://kite.trade/docs/connect/v3/orders/ and /exceptions/, retrieved 19 Nov 2026)
- Calls: place `POST /orders/regular`, modify `PUT /orders/regular/{order_id}`, cancel `DELETE /orders/regular/{order_id}`; read
  order book, trades, positions, margins by GET. Stage 1 uses variety `regular`, products MIS / NRML (CNC later), order types
  LIMIT and SL only (a MARKET or SL-M order needs `market_protection`, a non-zero value or -1: Zerodha's replies on the Kite
  forum, March-April 2026), validity DAY, buy-side options only (defined risk), one lot. `autoslice` false; above the freeze
  quantity the order is refused in stage 1.
- **Algo tag and static IP (primary sources):** SEBI circular 4 Feb 2025 (SEBI/HO/MIRSD/MIRSD-PoD/P/CIR/2025/0000013) paras I(b)
  and II(b): algo orders carry the exchange's unique identifier and the BROKER tags them; para I(c): a self-built algo is registered
  with the exchange only above the specified orders-per-second threshold, which the brokers' standards forum sets (footnote 2);
  para I(d): API access only through a client-specific key and a static IP whitelisted by the broker. Timeline: applicable
  1 Aug 2025, extended to 1 Oct 2025 (29 Jul 2025 circular), glide path and full applicability 1 Apr 2026 (SEBI/HO/MIRSD/MIRSD-PoD/P/CIR/2025/132,
  30 Sep 2025, paras 4 and 8). Zerodha: static IP mandatory for API order placement from 1 Apr 2026, order endpoints only, at
  least one and up to two IPs, one change per calendar week, family sharing only for spouse, dependent children and dependent
  parents (support.zerodha.com static-ip article). The value 10 orders per second per client and "register only above it" are
  from Zerodha's Z-Connect post of 6 May 2025 and its Kite forum replies; the NSE circular NSE/INVG/67858 (5 May 2025) and the
  exchanges' operational modalities of 22 Jul 2025 were NOT opened (UNVERIFIED). Our own ceiling is 1 order a second.
  Our `tag` (alphanumeric, at most 20 characters, Kite docs) identifies the intent; how Zerodha attaches the exchange algo ID
  is UNVERIFIED and is a question for Zerodha support before stage 1.
- **Rate limits (Kite docs, exceptions page):** 10 orders a second, 400 a minute, 5000 a day, 25 modifications per order, 429 when
  over. Ours: token bucket 1 a second, 30 a minute, 100 a day, at most 3 modifications per order (proposal).
- **MIS auto square-off (Zerodha support, retrieved 19 Nov 2026):** 15:12 CAS stocks, 15:25 other stocks, 15:26 F&O, plus 50 rupees
  and GST per squared-off order; the risk team may change it. The layer allows no new MIS entry after a configured time before
  that (proposal 15:00, through shared.session) and flattens its own MIS positions earlier (proposal 15:15).

### 14.3 Order lifecycle, idempotency, failure handling
- **Order ids:** Kite has no idempotency key. The layer's ledger holds a UNIQUE `intent_key` (idea, leg, session) written in state
  INTENDED before anything is sent; the Kite `tag` is derived from it (stage 0's `order_tag`); a second intent with the same key
  is refused; the same instrument and side within a short window needs an owner override. Nothing is ever re-sent blind.
- **State machine** (forward-only, a table of allowed transitions, each transition one audit row): INTENDED, APPROVED (stage 1: the
  owner's single-use approval bound to the hash of the exact request; it expires after a proposed 120 s or when the price moves
  past a band), RISK_PASSED, SENDING, ACCEPTED (Kite order id; OPEN or TRIGGER PENDING), PARTIAL, FILLED, CANCELLED, REJECTED,
  EXPIRED; and SEND_UNKNOWN, RECONCILING, HALTED.
- **Failures:** reject (record the reason, count it, no automatic retry; three rejects in ten minutes halt the layer); partial fill
  (track the remainder; stage 1 cancels it after a configured time); timeout, 5xx or network loss on a send is SEND_UNKNOWN: the
  order book is searched by tag first, and only a confirmed absence after a grace period marks it NOT_SENT; 429 is a back-off, not
  a reject; an expired token (Kite expires it daily, sometimes early), a static-IP rejection, market-closed errors and an
  unreadable broker state HALT new orders and alert the owner.

### 14.4 Pre-trade checks (all in code, all fail CLOSED, in this order, each result stored with the order)
Kill switch off; armed for today; session open and a trading day through core/shared/session.py (an unverified day is refused;
no entry in the pre-open or the closing auction; special sessions and holidays from that one owner); quote fresh (proposal 5 s)
and feed healthy; price band (limit within a proposed 1 % of the last price, inside the day range and the instrument's circuit
or LPP limits, on the tick); quantity a multiple of the lot size of that date and at most the freeze quantity; per-order value
and lots; per-day order count, entry value and loss; per-underlying and total exposure and premium at risk; open-position count;
margin: Kite's basket margin calculation (the read-only calculation already allowed) fits available margin with a buffer;
duplicate guard; expiry-day rule (no new entry in the expiring contract after a proposed time; no short options in stages 1 and
2a; the SEBI expiry-day circular kept in docs/rules-sources/sebi-cir-2025-76-expiry-day.pdf was not re-read, UNVERIFIED);
daily-loss, drawdown, reject-streak and reconciliation-mismatch halts. These limits BLOCK orders; D-006 and D-013 stay as they
are for alerts and cards.

### 14.5 Kill switch, reconciliation, audit
- **Kill switch:** one flag, read before every call and enforced again inside the gateway. Set by the owner (web button, CLI
  `mm orders kill`) or automatically (daily loss, drawdown, mismatch, stale feed, lost heartbeat, reject streak). Effect: no new
  place or modify; every working non-terminal order is cancelled; positions are not closed unless the owner chose flatten (a
  closing order skips entry checks but not rate limit, session or audit). Reset only by the owner, with a reason.
- **Reconciliation:** at start before the layer accepts any intent (restart recovery is the same path: replay the ledger, then
  compare), then every 30 s in session (5 s after a send until the order is terminal; proposals): order book, trades, positions and
  margins against the ledger. Mismatch classes: a broker order with our tag and no ledger row (orphan), ledger SENT and no broker
  order, status, quantity or price difference, net-position difference, fill difference. Any unresolved mismatch HALTS new orders.
- **Audit log:** append-only (UPDATE and DELETE refused by triggers, a hash chain over the rows), the exact request as sent (no token
  or header secrets), the exact raw response, approver, check results, code version, IST and UTC times; copied daily to E:.
  SQLite through `connect_db()`, logging through `shared.observability`.

### 14.6 Tests that must exist, and the new guard set
Tests before the stage they belong to is switched on: state-machine transition table (every illegal move refused); idempotency
(the same intent twice sends once; a crash between INTENDED and SENDING, and between SENDING and ACCEPTED, recovers without a
duplicate); SEND_UNKNOWN resolves by tag; the kill switch blocks every gateway call and cancels working orders; every pre-trade
check fails closed on missing input and on an unverified clock (fixed clock, MM_NOW only under tests); price band, tick, lot,
freeze, margin and expiry-day cases; the rate limiter against Kite's published numbers; each reconciliation mismatch class halts;
restart recovery drill; the audit log refuses update and delete and detects a broken chain; SHADOW never imports `kite_live`;
the request is exactly the Kite field list; an approval is single-use, expires and is bound to the request hash; a dev machine
refuses to start; 429, token expiry and IP-rejection handling.
New guards (written now; the existing guards are NOT weakened): (a) tests/ops/test_t2498_no_order_path.py gains one allowance:
order names and Kite order writes are permitted only in `orders/src/orders/kite_live.py`; the scan also walks `orders/` and still
fails for every other file including the rest of `orders/`; a canary test proves a planted `place_order` in core/ or ai/ fails;
(b) tests/ops/test_orders_isolation.py: nothing in core/ or ai/ imports `orders`, `orders` imports only `shared` from core,
`kite_live` is imported only by the gateway factory and only lazily, the `orders` service is absent from every default compose
file, the dev environment and the dev gate, has no published port and `restart: "no"`, and no committed file sets `ORDERS_ENABLED`
true; (c) test_t490_kite_live_machine_only extended: the orders token path is unreadable off the live machine and the service
refuses to start; (d) the Kite MCP allow-list test is unchanged (orders never go through MCP); (e) web guards: no web file names an
order call, and the only order-related web write is the owner-private approval route in the front-door table; (f)
tests/impact-always.txt keeps every current `safety` line and adds `safety` lines for (a), (b), (c) and the package's own
kill-switch, idempotency and risk tests, and any change under `orders/` selects all of them (a rule in scripts/hotfix_plan.py); the
dev gate and the release gate learn the new top-level folder; `docs/architecture/owners.yaml` gets an `orders` domain (the lead's file).

### 14.7 Gate criteria (UNCALIBRATED proposals unless CITED; live values: `python scripts/algo_readiness.py`)
- **Before development of stage 1 starts:** owner decisions recorded (account, capital, max daily loss, per-trade risk, drawdown stop,
  families, static IP host, the D-006 / D-013 carve-out for the order path, CLAUDE.md wording); Zerodha support's answers on the algo
  ID and registration; the NSE circular text read; the Kite static IP registered (owner, pending).
- **Edge (CITED core/config/validation.yaml):** deflated Sharpe >= 0.95; labelled trades >= 200 in development and in the untouched
  holdout, >= 40 sessions, session-clustered t >= 3 in both; PROVEN also needs a forward record of 12+ months at t >= 2 (research
  library tiers). Proposals: forward paper >= 60 sessions and >= 100 closed trades per family, net R per trade after all costs with
  a lower 95 % bound > 0, live-versus-replay drift not flagged.
- **Shadow (SHADOW through the order-layer code):** >= 20 consecutive sessions, 0 duplicate intents, 0 unexplained refusals, 0 crashes,
  restart drill passed 5 times with 0 duplicates; fill-model error on >= 30 of the owner's own real fills: mean real slippage
  <= 1.5 x modelled; capital >= worst one-lot loss / per-trade risk fraction.
- **Stage 1 to stage 2 (tiny live, one lot, the owner approves each order):** >= 40 sessions and >= 100 fills; broker-side rejected-order
  rate <= 2 % and 0 rejects caused by our own rules (band, lot, margin); unresolved reconciliation mismatches = 0 over 20 consecutive
  sessions and each transient one resolved within 60 s; real-fill net R per trade with a lower 95 % bound > 0; max daily loss (owner
  decides, proposal 2 % of capital) never breached; per-trade risk (proposal 1 % of capital; if one lot exceeds it the capital is
  too small, the rule stays); drawdown stop (proposal 10 % peak to trough) halts until the owner re-arms; kill-switch and
  token-expiry drills passed.
- **Capital (owner, 19 Nov 2026 21:00: the first automated capital is 1 lakh):** the paper-capital replay
  (`GET /api/ideas/paper-capital`, core/config/paper_capital.yaml) shows that at 1 lakh and 0.5 % risk (500 rupees) one lot's stop
  risk (median about 3,262 rupees, as reported by the replay on 19 Nov; the route is not on the live build yet) exceeds the risk
  budget, the heat cap and the 2 % daily loss limit (both UNCALIBRATED), so almost nothing is tradable by rule. Before stage 1
  the owner decides: a larger capital (about 650,000 rupees for the median lot at 0.5 %), a larger per-trade risk, or a narrower
  set of cheaper contracts; the order layer's daily entry-value cap must be at most the capital (the stage-0 cap of 500,000 rupees
  exceeds 1 lakh).
- **Orders per second:** our ceiling 1 a second; the threshold above which exchange registration applies is 10 a second per client
  (Zerodha, UNVERIFIED against the NSE text).
- **Owner decisions:** account, capital, max daily loss, per-trade risk, drawdown stop, which families, long options only or also
  short, MIS or NRML, static IP host (home fixed address or a hosted egress; cloud is on hold), the D-006 / D-013 carve-out, who may
  approve (this PC only or the phone).
