# MAP-architecture: actual service / module map (Agent L, 6 Oct 2026)

Basis: COMMITTED code at c2a4309 (`git archive`), read by Agent L. Everything below is reconstructed from code, unit files and install scripts, not from docs. Items marked UNVERIFIED-LIVE could not be checked because the live 5070 Ti machine is unreachable (and env files are off limits). Companion maps: MAP-decision-lineage.md, MAP-llm-touchpoints.md. Report: W1-L-architecture.md.

## 1. Processes, ports, systemd units (what the install scripts actually enable)

Install path: `mia/scripts/bootstrap-wsl.sh` (MIA) + `scripts/install-suite.sh` (AIAD + suite). Layout: `/opt/marketmind` (monorepo clone) with `/opt/mia -> /opt/marketmind/mia`, `/opt/aiad`, venv `/opt/mia/.venv`, state `/var/lib/mia`, env `/etc/mia/*.env`, AIAD state `/var/lib/aiad`, env `/etc/aiad/aiad.env`. All servers bind 127.0.0.1.

| Service | Port | Unit (repo file) | Entry | Enabled by | Notes |
|---|---|---|---|---|---|
| Athena API (FastAPI) | 8000 | mia-athena.service.in | `uvicorn src.app_factory:create_app` (mia/athena/app/ai) | bootstrap UNITS[] + mia.target Wants | Kite login owner (writes `athena/app/ai/.env.local`), portfolio, news, holdings, ticker intelligence, own recommendations, wealth DB |
| Orchestrator (FastAPI + static dashboard) | 8001 | mia-orchestrator.service.in | `uvicorn orchestrator.main:app` | UNITS[] + target | Hosts: NIFTY decision pipeline, ideas engine, picks, approval inbox, observed signals, premarket plan, option guide, risk budget, ops collector, batch health, dashboard JS |
| Trade Tracker | 8002 | mia-tracker.service.in | `uvicorn trade_tracker.api:create_app` | UNITS[] + target | Personal trades from Kite fills (via Athena :8000), equity idea handoffs, risk-day state |
| Notifier / Telegram bot | 8003 | NONE (no unit in mia/deploy/systemd, not in UNITS[]) | `telegram_bot.api:create_app` | never installed | Code exists; Orchestrator marks it `deferred` in Operations when forwarding switch is off; `NOTIFICATION_FORWARDING_ENABLED=false` in env example |
| Athena client (Next.js prod) | 3000 | mia-client.service.in | `next start -p 3000` | UNITS[] + target | Same-origin proxy: `/mia-backend/{athena,orchestrator,tracker}` and `/orchestrator-ui` rewrites; `/api/data-sources` relays to :8004 |
| LAN gateway | 3001 | mia-lan-gateway.service.in | `scripts/lan-gateway.mjs` | phone-access script (UNVERIFIED which) | Home Wi-Fi access to the client |
| Insight data (Kite-built Insight API) | 8004 | mia-insight-data.service.in | `uvicorn insight_data.api:create_app` | UNITS[] | Option chain, indices, OI analytics, **computed confluence/decision/ATM signals/smart money**, 1-minute chain snapshot recorder -> `snapshots.db`; source selector (Kite vs remote Insight) |
| Project Insight UI (Node, read-only product) | 4173 | mia-insight.service.in | `node server.cjs` in `mia/Project insight` | bootstrap conditional (line ~268) | `INSIGHT_DATA_URL=http://127.0.0.1:8004` |
| Insight REFERENCE (original, remote-backed) | 4174 | mia-insight-reference.service.in | `node server.cjs` in `mia/insight-reference` | conditional | Comparison only (T-143) |
| Signal engine collector | 8005 | mia-collector.service.in | `python -m signal_engine` | enabled OUTSIDE UNITS[] (bootstrap ~336), so it never gates the health wait; NOT in mia.target Wants | KiteTicker WebSocket, 1m/5m bars, EMA44/200 pullback rules, `/health /state /signals /scanner /indicators/{symbol}`; CPU-only guard; MemoryMax 900M |
| AIAD API | 8766 | aiad-api.service.in | `ai-router serve --port 8766` | install-suite.sh | Capability API; `AIAD_MIA_URL=http://127.0.0.1:8001` |
| AIAD web | 3100 | aiad-web.service.in | Next.js | install-suite.sh | UI for AI/data views |
| Ollama | 11434 | (external, installed by bootstrap) | | | Local models (qwen3:14b / 8b by VRAM) |
| Remote Insight (Fyers-backed) | 137.23.42.11:8000 plain HTTP | (external) | | `INSIGHT_API_BASE_URL` in orchestrator.env.example | The only "independent" index-price cross-check for the NIFTY decision pipeline; non-loopback, unencrypted. UNVERIFIED-LIVE whether set/reachable |

