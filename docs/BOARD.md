# MarketMind board — the one board for MIA + AIAD

Started 4 Oct 2026 (user: one board, old out-of-scope tickets cleared, work assigned to Claude, Codex and the
user). It replaces `mia/docs/PROJECT_TRACKER.md` and `aiad/docs/INITIAL_BOARD.md`, which stay as read-only
history. MIA's **Development** page reads this file.

**Owners**
- **Claude** — architecture, Orchestrator/risk, cross-service and security work, AIAD platform, migrations, reviews of Codex work.
- **Codex** — runs on its smallest model with tight limits: only small, self-contained tickets (about 1–3 named files,
  exact acceptance and a test command, no cross-service design). Claude reviews every Codex ticket.
- **User** — decisions, daily broker login, manual checks on real screens and machines.

**Statuses**: TODO → IN PROGRESS → IN REVIEW → DONE (or BLOCKED with the reason). Work happens on MarketMind `develop`.

<!-- status:start -->
**Status at a glance** — generated 04 Oct 2026 22:22 IST (after `4b637a4`) by `python scripts/board_summary.py`; do not edit by hand.

| Owner | IN PROGRESS | IN REVIEW | BLOCKED | TODO | BACKLOG | DONE |
|---|---|---|---|---|---|---|
| Claude | 1 | 25 | 2 | 3 | 14 | 7 |
| Codex |  | 3 |  | 1 | 2 | 2 |
| User | 1 |  | 1 | 3 | 2 | 1 |

**In Progress:** T-120 (User), T-020 (Claude)

**In Review:** T-123 (Claude), T-103 (Claude), T-104 (Claude), T-108 (Claude), T-101 (Claude), T-131 (Claude), T-132 (Claude), T-133 (Claude), T-134 (Claude), T-135 (Claude), T-136 (Claude), T-137 (Claude), T-130 (Claude), T-089 (Claude), T-085 (Claude), T-088 (Claude), T-062 (Claude), T-110 (Codex), T-138 (Claude), T-139 (Claude), T-140 (Claude), T-141 (Claude), T-142 (Claude), T-144 (Claude), T-114 (Claude), T-125 (Codex), T-102 (Claude), T-071 (Codex)

**Blocked:** T-113 (User), T-097 (Claude), T-016 (Claude)
<!-- status:end -->

## P0 — Monday 5 Oct live session (SHADOW observation)

| ID | Task | Owner | Reviewer | Status | Scope / acceptance |
|---|---|---|---|---|---|
| T-105 | Pre-open: log in to Zerodha (MIA → Settings) before 09:15; `wsl -- marketmind health` all PASS; Orchestrator shows SHADOW and forwarding OFF; recorder timer started at 08:50 (`wsl -- systemctl status mia-recorder-20261005`) | User | Claude | TODO | Checklist `docs/MONDAY_RUNBOOK.md` §1–12 done before 09:15 |
| T-106 | During the session: note anything odd (wrong price, stale pill, missing/duplicate alert, AI status ERROR) with time; screenshots of Liquide alerts as they arrive (with receive time) | User | Claude | TODO | Notes + screenshots in `evidence/daily_trades/2026-10-05/` |
| T-107 | After the close: archive 1-minute bars with the fixed merging `fetch_minute_history` (after deploy; never the old deployed copy), export the day's decisions + `ai_validations`, replay Monday against live events, AIAD validation summary (status counts, latency, failures) | Claude | User | TODO (tool ready: `python -m replay_lab.tools.session_review --date 2026-10-05 --out evidence/testing/2026-10-05`) | `evidence/testing/2026-10-05/SESSION_REVIEW.md` with counts and findings |
| T-123 | Session control page in MIA (`/session`): each user action (Zerodha login, health, SHADOW/forwarding, recorder, notes, Liquide screenshots) with a button and a warning tooltip | Claude | Codex | IN REVIEW | Built and tested on `develop`; first real use Tuesday after deploy |

## P1 — This week (stabilise and finish the MIA/AIAD split)

