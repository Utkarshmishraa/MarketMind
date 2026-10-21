# Architecture (updated 21 Oct 2026)

The target is the owner's architecture of 21 Oct (`docs/architecture/target-2026-10/`): every review checks work
against it, and its "Gap audit and plan" lists where the code differs, each with a ticket. This file describes the
code as it runs today. `mia/SERVICE_RESPONSIBILITIES.md` (2 Oct) is superseded by section 2 below.

## 1. Deployment topology (Docker Desktop on the PC, since 16 Oct)
```
Windows 11 (live PC utkarsh-1)
|- Docker Desktop (WSL2 backend), compose project deploy/docker/compose.yaml, data under local-data/docker
|  |- web (the only published port: 127.0.0.1:3300)   |- server   |- decisions   |- trades   |- market-data
|  |- live-signals (the one Kite WebSocket)   |- jobs (batches.yaml schedule: batches, ban list, recorder)
|  `- ai (AIAD backend; per-host ai-mode, T-1258: always on this PC (news writer, internet egress), else on demand, T-1172)
|- Ollama for Windows (:11434, local Qwen; the model unloads itself at the market-window end, T-1169)
|- Scheduled tasks: Docker watchdog (every minute), nightly snapshot, daily cleanup 16:30
`- Tailscale Serve: private HTTPS to the web port (no Funnel, no router forwarding)
```
One name per service (T-1201, owner 21 Oct): the compose service, its image `marketmind/<role>:<tag>`, its container
`marketmind-prod-<role>` and its address inside the stack (`http://decisions:8001`, `http://market-data:8004`, ...) are
the same role name. The WSL/systemd runtime is retired and deleted.
Deploy: `scripts/mm.ps1 deploy <sha>` after the full gate on that commit; it runs a browser smoke and rolls back by
itself. Secrets stay in the machine env files; containers get them by mount, never in images or logs.
One role per component (owner 22 Oct, T-1225): **AIAD is backend only** (models, news ingestion, knowledge/RAG, the AI
JSON APIs) and serves no page; **every screen is in MIA** (`mia/web`, the AI tab at `/ai` and `/ai/news`). The guard in
`tests/ops/architecture` (domain `ui` in `docs/architecture/owners.yaml`) fails on a web app or HTML route under `aiad/`.
Morning check (T-1211): `scripts/go_no_go.py` on Windows, scheduled 08:30 IST on trading days, reads the containers and
the web origin only, and writes GO / NO-GO to `local-data/docker/orchestrator-state/morning-check/`.

## 2. Source of truth: one owner per domain
Each dataset, decision and setting has exactly one owner. Everything else reads it and is non-authoritative.
Rows marked GAP have a second owner today; the ticket removes it.
The table is generated from `docs/architecture/owners.yaml` (the one ownership file, T-1233); the guards in
`tests/ops/architecture` fail when code puts a domain's facts outside its owner or a listed exception.

<!-- owners-table: generated from docs/architecture/owners.yaml by scripts/owners_table.py; do not edit -->
| Domain | Owner (container) | Store | Readers | GAP / ticket |
|---|---|---|---|---|
| Kite session, login, account (holdings, positions, orders, fills) | server | server env + Kite | decisions, trades, web | - |
| Kite live ticks (one WebSocket) | live-signals (`signal_engine/collector.py`) | Parquet bars/ticks, `engine.sqlite3` | server price stream, decisions option quotes | dropped ticks leave no gap: T-1174 |
| Kite market REST (quote, instruments, history) | market-data (`insight_data/kite.py`) via the shared limiter (`mia/kite_limiter.py`) | instrument master, snapshots.db | decisions, server charts, live-signals warm-up, jobs | server probe goes direct (P3); history uncached: T-1173 |
| Candles | target: live-signals bars + one market-data history endpoint | Parquet `bars_1m`, `minute_history` | all | GAP: 4 builders (decisions ideas/pipeline, server chart cache): T-1176 (owner) |
| Indicators | target: one module per language (T-958) | - | all | GAP: about 9 copies incl. the browser: T-958, guard T-1180 |
| Option chain, OI, PCR, walls, max pain | market-data | snapshots.db | decisions, web | per-row freshness: T-1175 |
| Signals | live-signals (observe-only) | `engine.sqlite3` | decisions (copy in `engine_signals`) | GAP: stored twice (T-904) |
| Decisions, ideas, risk and alert gates, approval inbox | decisions (`orchestrator/`) | orchestrator SQLite | web, Desk, trades | GAP: second F&O gate and sizing in server: T-1177 (owner) |
| Alerts, acks, in-app notifications | decisions (T-911 alert service) | orchestrator SQLite | Desk, web | rules copied in 3 browser places: T-1181 |
| Personal trades (actual fills, P&L) | trades (`trade_tracker/fills_basis.py`) | tracker SQLite | Desk (read-only evidence), web | GAP: link stored 3 ways (T-1044); advice stored with facts: T-1185; notes in server `trade_journal.py` |
| Desk-to-trade association | target: trades, INFERRED/CONFIRMED | tracker SQLite | Desk | T-1044 |
| Strategy configs, research, certification | jobs (`replay_lab`, `strategy_lab`) + `mia/config` | trial and certification ledgers | decisions (backtest gate) | no single registry; CERTIFIED cell needs owner approval: T-1152 |
| Settings and risk policy | `mia/config/*.yaml` + `settings_registry.yaml` | git | all | client parses YAML itself (T-1161); code constants outside the registry: T-1192 |
| Market calendar and session schedule | `mia/market_schedule.py` + `config/session_schedule.yaml` | git | all | read in 15+ client files (T-904) |
| Schedules (batch jobs) | jobs (`batches.yaml`, its `loop:` section is the only schedule, T-1162) | - | - | AIAD intake and warm-up under Docker: T-1178 |
| Logs | `market_observability` (one plain-text format) | central collector | System | decision/Desk lines missing: T-1188 |
| News ingestion, dedup and news store (T-1158/T-1159) | ai (AIAD `aiad.news`), the one writer; switch MARKETMIND_NEWS_WRITER (server = rollback) | AIAD `news.sqlite3` (aiad.news.v1, one dedup key) + RAG | server /news read adapter (`news_reader.py`); AIAD off = last stored server headlines, read-only, labelled STALE | deploy egress T-1258; stored-news copy check T-1257; market_events T-1259 |
| AI analysis | ai (AIAD), optional | AIAD stores | server and decisions adapters (degrade when off) | AI-off wording: T-1195 |
| Screens (every page a person opens; owner 22 Oct: one role per component, no page in two places) | web (mia/web) only; AIAD is backend only (models, news ingestion, knowledge/RAG, AI APIs) | - | the owner (browser, phone over Tailscale) | GAP: the Desk page is still served by decisions (mia/orchestrator/dashboard) until its rebuild in mia/web |
| Service token on every write route (decisions, trades, server) | shared (`market_observability/service_token.py`); web server side `lib/server/service-token.server.js` | token file (`MARKETMIND_SERVICE_TOKEN_FILE`, data root `secrets/`) | web, server, decisions, trades, market-data, live-signals, jobs (not ai) | - |
<!-- /owners-table -->