Timers / oneshots (all `Asia/Kolkata`):

| Timer | When | Runs | Notes |
|---|---|---|---|
| mia-batches.timer | Mon-Fri 16:00, 16:20, 17:05, 20:00; OnBoot +5m; Persistent | `python -m batch_scheduler.cli run` (due + missed jobs, config `batches.yaml`) | Orchestrates 11+ nightly jobs: replay_catalogue, market_events, minute_history (Kite heavy), vix_history, session_options, replay_universe, insight_archive, scoreboard, backtest_fetch (75 min budget), backtest_run --gate, backtest_certify |
| mia-ban-list.timer | Mon-Fri 08:05, 08:40, 17:30 | `market_events.cli download --source nse_fo_ban --scheduled-retry` | Duplicates the batch job `market_events` (16:00) for the same downloader |
| mia-recorder.timer/.service | Mon-Fri 08:50, runs until 15:35 | `replay_lab.tools.live_session_recorder` | Polls Orchestrator :8001, writes `replay_lab/data/live_sessions/<date>/session_log.jsonl` into the code tree |
| mia-insight-compare.timer | hourly during market | `insight_data.compare` | Remote Insight vs Kite-built; writes `evidence/insight-reference` |
| mia-insight-archive.timer | inline in bootstrap (not a repo file) | `insight_data.archive` | Parallel to batch job `insight_archive` |
| aiad-warm / aiad-cool timers | 08:55 load model, 16:00 unload | `ai-router warm [--unload]` | Keeps a ~10 GB model resident in VRAM during session |
| aiad-knowledge-intake.timer | every 2 min | `ai-router knowledge intake` | AIAD pulls Orchestrator evidence over HTTP |
| aiad-reference-daily.timer | Mon-Fri 16:30 | `ai-router reference daily` | Liquide-vs-MIA comparison |
| marketmind-watchdog.timer | every minute | `scripts/watchdog.sh` | Readiness probes + restart budget (3/h, backoff 0/120/600 s) per `deploy/ops.conf` |
| marketmind-preopen-check | Mon-Fri 08:35 | `scripts/launch_tasks.py preopen` | go/no-go |
| marketmind-session-bundle | Mon-Fri 19:20, Tue-Sat 08:00 | `scripts/session_bundle.py run` | journald + Operations + scoreboard + export |
| marketmind-disk-guard | daily 19:30 | `scripts/disk_guard.py record` | |

Windows side: `Launch-MarketMind.cmd`, `scripts/Start-MarketMind.ps1` (WSL start + port checks incl. 8003), `Watch-MarketMindWsl.ps1` scheduled task every 2 min (live machines only, `deploy/live-machines.txt` = one machine), `Install-StudySchedule.ps1` (evening study task), launchers for phone/remote access. Rule (AGENTS.md): no Windows listener on service ports.

Orchestration layers (there are five, none aware of the others):
1. systemd (restart policy per unit, `StartLimitBurst`), 2. in-process `Supervisor` (orchestrator/supervisor.py: restart with backoff, heartbeats) used ONLY inside the Orchestrator (signal_engine has its own supervise loop in collector.py), 3. `batch_scheduler` (after-close jobs with catch-up), 4. systemd timers for ban list / recorder / compare / archive, 5. `marketmind-watchdog` (minute loop with restart budget) + Windows watchdog.

## 2. Orchestrator internal workers (supervisor-spawned, orchestrator/api.py lifespan)

`deliver_outbox`, `deliver_handoffs`, `deliver_equity_handoffs`, `operations_probe`(optional), `forward_approved`, `lapse_sweeper`, `decision_scheduler` (NIFTY cycle every 30 s in session, 60 s pre-open), `ideas_worker` (IDEAS_WORKER_ENABLED), `picks_board` (optional), `contract_facts` (optional). Also an AIAD validation daemon thread (`aiad_validation._DaemonWorker`) and a `ConfigSnapshot` check inside each decision cycle.

## 3. State / data ownership