| ID | Task | Owner | Reviewer | Status | Scope / acceptance |
| T-143 | **NEXT for Claude (priority, parked 4 Oct by user).** Option data source toggle: build the option evidence Orchestrator needs (ATM±N strikes: last price, bid/ask depth, OI, volume, change in OI, expiry, lot size, timestamp) directly from Kite (`/instruments/NFO` + `/quote`, already used by Orchestrator) and let the dashboard choose Kite or Insight per data type, with source shown on every value. Insight-only fields (IV, PCR, max pain, buildup) computed from Kite data or kept from Insight. Then review which Insight data is missing and enhance Insight where needed (R-065) | Claude | Codex | TODO | Design note first; toggle is a control with a warning tooltip; same freshness and no-guess rules as `insight_options.option_metrics`; SHADOW evidence records the source |
|---|---|---|---|---|---|
| T-103 | Single repository: MIA + AIAD as folders of MarketMind; installers clone `/opt/marketmind`; `scripts/migrate-to-monorepo.sh` | Claude | User | IN REVIEW | Code on `develop`. Run the migration on this machine Tuesday (needs T-112) |
| T-104 | AI out of MIA into AIAD — done on `develop`: AIAD gateway (`text/generate`), knowledge store + API + Knowledge tab, Orchestrator explanations via AIAD, MIA Ollama/GPU/runtime/RAG/chat removed, evidence intake moved to AIAD (`aiad-knowledge-intake` timer, 2 min), daily reference comparison scheduled in WSL (`aiad-reference-daily`, weekdays 16:30 IST), AIAD jobs on MIA's Batch page, Ollama installed by the suite installer | Claude | Codex (T-115) | IN REVIEW | Deploys with T-108. MIA keeps working with AIAD stopped (tests with fake AIAD). Client part reviewed by Codex (T-115): no findings; backend review: User on the RTX |
| T-108 | Deploy `develop` to this machine after the monorepo migration; import MIA's existing knowledge into AIAD (`ai-router knowledge import-sqlite`); `marketmind health` all PASS | Claude | User | IN REVIEW (4 Oct 22:06 IST: all services on `a618d4c`, health 7/7, News 200 on Windows localhost) | Knowledge now in AIAD via T-142 merge. MIA's old `rag_*` tables stay in news.db as a frozen archive (no MIA code reads or writes them) |
| T-101 | Post-market review tool `replay_lab/tools/session_review.py` (read-only): decisions by type, top NO_TRADE reasons, AIAD validation statuses/errors/latency, ideas with lifecycle outcome, result % (stock price vs option premium, separately), underlying move at +5/10/15/30/60 min and MFE/MAE 60 min (direction-adjusted), operator notes/screenshots/confirmations; Markdown + JSON | Claude | User | IN REVIEW (4 Oct, develop) | Ran on real 1 Oct replay (424 ideas); test added; Orchestrator 228 pass |
| T-131 | Live-session recorder installed as a permanent weekday timer (`mia-recorder.timer`, 08:50→15:35 IST) instead of a one-off timer on one machine | Claude | User | IN REVIEW (4 Oct, develop) | Fresh installs (RTX 5070 Ti) record from Monday |
| T-132 | RTX feedback batch 1: Insight option-chain path in the env template was a dead route (404) — now `/api/market/option-chain/{symbol}` (this machine's live env fixed 4 Oct 21:18 with user approval; backup kept; Orchestrator restarted, health 7/7); Orchestrator provider badges say NO DATA YET (not PENDING) with an explanation, fall back to provider health; SHADOW is labelled a status (tooltip, not clickable); live chart widens its window over weekends/holidays; AIAD finds nvidia-smi under WSL (/usr/lib/wsl/lib); two undefined names in the ticker scanner fixed; AIAD lint fixes | Claude | Codex | IN REVIEW (4 Oct, develop) | AIAD 619, Orchestrator 231 pass; news fetch verified with new code (541 items) |
| T-133 | AIAD Repository tab: `marketmind attach [path]` attaches MarketMind (default) read-only; indexer honours `.gitignore` (git ls-files) and skips node_modules/venvs/images/databases — MarketMind now indexes (806 files) instead of failing INDEX_BYTE_LIMIT; tab instructions updated; 3.8 MB stray `athena_staged_backup.patch` removed | Claude | User | IN REVIEW (4 Oct, develop) | AIAD 619 pass |
| T-134 | AIAD Requests tab: every service-client request logged (30 days) with capability, priority, status, provider/model and location (local/cloud), seconds, attempts, and on Details the exact evidence sent and the full answer; deep links `/?tab=<any tab>` | Claude | Codex | IN REVIEW (4 Oct, develop) | AIAD 620 pass; tsc clean |
| T-135 | System links: MIA `/system` page (sidebar "System links") lists every part of MarketMind — MIA pages, Orchestrator, Insight, Athena/Orchestrator/Tracker API docs, every AIAD tab, AIAD API, Ollama — with a live UP/DEGRADED/DOWN check from the server and an Open link; AIAD header links to MIA and to All systems | Claude | Codex | IN REVIEW (4 Oct, develop) | Test added; client build passes |
| T-136 | One-click updates: `Update-MarketMind.cmd` / Desktop "Update MarketMind" (git pull --ff-only + `marketmind update <branch>` + health; asks first during market hours); launcher says when GitHub has newer commits; Desktop "MarketMind Terminal" opens a WSL shell | Claude | User | IN REVIEW (4 Oct) | Icons created and parse-checked on this machine |
| T-137 | Repair MarketMind (`Repair-MarketMind.cmd` + desktop icon, self-elevating, `-CheckOnly`): NVIDIA driver version (RTX 50 needs 570+), `wsl --update` (+restart if needed), nvidia-smi inside WSL linked into /usr/local/bin, Ollama models and GPU use, AIAD re-detect, VS Code WSL extension, Windows Terminal "MarketMind (WSL)" profile, icons, health; installer links nvidia-smi before the VRAM check (so 12 GB GPUs get qwen3:14b) | Claude | User | IN REVIEW (4 Oct) | Check-only run on this machine: GPU, models, extension OK |
| T-130 | AIAD analysis of live ideas: when a notifiable live idea's entry triggers (ACTIVATED), its evidence (contract, entry/stop/targets, reasons, trigger price/time) goes to AIAD; stored in `ai_validations` as `idea:<id>:<event>`; ideas use rule `mia-aiad-idea-v1` (single-source data may be SUPPORTED, stale may not); session review shows each idea's AI status; queue bound 8 | Claude | Codex | IN REVIEW (4 Oct, develop) | Orchestrator 231 pass; first live use on the RTX 5070 Ti |
| T-089 | Security: cross-site guard on every state-changing endpoint of Athena, Orchestrator, Tracker and Notifier (`market_observability/web_guard.py`: foreign Origin or `Sec-Fetch-Site: cross-site` → 403); research document fetch limited to public https hosts, redirects re-checked, 2 MB cap | Claude | Codex | IN REVIEW (4 Oct, develop) | Tests: Orchestrator 223 pass, Athena 284 pass (+4 pre-existing). Deploys with T-108 |
| T-085 | Legacy installer folder `mia/wsl/` (invalid Caddyfile, stale units) and the Windows stack scripts (`start-market-stack.ps1`, `stop-market-stack.ps1`, `start-mia.sh`) removed (`2df6bab`); docs updated. Same-origin routing moved to T-129 (P2: CSRF is covered by T-089) | Claude | Codex | IN REVIEW (Codex review 4 Oct: approved with note) | APPROVED WITH NOTE — no references remain in executable/source files; remaining matches are old handoff, archived plan/tracker, and this board documentation. |
| T-088 | Health: `/version` on Athena, Orchestrator, Tracker, Notifier (commit, describe, start time); Orchestrator `/health` lists required / optional / deferred and the platform is degraded when any required service is not healthy (was: only Athena); `marketmind health` shows running vs deployed commit and warns when a restart is needed (absorbs T-070) | Claude | Codex | IN REVIEW (Codex review 4 Oct: approved with note) | APPROVED WITH NOTE — Windows localhost `/version` on ports 8000–8002 reports `a618d4c`, describe, and start times; `marketmind health` reports all 7 checks PASS and deployed/running `a618d4c`. Notifier route is registered, but its service is deferred/off, so no live 8003 check was possible. |
| T-062 | Project Insight dashboard (:4173, embedded by MIA `/insight`): installer now creates `mia-insight` from the repository copy `mia/Project insight` (served as-is, never modified; old hand-made unit replaced with backup); `mia status` includes it; watchdog checks and heals it | Claude | User | IN REVIEW (4 Oct) | Watchdog part live now (`mia-insight=ok`); installer part deploys with T-108 / T-120 |
| T-083 | Security: keep the Kite API secret out of browser `localStorage` during OAuth. Files: `mia/athena/app/client/app/settings/**`, `mia/athena/app/client/app/kite-callback/**` (find every `localStorage` use of the secret); keep it server-side only | Codex | Claude | TODO | `grep -rn localStorage` shows no secret; login still works; then User rotates the secret (T-113) |
| T-110 | Fix 4 long-failing Athena tests (F-020, F-026, F-027): `tests/test_signal_calibration_service.py` (2, missing `strategy_name` column), `tests/test_holding_analysis_backtest_metrics.py`, `tests/test_universe_sync_route.py` (needs `ticker_universe` in its fixture) | Codex | Claude | IN REVIEW (4 Oct; Athena suite 290 passed, 1 deselected) | T-138 fixed the schema prerequisite. Updated stale `profitFactor` expectation to 2.0; isolated `DB_PATH` per route test, reset `_db_initialized`, and initialize its schema. Focused tests: 3 passed. Full documented suite: 290 passed, 1 deselected (`native_windows`), 2 warnings. |
| T-138 | `strategy_performance` keyed on `strategy_name` (migration created `signal_type`; every reader/writer used `strategy_name`, so no win rate was ever stored — live table 0 rows); missing `signal_feedback` table created; existing databases renamed in place (`106d623`). Found by Codex in T-110 | Claude | Codex | IN REVIEW (Codex review 4 Oct: approved) | APPROVED — the in-place rename runs only when the legacy schema has `signal_type` and lacks `strategy_name`; focused migration tests: 2 passed. |
| T-139 | News page "failed to fetch" for every window: one stored story with `confidence: null` made `/news/consolidated` return 500; numeric fields now default safely (`26fa895`) | Claude | Codex | IN REVIEW (Codex review 4 Oct: finding) | FINDING — `_num()` still returns non-finite values for `NaN`/`Infinity` strings (`float()` accepts them); reject non-finite results and add regression coverage so API serialization cannot fail. Existing focused regression suite: 3 passed. |
| T-140 | AIAD `build/lib` (setuptools output) was committed, so every deploy reported a "-dirty" tree; untracked and ignored | Claude | Codex | IN REVIEW (4 Oct, develop) | `git status` clean in /opt/marketmind after the next update |
| T-141 | Installer regression from T-062: it replaced a machine's own `mia-insight` unit (serving `/mnt/d/Projects/Project insight`) with the repository copy; now kept unless `--replace-units`. This machine's unit restored by hand (backup kept) | Claude | Codex | IN REVIEW (4 Oct, develop) | `bash -n` ok; next update prints "keeps its own Insight folder" |
| T-142 | AIAD knowledge: merge-import a host database into a non-empty store (remap chunk ids, skip existing document ids, rebuild FTS), then import MIA's 6,844 documents on this machine | Claude | Codex | IN REVIEW (4 Oct 22:07 IST: live merge on this machine — 376 + 6,606 added = 6,982 documents, 238 kept as AIAD's newer copy; 8,472 chunks; search returns MIA history; backup `knowledge.pre-mia-merge-202610042207.sqlite3`) | Before/after counts reported; point-in-time answers unchanged |
| T-144 | `marketmind update` exited 0 when the MIA step refused (local changes) — a deploy looked done while old code kept running; now stops with an error | Claude | Codex | IN REVIEW (4 Oct, develop) | `bash -n`; second deploy on this machine reached `a3f28e1` |
| T-113 | Rotate the Kite API secret after T-083 is deployed (the old one was stored in the browser) | User | — | BLOCKED | Waits for T-083 |
| T-097 | Re-run the 10-agent test committee (`docs/TESTING_COMMITTEE.md`) after the usage limit resets (7 Oct 21:30 IST) | Claude | User | BLOCKED | Partial scoped artifacts `evidence/testing/2026-10-04/07-orchestrator-ui.md`, `08-PREOPEN-READINESS.md`, and `chart-workspaces.json` are preserved; this is not the 10-area committee, and `00-SUMMARY.md` is still pending. |
| T-114 | AIAD-reported MIA gaps: MIA-T-103 `/ideas?session=YYYY-MM-DD` (AIAD daily comparison uses it + latest ideas for exits); MIA-T-105 provider rows explain role (pass-through vs direct), market session and "closed market, not an outage"; MIA-T-104 already resolved (Insight healthy); MIA-T-102 payload already carries per-source observations — verify on live data in T-107 | Claude | Codex | IN REVIEW (4 Oct, develop) | Orchestrator 226 pass; AIAD 618 pass |
| T-120 | Install the RTX 5070 Ti analysis machine: `docs/RTX5070TI_SETUP.md` §1 (`bootstrap.ps1 -AnalysisProviders "claude,codex,local" -LocalShadow -InstallCloudCli`) | User | Claude | IN PROGRESS (4 Oct evening) — attempt 2 stopped at "application checkout": git 2.34 "dubious ownership" on the Windows-folder .git; fixed (trust .git too, show clone error); also: services now run suite scripts from /opt/marketmind (Windows paths with spaces), `cc4f54a`; user re-running | Both apps open, `marketmind health` PASS, Qwen 14B pulled |
| T-121 | Log the Claude and Codex CLIs in as the service user and run `marketmind ai check` (`docs/RTX5070TI_SETUP.md` §2) | User | Claude | TODO | Both show OK (or RATE_LIMITED when at limit) |
| T-122 | Weekly review of `marketmind ai compare` + sampled answers; propose the provider order change towards local-only | Claude | User | TODO | Written recommendation with numbers |
| T-125 | Make `ProviderManager._zerodha_credentials()` public (`zerodha_credentials()`) and use it in `mia/orchestrator/api.py` (3 call sites) and `providers.py`; no behaviour change | Codex | Claude | IN REVIEW (4 Oct; Orchestrator suite 233 passed) | Public accessor now used by all four API call sites and both provider self-calls. A private compatibility wrapper remains for out-of-scope callers in `ideas/service.py`, `watch_market.py`, and existing tests. Validation: Orchestrator 233 passed, 2 deprecation warnings. |