## 3. Data flows
```
Kite WS  -> live-signals (bars, signals) -> decisions (ideas, gates) -> inbox -> Desk / web (poll + SSE)
Kite REST-> market-data (quotes, chain, history; shared limiter) -> decisions, server charts, jobs
Kite acct-> server (session, holdings, fills) -> trades (fills -> personal trades, P&L)
jobs (night window ~01:30-04:30, small jobs 16:30-20:00) -> history, backtests, certification, snapshots
AIAD <- MIA public HTTP API (evidence only, after decisions are final); AIAD never writes trading state
```
- **Decisions and ideas** are stamped with `code_commit` and `config_id` (T-365). Past-dated items found in the
  live store are quarantined as `REPLAYED_INTO_LIVE` and never deleted.
- **Index option expiry** settles at 15:30. The cash-market closing auction for F&O stocks runs 15:15–15:35, and
  derivatives trade to 15:40, from 3 Aug 2026 per NSE CMTR/74466 and FAOP/74467. See
  `docs/designs/T-360-session-schedule.md`.

## 4. AI routing
- **MIA:** no direct LLM calls in Orchestrator decision paths (checked by grep, 7 Oct). The server still holds older
  AI services that are scheduled to move to AIAD (`AI_MIGRATION_PLAN.md`, phases 1–5).
- **AIAD:** local Qwen (`qwen3:8b`, `qwen3:14b`) through Ollama. Cloud CLIs run only where
  `AIAD_ANALYSIS_PROVIDERS` opts in, with evidence only and each answer labelled with its provider.
- **Kite MCP:** the client in Server is limited to a 15-name read-only tool allowlist. Order tools are permanently
  excluded.

## 5. Remote access
Tailscale Serve runs on Windows and forwards private tailnet HTTPS traffic to `http://127.0.0.1:3300`.
The app uses the same owner view over localhost and the private `*.ts.net` name. Same-origin checks remain enabled.
Do not enable Tailscale Funnel or router port forwarding. Setup and checks are in `docs/DOCKER-LOCAL.md`.
Inside the stack, every write route of decisions, trades and server needs the machine's service token (T-1190): the web
server attaches it to proxied browser writes, the services attach it to their own writes, ai (internet access) does not
hold it. Missing token = writes refused. Details: `docs/OPERATIONS.md` (security hardening).

## 6. Release and quality pipeline
`scripts/release-gate.sh <commit>` runs these against a `git archive` of the commit:
- orchestrator, insight_data, other mia packages and server pytest
- AIAD pytest
- client vitest
- node `--test` for the dashboard
- `tests/ops` policy and go/no-go
- watchdog helpers
- a headless browser smoke of the Orchestrator dashboard
- nine panel e2e scripts
- shell tests
- the mutation floor (informational)

The pre-push hook runs the gate for `develop` and `main`. `scripts/mm.ps1 deploy <sha>` deploys with a browser smoke
and automatic rollback.