| Store | Path (default / deployed) | Writers | Readers (cross-service?) |
|---|---|---|---|
| Orchestrator SQLite `orchestrator.sqlite3` (`ORCHESTRATOR_DB_PATH`) | orchestrator/data | `Repository` (decisions, evidence, regime/forecast/tech/breadth snapshots, delivery_outbox, tracker_handoffs, config_snapshots, ai_validations, operations events, alert acks), `IdeaStore` (ideas, idea_events, inbox, daily bars, outcomes, links, picks, engine_signals via signal_router, early-exit rows), `BanListStore` | Dashboard via API; `replay_lab/tools/session_review.py`, `scoreboard.py`, `session_report.py`, `session_bundle.py` open it DIRECTLY (file coupling). ONE database file shared by ~8 store classes with independent schema creators |
| Replay DB `replay.sqlite3` (IdeaStore mode REPLAY) | replay_lab/data | replay ideas | scoreboard / session_review |
| Tracker DB (`TRACKER_DB_PATH`) | trade_tracker/data | Tracker | Orchestrator reads only over HTTP (`/api/tracker/risk-day`, quotes); session export script reads file |
| Notifications DB (`NOTIFICATION_DB_PATH`) | telegram_bot/data | Notifier (not running) | none |
| Athena DB(s) (`wealth_db`, ticker DB, news, knowledge bridge) | `ATHENA_DATA_DIR`, athena/app/ai/data | Athena | Athena only |
| Kite session file `athena/app/ai/.env.local` | Athena writes (atomic replace) | Athena | **Read directly by Orchestrator (`config.current_kite_credentials`), Insight data (`insight_data/kite.py`), signal engine (`collector.read_credentials`, its own `_kite_env_file`), replay_lab (`kite_session.py`)**. One credential file, four independent parsers, five Kite clients (see section 5) |
| Insight data cache `/var/lib/mia/insight-data` (`INSIGHT_DATA_CACHE`) | | `snapshots.db` by Insight data Recorder (1/min); `sources.json` selector; archive/ | **`orchestrator/option_guide.py:stored_atm_iv` opens `snapshots.db` read-only directly** (not over :8004); signal-engine unit also sets the variable |
| Replay data root `mia/replay_lab/data` (inside the code tree: `/opt/marketmind/mia/replay_lab/data`) | | batch jobs (`fetch_minute_history`, `fetch_universe`, `fetch_session_options`, `vix_history`, `backtest fetch`), live recorder | **Signal engine warmup/backfill read `minute_history/minute/<SYMBOL>.json`**; Orchestrator `ideas/stock_profile.py` and `backtest_gate` read backtest cache; `insight_data/archive.py` reads minute history. Mutable market data lives under the git checkout |
| Backtest gate cache | replay_lab/backtest `gate_store` (file + SQLite) | nightly `backtest_run --gate` | Orchestrator `ideas/backtest_gate.py` (every idea event) |
| Signal engine data root | parquet `bars_1m`, `ticks`, tick spool, `engine.sqlite3` (signals, transitions, signal_outcomes) | collector process | Orchestrator gets signals over HTTP and ALSO stores its own copy in `engine_signals`; replay_report/validation read parquet |
| Market events store (`MARKET_EVENTS_DIR`) | | `market_events.cli` | Orchestrator `ban_list.py`/`batch_health`, option_guide, premarket plan |
| Batch state `orchestrator/data/batch_scheduler/state.json` | | batch_scheduler | batch_health (Orchestrator) |
| AIAD DB, knowledge store, request log | `/var/lib/aiad` | AIAD | AIAD web; MIA via HTTP |
| Operational logs | journald; `market_observability` client posts events to Orchestrator `/api/operations` (hard-coded 127.0.0.1:8001 default) | all services | Operations collector |
| Spool/evidence | `evidence/` | scripts | humans |

## 4. Who calls whom (HTTP, observed in code)

```
Browser -> :3000 client -> rewrites -> :8000 Athena | :8001 Orchestrator | :8002 Tracker ; /api/data-sources -> :8004
Browser -> :8001 dashboard directly (Orchestrator serves its own HTML/JS; also at :3000/orchestrator-ui)
Browser -> :4173 Insight UI -> :8004
Orchestrator -> Kite REST (direct: NIFTY 5m/15m candles, NIFTY-50 batch quotes, ideas 15m/5m/1m history, option bars, quotes)
Orchestrator -> :8004 Insight data (option chain/quotes/liquidity/IV/market context; /api/runtime)
Orchestrator -> 137.23.42.11:8000 remote Insight (index prices, Fyers status)  [external HTTP]
Orchestrator -> :8002 Tracker (risk-day state, ALERT handoff, equity ideas handoff, quotes)  ; Tracker -> :8001 (quotes, outbox events -> inbox)
Orchestrator -> :8003 Notifier  (only if NOTIFICATION_FORWARDING_ENABLED; unit not installed)
Orchestrator -> :8005 Signal engine (scanner, indicators, health; picks + observed board + premarket plan)
Signal engine :8005 -> :8001 POST /api/orchestrator/signals (gateway)  [engine -> orchestrator; orchestrator -> engine for reads]
Orchestrator -> :8766 AIAD (validation of decisions/ideas, explain, answer_question)
Athena :8000 -> :8001 Orchestrator (live prices fallback, session status, grounded research history, inbox) ; reverse of documented topology
Athena -> :8766 AIAD (text/generate, knowledge/*) ; Athena -> :8004 (fno analytics) 
Tracker -> :8000 Athena (/broker/kite/positions, /broker/kite/trade-journal)
Insight data :8004 -> Kite REST (quote, instruments, historical) ; reads Athena session file
AIAD :8766 -> :8001 Orchestrator (connector GET allowlist; knowledge intake every 2 min)
AIAD -> Ollama :11434 ; AIAD -> claude/codex CLIs (cloud) when AIAD_ANALYSIS_PROVIDERS says so
Recorder -> :8001 ; Batch jobs -> Kite REST (heavy) and NSE sites ; watchdog -> readiness endpoints
```