## P2 — AIAD platform

| ID | Task | Owner | Reviewer | Status | Scope / acceptance |
|---|---|---|---|---|---|
| T-102 | AIAD request priorities: jobs queue by priority then arrival (high = live signal validation and on-demand explanations, normal = text, low = background) instead of an unordered lock race; MIA marks its requests | Claude | Codex | IN REVIEW (4 Oct, develop) | Ordering test; AIAD 619, Orchestrator 228 pass |
| T-128 | AIAD application registry metadata (tags, capabilities per client) and an explicit assessment field in the market capability (replacing MIA's derived status rule) | Claude | Codex | BACKLOG | Split from T-102 |
| T-116 | Paid-AI escalation by capability (from AIAD board AI-030–AI-038: SecretBroker, CloudGateway, Claude/Codex providers, token budget); local first, compact evidence package, explicit approval | Claude | — | BACKLOG | Design before code; no paid call without approval |
| T-117 | AIAD UI: request history (intelligence + text + knowledge), model/hardware status, application registry view (from AI-046, AI-050–AI-053) | Claude | Codex | BACKLOG | |
| T-118 | Knowledge quality: reviewed held-out questions with negatives, BM25 vs learned embeddings decision (old T-022), context compressor (AI-024) | Claude | — | BACKLOG | `aiad/knowledge/evaluation.py` report |
| T-129 | Same-origin browser routing: MIA web server proxies Athena/Orchestrator REST (Next rewrites); streams (SSE, WebSocket) stay direct | Claude | Codex | BACKLOG | No browser REST call to :8000/:8001 |
| T-071 | Trade-review dialog focus and session data state: `mia/athena/app/client/components/trades/TradeJournal.jsx`; UI coverage in `mia/athena/app/client/tests/e2e/dashboard-redesign.spec.ts` | Codex | Claude | IN REVIEW (4 Oct; focused Playwright validation passed on current develop `a618d4c`) | Tab/Shift+Tab stay in dialog; Escape closes and restores focus; older session responses cannot overwrite the latest selection. Focused Playwright: `trades review opens|trade session selection` → 4 passed across desktop and mobile using existing WSL runtime. |
| T-072 | Remove superseded dashboard CSS after the compact redesign (one stylesheet file at a time) | Codex | Claude | BACKLOG | Playwright fixture specs still pass |

## Backlog — trading improvements (Liquide plan, `docs/LIQUIDE_PLAN.md`)

| ID | Task | Owner | Reviewer | Status | Scope / acceptance |
|---|---|---|---|---|---|
| T-020 | Risk inputs before any ALERT release: fresh option quotes, bid/ask/spread, account-wide daily loss and cooldown | Claude | Codex | IN PROGRESS (part 1 `ee3a4c0` deployed on this machine 4 Oct 22:01 IST at user request; part 2 next) | Part 2: account-wide daily loss / trade count / cooldown are in memory only and `record_trade_entry/exit` are never called — rebuild them from Tracker outcomes and persist across restarts. Blocks ALERT release |
| T-021 | Release validation: out-of-sample report with real option outcomes and costs | Claude | User | BACKLOG | Required by the strategy gate |
| T-011 | Shadow selection score and labelled candidates (absorbs T-015 diagnostics) | Claude | — | BACKLOG | |
| T-012 | Scheduled calendar download (results, board meetings, F&O ban list, RBI MPC) | Claude | — | BACKLOG | |
| T-014 | As-of news features for selection (contract by Claude) | Claude | — | BACKLOG | |
| T-016 | Medium-term stock family (±1.2 ATR range, target rule, "Why this trade?") | Claude | User | BLOCKED | Initial stops / holding period decision |
| T-017 | Replay test of "stop to cost after a favourable move" before adoption | Claude | — | BACKLOG | |
| T-018 | Stock cards show sector and market-cap bucket | Codex | Claude | BACKLOG | Needs NIFTY 100 / Midcap 150 membership data |
| T-024 | Exchange-aware daily batch scheduler with missed-job recovery (MIA batches) | Claude | — | BACKLOG | |
| T-025 | Datasets: SelectionExample writer and leakage tests (with T-026 contract metadata, T-029 reviewed dataset) | Claude | — | BACKLOG | |
| T-052 | Decide: separate model-selection and untouched chronological test periods | User | Claude | BACKLOG | Decision needed before T-021 |
| T-053 | Decide: replay gap, cost and ambiguous-bar handling | User | Claude | BACKLOG | |
| T-126 | Insight option evidence for BANKNIFTY and stock options (validator accepts only NIFTY today) | Claude | — | BACKLOG | Same strictness per symbol |
| T-119 | Option-selling analysis (explicitly out of scope until buying is validated) | Claude | User | BACKLOG | |

## Done (most recent first; history before 4 Oct is in the archived boards)

| ID | Task | Owner | Reviewer | Status | Scope / acceptance |
|---|---|---|---|---|---|
| T-112 | User approval to migrate this machine (services stop ~2 minutes; data moved, not copied; automatic rollback) | User | — | DONE (4 Oct 21:55 IST: "refresh it now and run the latest code") | Say "migrate" after Monday's close |
| T-115 | Review Claude's T-104 web-client changes (read-only): `components/ResearchWorkspace.jsx`, `components/MarketResearchPanel.jsx`, `app/chat/page.jsx`, `lib/aiad.js`, `lib/api-client.js` | Codex | Claude | DONE (4 Oct; no findings) | No findings: no dead imports/state, broken links, keyboard blockers, or removed-route calls found |
| T-087 | SQLite rule: add `PRAGMA busy_timeout=30000` wherever a connection is opened without it. Files: `mia/orchestrator/storage.py` (`Repository.connect`), `mia/trade_tracker/` and `mia/telegram_bot/` storage helpers (`grep -rn "sqlite3.connect" mia/orchestrator mia/trade_tracker mia/telegram_bot`) | Codex | Claude | DONE (4 Oct; Claude review: all 6 connection helpers set busy_timeout=30000 — approved) | `python -m pytest orchestrator/tests trade_tracker -q` passes |
| T-099 | Review of Codex's 4 Oct pre-open fixes (credentials, Insight option evidence, chart/replay UI) | Claude | — | DONE (4 Oct) — approved with notes, `docs/reviews/T-099-codex-preopen-fixes.md` | Follow-ups T-125, T-126 |
| T-127 | `fetch_minute_history` overwrote a symbol's whole stored history when fetching one new day; now merges by timestamp (atomic write); Monday runbooks say not to run the old deployed copy | Claude | — | DONE (4 Oct) | Test added; Orchestrator 227 pass |
| T-028 | Daily Liquide-vs-MIA reference comparison scheduled in WSL (`aiad-reference-daily`, weekdays 16:30 IST) | Claude | — | DONE (4 Oct, `ab9a959`) | Part of T-104 |
| T-124 | MIA-T-101: `/api/orchestrator/paper-trades` returned HTTP 500 in production (wrong settings object) | Claude | — | DONE (4 Oct, `de745cd`) | Regression test; Orchestrator 221 pass |
| T-098 | MIA → AIAD advisory validation of WATCH/ARMED/ALERT decisions, `ai_validations` trace | Claude | — | DONE (4 Oct, deployed `fb7f238`) | E2E: qwen3:8b 52 s, hand-off 10 ms |
| T-096 | This machine moved from the Windows-folder runtime to `/opt/mia` (data copied, integrity checked) | Claude | — | DONE (4 Oct) | Legacy folder untouched; rollback script |
| T-094 | Self-healing watchdog with incident reports and AI analysis | Claude | — | DONE (4 Oct) | Fault drill: restart in 65 s |

## Active requirements

| ID | Requirement | Owner | Status | Tasks |
|---|---|---|---|---|
| R-066 | Keep `main` in sync with `develop` after every verified batch so the RTX machine always pulls the latest code (supersedes "main = Monday-stable only") | Claude, Codex (user) | ACTIVE | all |
| R-065 | Insight may be enhanced by us when data we need is missing (changes the earlier "Insight read-only" rule for this purpose; enhancements recorded on the board and reviewed); offer Kite as an alternative source for option data with a dashboard toggle | Claude (user) | TODO | T-143 |
| R-064 | Analysis machine (RTX 5070 Ti): local Qwen 14B plus Claude and Codex CLIs, whichever is not limited answers; measure local vs cloud and move to Qwen 14B only once stable; every user action has a control with a warning tooltip in the app | Claude (user) | IN PROGRESS | T-120–T-123 |
| R-063 | Code in MarketMind only; MIA and AIAD as folders; AI and RAG out of MIA into AIAD; one board; Codex gets only small tickets | Claude (user) | IN PROGRESS | T-103, T-104, T-108, T-115 |
| R-062 | Monday readiness: MIA authoritative, AIAD advisory and never blocking, every signal traceable, no-trade invariant | Claude (user) | IN PROGRESS | T-105–T-107, T-099, T-101 |
| R-061 | MarketMind bundle, launcher, self-healing, test committee, Liquide benchmark | Claude (user) | IN PROGRESS | T-097, T-109 |

## Cleared on 4 Oct (history kept in the archived boards)

- **Done and running in production (closed without further review):** T-001 recorder, T-002 checklist (now T-105), T-013 F&O ban gate, T-031, T-047, T-049, T-059, T-075, T-076, T-078–T-082, T-090–T-096, T-098, MIA-T-101 (paper-trades HTTP 500 fixed 4 Oct), MIA-T-104 (Insight health), MIA-T-107 (now T-104).
- **Superseded:** T-042 shared backtest/chat workspace (chat moved to AIAD), T-022/T-023 RAG and chat tools (now AIAD, T-118), T-050/T-065/T-068 tracker reconciliation (this board), T-030/T-084/T-086 old branch and runtime migration (MarketMind migration done), T-058 (in T-099), T-069/T-080 (verify on live data in T-107), T-070 (in T-088), T-100 (in T-104), T-003 (in T-107), T-004 (in T-105).
- **Closed as UI iteration delivered:** T-040, T-041, T-043, T-044, T-045, T-046, T-051, T-056, T-057, T-066, T-067, T-027 — reopen as new tickets with a screenshot if a defect remains.
- **Out of scope:** T-048 and T-055 (video research), T-054 (learned-policy experiment), old review rows RV-001–RV-005 and findings F-001–F-027 (fixed, superseded by later changes, or folded into T-110 / T-114).
- **AIAD 3 Oct plan** (`aiad/docs/INITIAL_BOARD.md`): built items (hardware, discovery, registry, trials, chat/workspace UI, intelligence API) are done; cloud/paid-AI items moved to T-116, UI items to T-117, context compression to T-118; Athena integration items are obsolete (AIAD consumes MIA's HTTP API only).