Mismatch with SERVICE_RESPONSIBILITIES.md v1.0 (2 Oct): it says the Orchestrator reads Kite state "via Athena HTTP adapter" (actually: reads Athena's credential FILE and calls Kite directly), breadth "stubbed NEUTRAL" (actually wired to NIFTY-50 batch quotes, pipeline.py:150), "paper trade log not built / alert delivery deferred" (Tracker is built; notifier is code-only), Orchestrator "must not call Athena DB" (it does not, but it opens Insight data's SQLite). It lists neither the signal engine, picks, premarket plan, observed-signals board, AIAD, nor the Insight-data analytics as responsibilities.

## 5. Kite access (hidden coupling worth its own row)

One API key and one access token (Athena's session file) are used concurrently by: Orchestrator NIFTY pipeline (2 history calls + 1 batch quote per 30 s), IdeasService (own `RateLimiter` 2/s, fast/slow passes), Insight data (quote + chain every minute), signal engine (KiteTicker WebSocket + REST backfill), Athena (own market feed), and after-close batch jobs. There is no cross-process rate limiter or request budget; each process enforces only its own. Kite's published limits are per API key (historical ~3 req/s, quote ~1 req/s, orders 10/s; UNVERIFIED against current docs: Agent E/D own that check).

## 6. Config files under mia/config and who reads them

Method: grep for each filename in non-test code (`*.py,*.sh,*.ps1,*.js,*.ts`), then confirmed key readers by reading. "(hash only)" means read only to compute a version hash.

| File | Readers (production code) | Notes |
|---|---|---|
| alerts.yaml | orchestrator/alert_budget.py, ideas/early_exit.py, ideas/monitor.py, dashboard alerts-fx.js, ideas-view.js, scripts/session_report.py | presentation/load control |
| backtest.yaml | ideas/backtest_gate.py, replay_lab/backtest/{certify,cli,data,gate_store,__init__}.py, signal_engine/validation.py, variants.py | |
| batches.yaml | batch_scheduler/{jobs,__init__}.py, orchestrator/batch_health.py, athena client lib/batch-health.js, scripts | |
| costs.yaml | option_guide.py, risk_budget.py, session_outcomes.py, replay_lab/{baseline,outcomes}.py, backtest/{engine,gate_store}.py, tools/{promote,scoreboard}.py, signal_engine/validation.py, trade_tracker/personal_trades.py, dashboard ideas-view.js | Three cost implementations read it (replay_lab.outcomes.costs_for, baseline.cost_rupees_from_model, signal_engine.validation.option_costs) |
| early_exit.yaml | ideas/early_exit.py, replay_lab/tools/early_exit_study.py, ideas-view.js | |
| event_calendar.yaml | option_guide.py, premarket_plan.py | |
| ideas.yaml | ideas/{params,levels,lifecycle,staged,monitor,picks}.py, settings_overview.py, replay_lab/backtest/gate_store.py, tools/{promote,scoreboard}.py, ideas-view.js | |
| indicators.yaml | orchestrator/release.py ONLY (**hash only**) | Documentation file. EMA/ATR/Supertrend/RSI/VWAP/Bollinger parameters are hard-coded in orchestrator/indicators.py + pipeline.py; editing this file changes `configuration_version` but changes no computation (finding L-006) |
| insight_signals.yaml | insight_data/signals.py | Weights for Insight "decision"/ATM signals |
| instruments.yaml | orchestrator/instruments.py, risk.py, api.py, release.py(hash), insight_data/{chain,providers,signals_api}.py | `providers._config_lot_sizes` reads lot sizes from here (config) while orchestrator uses Kite contract facts: two lot-size sources |
| logging.yaml | market_observability/{settings,archive}.py, orchestrator/operations.py, scripts | |
| market_calendar.json | orchestrator/session.py, release.py(hash), settings_overview.py, option_guide.py, premarket plan (via option_guide), ideas/monitor.py, signal_engine/service.py, insight_data/chain.py, trade_tracker/personal_trades.py, batch_scheduler/jobs.py, replay_lab/tools/vix_history.py, athena market_state_service.py, scripts (mm_policy.py, MarketMind-Policy.ps1, watchdog-lib.sh) | **11 independent parsers, 4 different rule sets** (finding L-003) |
| market_context.yaml | orchestrator/market_context.py, dashboard context-panel.js | |
| market_events.yaml | market_events/store.py, orchestrator/batch_health.py | |
| option_guide.yaml | orchestrator/option_guide.py | |
| picks.yaml | orchestrator/ideas/picks.py | |
| release_approval.json.example | (example only; real `release_approval.json` absent from repo) | `release.strategy_validation` needs it; ALERT mode unreachable without it |
| risk.yaml | risk.py, engine.py (mode mismatch check), ideas/{risk_gate,backtest_gate,levels,liquidity,picks,router}.py, alert_budget.py, option_guide.py, premarket_plan.py, release.py(hash), risk_budget.py, settings_overview.py, backtest/gate_store.py, scripts/session_report.py | `mode:` key read ONLY to report mismatch; ignored for behaviour (engine.py:15-47) |
| risk_budget.yaml | risk_budget.py | display only |
| selection.yaml | replay_lab/selection/{cli,__init__}.py, scripts/session_report.py | Offline selection model; not consulted by live ranking (see lineage) |
| settings_registry.yaml (4,690 lines) | orchestrator/settings_overview.py, ideas/early_exit.py, scripts/settings_overview.py | Catalogue of settings for a read-only UI; drift risk vs the real files |
| signal_engine.yaml | signal_engine/{config,scanner,service,validation,replay_report,reconcile_sample,universe_rank}.py, **orchestrator/signal_router.py (gateway.mode)**, signal_mode.py, scripts/engine_mode.py | Shared by two services: both must agree on `gateway.mode` |
| signal_variants.yaml | signal_engine/variants.py | offline study |
| strategies.yaml | ideas/backtest_gate.py, replay_lab/backtest/{cli,gate_store}.py, orchestrator/regime_vocab.py (doc) | |
| validation.yaml | replay_lab/{splits}, backtest/{gate_store,stats}, selection/{cli,dataset,walkforward}, tools/{promote,scoreboard}, signal_engine/validation.py | |
| `ConfigSnapshot` (T-289) | hashes `mia/config/*.yaml` only (glob `*.yaml`) | `market_calendar.json` and `release_approval.json` are NOT in the mid-session change detector; `configuration_version()` hashes only 4 files (instruments, indicators, risk, calendar) so a change to ideas/strategies/picks/signal_engine yaml does not alter the decision's `configuration_version` |

Environment-variable configuration (not in YAML) that changes trading behaviour: `ORCHESTRATOR_TRADING_MODE`, `NOTIFICATION_FORWARDING_ENABLED`, `IDEAS_WORKER_ENABLED`, `IDEAS_*` pass tuning, `DECISION_SCHEDULER_*`, `AIAD_*`, `INSIGHT_*`, `MARKETMIND_COLLECTOR_*`, `PERSONAL_SESSION_OPEN_IST/CLOSE_IST` (Tracker has its own session-hours env defaults 09:15/15:30). None of these are in `configuration_version` or the config snapshot.

## 7. Module inventory by service (size = Python lines, non-test)

- orchestrator ~14 k py + 20 dashboard files (~11 k JS/CSS/HTML): api.py 1,461; ideas/ (picks 926, backtest_gate 746, monitor 716, service 767, store 755, router 825, early_exit 568, staged 466, risk_gate 417); pipeline 448; engine 393; risk 534; providers 745; storage 660; settings_overview 517; option_guide 472; premarket_plan 360.
- signal_engine ~6.5 k (service 945, replay_report 1,128, validation 659, variants 581, collector 562, scanner 507, indicators 465).
- insight_data ~3.1 k (signals 672, archive 496, chain 320, signals_api 378, history_api 307).
- replay_lab ~7 k (backtest/engine 759, data 705, tools/*, selection/*).
- trade_tracker ~2.4 k (personal_trades 947).
- athena/app/ai: 217 py files; `ticker_intelligence_service.py` 3,343 lines; `position_intelligence.py` 1,240 lines.
- aiad/src/aiad ~10.9 k.

END MAP-architecture.
