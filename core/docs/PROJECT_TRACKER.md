# Market Inteli Assist — project tracker

> **Archived 4 Oct 2026.** The live board for MIA + AIAD is MarketMind `docs/BOARD.md`. This file is history only; do not add tickets here.


The shared source of truth for **who owns what, what the user asked for, what is being done, what needs review, and
what was decided**. Claude and Codex both read it before starting and update it as they work. Detailed results stay
in the ledgers (`docs/ENHANCEMENT_REVIEW_AND_TASKS.md`, `docs/MIA_IMPLEMENTATION_PLAN.md`); this file links to them.

Last updated: 3 Oct 2026, by Claude (equity pipeline, bug fixes, test repair, Insight NSE_LIVE fix, F&O ban gate, T-047 provenance) and Codex (verified fixes and pending-work reconciliation). Claude commit: 3347250 (3 Oct, pushed).

Codex coordination update, 2 October 2026: canonical tracker retained; collaboration protocol added,
Codex evidence archived, requirement and review gaps recorded below. No Claude peer sign-off is claimed.

## Current status summary — 3 October 2026

This snapshot reconciles the latest recorded evidence, including Claude's concurrent T-059–T-064 batch. It is a documentation update, not a new runtime test. **Implemented/tested is not the same as independently accepted or live-market validated.** Earlier completion statements apply only to their original scope. The last UI build is deployed; later backend changes may still require T-064 deployment.

### Implemented and verified in the latest UI repair batch

| Area | What works / what was fixed | Acceptance and remaining boundary |
|---|---|---|
| Dashboard / heatmap | Dashboard-owned index selection, favourite buttons, sector filtering, 25-company pagination; six-per-side research, explicit watch/entry/old-signal labels; compact pinned cards and visible first company tile on mobile | Final live/fixture dashboard checks 6/6. Unsupported Next 100 is disabled rather than substituted. Full all-page performance work remains T-044 |
| Stock research dialog | Selected price/change/sector/time/quality plus source excerpts and limitations; keyboard focus, Escape and focus restoration | Verified on desktop/mobile; grounded explanation does not grant trade approval |
| News | Two unique pinned stories excluded from feed; pagination retained after refresh; compact cards/source disclosures and one scroll owner | Browser regressions pass; wider global/FII/DII coverage and as-of selection features remain separate data tasks |
| Data / shared shell | Compact consistent headers, aligned help, four compact metrics; Overview and primary content visible; test-mode badge always visible | Desktop/mobile checks pass. A bespoke explanatory tooltip for every field and final populated account-page design remain incomplete |
| Market charts / replay | Fixed lightweight-charts v5 API, shadowed timer, async cleanup/readiness and cancellation; actual candle timestamps; meaningful empty/non-JSON failure states | Live Market Chart and Kite session replay pass both sizes, including 15-minute/hourly selection and report download. Replay financial accuracy and costs are not validated by rendering |
| Orchestrator UI / review | F&O-first; stop-approaching, active and target-hit priority lanes; expandable evidence; compact readable styling; watch-only review no longer divides by zero or invents an entered trade | 22 review/idea tests passed; rendered lane checks passed. Backend buy-only guard/lifecycle changes require separate peer review |
| Broker reconnect | Persisted credential rotation takes precedence over stale worker startup values; cache fingerprint rotates | 7 auth tests pass; repeated stock/index and 50-company probes returned 200 with KITE/STALE off-market. Reconnect consistency in every consumer still requires review |
| Batch / development pages | Existing job status, result investigation and canonical task-board rendering; failed requests no longer look like endless loading or a successful empty report | UI checks pass; missing scheduler/history is explicitly unavailable. T-028 daily reference comparison is not implemented |

**Latest QA:** 18 routes at desktop and mobile sizes; full suite **52/56 passed**, followed by **6/6** affected dashboard checks after the last header deployment. The four full-suite failures concern Orchestrator/Insight service integration on both sizes. Build, lint/type checks and scoped diff checks passed. Tests are not summed across overlapping reruns. Evidence: [QA report](../evidence/reviews/2026-10-03-playwright-pages.md). Anscombe's independent Codex source review approved with notes; Claude acceptance is still pending.

### Existing foundations and newly reported backend work

| Area | Implemented scope | Still outstanding / owner |
|---|---|---|
| Architecture / operations | Shared branch, service boundaries, central Operations logging, launch tasks, evidence manifests, tracker and development board; WSL runtime migration | Deployment/singleton-worker review, restart verification and consistent visible logs; Claude reports improved launcher logs in T-063, not reverified by this summary |
| Research / AI / RAG | Local grounded chat, structured evidence routing, append-only revisions, durable recent-record HTTP intake; development learned-embedding experiment exists | T-022/T-023: independent held-out labels, abstention/calibration, portfolio tools, historical coverage and promotion. Production remains hash/FTS; hash vectors are not learned embeddings |
| Portfolio learning | Broker-fill capture, tested matching and saved session reports/lessons; compact dashboard review card | Fees, overnight cost basis, complete reconciliation and automatic benchmark matching; figures remain gross matched portions |
| Tracker / notifications | Persisted lifecycle and autonomous quote monitoring; evidence image and fake-transport retry/restart tests in earlier checkpoint | Independent acceptance and forward-session tests; Notifier inactive. Real Telegram delivery not tested in UI QA |
| Equity handoff (new Claude batch) | T-059: equity contract, approval handoff/outbox, quote API, Tracker intake and equity lifecycle monitor; Claude reports 153 passing tests | IN REVIEW, not cross-verified here; deployment and genuine stock-specific risk/strategy validation still required; equity and F&O remain distinct |
| Other Claude fixes | T-060 Kite timestamp parsing, T-061 obsolete documentation test, T-062 Insight service path/command, T-063 launcher log commands | Author-reported status retained below; Insight fix is on disk pending deployment. Earlier UI test failures are not retroactively marked passed |

### Pending work in execution order

| Priority | Task / next acceptance | Owner / IDs |
|---|---|---|
| P0 operational | Deploy/recheck latest backend and Insight unit; resolve Tracker browser/CORS failure; show inactive Notifier honestly; rerun four failing integration checks | Claude backend/deploy + Codex UI verification; T-027, T-047, T-062, T-064, F-015 |
| P0 review | Cross-review equity handoff, lifecycle list and bought-CE/PE guard; ensure watch/replay/manual data cannot approve trades | Codex reviews Claude; T-059, T-031, T-049; Claude reviews Codex T-056–T-058 |
| P0 live readiness | Fresh real option prices/spreads/OI, stock-specific ban/event gates, durable loss/cooldown limits, genuine cost evidence and reviewed out-of-sample/forward validation | Claude lead; T-013, T-020, T-021, T-026; remain release blockers |
| P0 session evidence | Review recorder/checklist, refresh broker session before Monday 5 Oct, capture actual session then compare replay | User + Claude + Codex verification; T-001–T-004; future-session evidence is not yet available |
| P1 remaining UI | Finish populated settings/holdings design; fully connect backtest result context into chat; field-specific educational help; measure navigation/proxy latency before further removal | Codex UI / Claude chat tools; T-042–T-044, T-023 |
| P1 batches / data | Exchange-aware post-market scheduling and missed-run recovery; calendar/news features; selection diagnostics; daily screenshot/system comparison with complete versus incomplete outcomes | Codex schedules/UI, Claude contracts; T-012, T-014, T-015, T-024, T-028 |
| P1 strategy / learning | Sector/selection evaluation, chronological datasets, genuine historical membership/contracts and independent RAG evaluation | Claude lead, Codex review; T-010–T-011, T-022, T-025–T-026, T-029 |
| P2 / user evidence | Initial stops/holding periods and losing/exit examples for medium-term references; resolve top-five versus top-six preference; review research proposals/transcripts | User + owning agent; T-016–T-018, T-052–T-055, F-001/F-005 |

No overall completion percentage is asserted: the backlog mixes implementation, review, deployment and evidence gates. Earlier checkpoint was pushed by Claude (T-030); the present working tree has later shared uncommitted/staged changes. This reconciliation does not commit, restart services or change trading rules.

## How we work

1. **Start:** read `AGENTS.md` and this file, check `git status` and recent changes by the other agent.
2. **Capture requirements the same day.** Anything the user asks for gets a row in [Requirements](#2-requirements-register)
   (next `R-` number, the user's words summarised, date, who heard it), linked to tasks. Nothing is left only in chat.
3. **Pick up work:** take a `TODO` in your lane (or assigned to you), set `IN PROGRESS`, your name and the date.
   When finished set `IN REVIEW`, link evidence (tests, screenshots, docs) and name the reviewer.
4. **Cross-review:** the reviewer checks the change, then sets `DONE` or records a flag in the [Review log](#5-review-log-and-flags).
   Inconsistencies between the two agents' work are flagged there and resolved together; web research is welcome.
5. **Out-of-lane requests:** if the user asks one agent for the other's work, add or update the task under the right
   owner, tell the user, and give them a ready-to-paste prompt ([template](#8-handoff-prompt-template)). Proceed only if
   the user insists (for example the other session expired or hit its limit), and note "done by X at the user's request".
6. **Evidence:** anything the user shares or a check produces goes to `evidence/` with an index row in `evidence/README.md`.
7. **Commits:** latest user instruction authorises commit and push (R-036); older no-commit instruction is superseded. Claude configured the exact remote and pushed the checkpoint (T-030). Do not stage another agent's in-progress files. No worktrees. No broker orders. Local Ollama only.
8. **Review evidence:** use `docs/COLLABORATION.md`. Exact file claims, acceptance criteria, commands/results, model/version where relevant, reviewer and unresolved flags belong with every handoff. A Codex subagent review is not a Claude review. DONE requires peer verification of the stated scope.

Statuses: `TODO` · `IN PROGRESS` · `IN REVIEW` · `DONE` · `BLOCKED` · `RULE` (standing rule) · `DROPPED`.

## 1. Ownership (separation of concerns)

| Area | Lead | Reviewer | Main paths |
|---|---|---|---|
| Overall architecture, cross-service contracts, this tracker | Claude | Codex | `docs/`, `AGENTS.md`, service APIs |
| Orchestrator: decisions, risk gate, idea engine, staged alerts, approval inbox | Claude | Codex | `orchestrator/`, `config/ideas.yaml` |
| Trade Tracker and notifier flow (approved-trade monitoring, evidence images, delivery) | Claude | Codex | `trade_tracker/`, `telegram_bot/` — earlier Codex implementation awaits RV-003 |
| Backtesting and replay lab | Claude | Codex | `replay_lab/`, Athena backtest services |
| AI (local Ollama), RAG, knowledge intake, evaluation | Claude | Codex | `athena/app/ai/src/services/rag_repository.py`, `knowledge_bridge.py`, `docs/evaluation/` |
| Chat and grounded research (backend) | Claude | Codex | `grounded_research.py`, chat APIs |
| Insight integration (FYERS / OI, via its APIs only) | Claude | Codex | Insight is never modified |
| Research: agents, web research, reference-app analysis, evidence | Claude | Codex | `docs/SIGNAL_REVERSE_ENGINEERING.md`, `evidence/` |
| UI refinements (Athena client pages and styling) | Codex | Claude | `athena/app/client/` |
| Orchestrator dashboard UI | Claude (workflow and data) · Codex (visual refinement) | each other | `orchestrator/dashboard/` |
| Batch jobs (daily batch, schedulers, after-session reports, ingestion schedules) | Codex | Claude | Athena batch services |
| Heatmap and dashboard market data | Codex | Claude | `market_data/dashboard_market.py`, `SignalHeatmapDashboard.jsx` |
| News (ingestion, pins, pagination, news features) | Codex | Claude | Athena news services |
| Portfolio and broker-fill learning | Codex | Claude | `trade_journal.py`, portfolio pages |
| Settings | Codex | Claude | settings pages and APIs |
| Launcher and stack scripts | Codex | Claude | `start-market-stack.ps1`, `stop-market-stack.ps1` |
| Calendar download scheduling | Codex (scheduler) · Claude (known-at contract / risk consumer) | each other | T-012; agree exact files before implementation |

## 2. Requirements register

`Via` = who heard it. Requirements Codex captured in its own sessions are listed from its ledger for Codex to confirm (C-1).

| ID | Date | Requirement | Via | Status | Tasks |
|---|---|---|---|---|---|
| R-001 | 2 Oct | Every stock and trade notification goes to the Orchestrator approval inbox first; no Telegram until explicitly enabled | Claude | DONE (forwarding off) | — |
| R-002 | 2 Oct | Dashboards show only the top 5 Buy and top 5 Sell, not the whole universe | Claude | FLAG F-001 (research list shows 6) | — |
| R-003 | 2 Oct | Historical replay / TEST mode in one place, one central switch, TEST label everywhere, easy to turn off before live | Claude | DONE | — |
| R-004 | 2 Oct | Core flow: market data → signal → Orchestrator → (later) Telegram | Claude | DONE up to approval | — |
| R-005 | 2 Oct | Dashboard: heatmap only, readable labels, compact indicators, ranked Buy/Sell (direction, rank, trigger status, contract), approaching vs triggered | Claude | DONE (Claude, then Codex) | — |
| R-006 | 2 Oct | Orchestrator: only triggered ideas, clear contract identity on charts, consistent chart/details/commentary, trigger and invalidation explained | Claude | DONE | — |
| R-007 | 2 Oct | Trade review and failure analysis: deterministic first, AI where useful | Claude | DONE | — |
| R-008 | 2 Oct | Document limitations honestly | both | RULE | — |
| R-009 | 2 Oct | Mimic the reference app's notifications (watchlist → idea → activated → targets/exits) in a similar format, our branding, into the approval inbox; replay the screenshot sessions; be accurate | Claude | DONE (16/17 events); selection open | T-010…T-016 |
| R-010 | 2 Oct | Work in the existing checkout and branch; no worktrees | both | RULE | — |
| R-011 | 2 Oct | Do not commit or push the current batch | both | SUPERSEDED by R-036 | — |
| R-012 | 2 Oct | Separate stock and F&O trades for clear visibility | Claude | IN REVIEW (RV-001, RV-002) | — |
| R-013 | 2 Oct | Better stock selection is the main open question; optimise outcomes, use reference agreement only as a check | Claude | IN PROGRESS | T-010, T-011, T-014 |
| R-014 | 2 Oct | Calendar inputs (results, ban list, RBI policy, auto sales, rebalances) downloaded on a schedule | Claude | TODO | T-012, T-013 |
| R-015 | 2 Oct | Start with sector inputs, tested on past sessions this week | Claude | IN PROGRESS | T-010 |
| R-016 | 2 Oct | Live test on Mon 5 Oct: keep a service capturing what Claude needs from the live session | Claude | IN PROGRESS | T-001…T-003 |
| R-017 | 2 Oct | Claude and Codex collaborate: lanes, cross-review, saved evidence, this tracker, requirements captured, TODOs picked up by whoever is free, out-of-lane prompts | Claude | IN PROGRESS | C-1…C-4 |
| R-018 | standing | Decision support only: no broker order placement, modification or cancellation | both | RULE | — |
| R-019 | standing | AI text only from local Ollama; no remote LLM APIs | both | RULE | — |
| R-020 | standing | Credentials only from the environment / Athena env file; never printed, logged, committed or returned by APIs | both | RULE | — |
| R-021 | standing | Demo, replay and sample data clearly labelled; never look like live recommendations | both | RULE | — |
| R-022 | standing | Never impersonate the reference app; copy structure only, under our branding | both | RULE | — |
| R-023 | 2 Oct | Keep the MIA enhancement proposal current (v3: built status, selection as main question) | Claude | DONE | — |
| R-024 | 2 Oct | Medium-term stock ideas like the reference cards (suggested price, buying range, target, sector, category, horizon, "Why this trade?") | Claude | BLOCKED (no initial stops in evidence) | T-016, T-018 |
| R-025 | 2 Oct | Exit notifications like the reference (target hit, stop loss, cost-to-cost) in a similar format | Claude | DONE for target/stop/time; cost-to-cost untested | T-017 |
| R-026 | 2 Oct | General index browsing belongs to the Athena Dashboard, independent of the Orchestrator | Codex | IN REVIEW — implemented and browser verified | T-056; dashboard owns catalogue/membership |
| R-027 | 2 Oct | Pinned cards: index selection and executed broker-fill learning with after-session reports and lessons | Codex | IN REVIEW — scoped implementation | T-043; net costs/overnight basis and automated benchmark matching pending |
| R-028 | 2 Oct | Shared viewport framing (pages fit the screen, internal scrolling), Orchestrator excluded | Codex | IN REVIEW — viewport verified; broader UI work open | T-044, T-056–T-057 |
| R-029 | 2 Oct | News: two pins without duplication, pagination that keeps loaded stories, publication windows | Codex | IN REVIEW — browser regressions pass | T-041, T-056 |
| R-030 | 2 Oct | Favourite index buttons, sector filters, 25-company pagination, top-six research layout | Codex | IN REVIEW — browser regressions pass; F-001 unresolved | T-056; unsupported Next 100 stays disabled |
| R-031 | 2 Oct | VS Code tasks for stack output and central Operations events | Codex | DONE (Codex) — confirm | — |
| R-032 | 2 Oct | Preserve shared screenshots and both agents' analyses; analyse reference evidence daily without losing discussed requirements | Codex | IN REVIEW (archive/protocol); batch TODO | C-2, T-028 |
| R-033 | 2 Oct | Evaluate improvements against Liquide using real evidence and models suited to the task | Codex | TODO; no performance promise | T-021, T-022, T-029 |
| R-034 | 2 Oct | Use context gatherers/subagents, mutual review and primary-source research where useful; record findings and resolve inconsistencies | Codex | IN REVIEW (protocol and read-only reviews) | C-1, RV-005 |
| R-035 | 2 Oct | Out-of-lane requests are assigned to the owner with a handoff prompt; take over only on explicit user instruction when appropriate | Codex | RULE | C-4; COLLABORATION.md |
| R-036 | 2 Oct | Proceed with independent tasks while screenshots are collected; commit and push current work | Codex | Checkpoint pushed by Claude, 3 Oct; later work remains scoped | T-030 |
| R-049 | 3 Oct | Verify every page change in Playwright against intended UI and record failures rather than accepting page shells | Codex | IN REVIEW — test campaign complete; integration failures open | T-056; full 52/56 and final dashboard 6/6, no hidden failing assertions |
| R-052 | 3 Oct | Stock equity ideas must flow through the Trade Tracker approval and notification chain (lifecycle monitoring, state transitions, notification outbox) — same as F&O | Claude | IN REVIEW — implementation reported complete by Claude; acceptance/deployment pending | T-059; reconciled with its task state, prior DONE was author-reported scope |
| R-050 | 3 Oct | Lead developer recovery: fix broken charts/reviews, consistent compact headers, visible primary information and professional UI; higher quality verification | Codex | IN PROGRESS | T-057; explicit targeted lead takeover, preserve Claude active files |
| R-051 | 3 Oct | Reaffirm complete earlier UI list rather than closing broad UI tasks from page-load tests alone | Codex UI / Claude backend | IN PROGRESS | T-040–T-047; item-specific acceptance and blockers in QA report |
| R-053 | 3 Oct | Summarise all work, fixes and remaining requirements; update the canonical tracker | Codex | IN REVIEW — summary delivered | T-065; evidence reconciliation includes Claude's concurrent T-059–T-064 updates |
| R-054 | 3 Oct | Redesign dashboard as compact holistic application overview; readable company cards, resolve four integration failures, refresh development stages | Codex | IN PROGRESS | T-066–T-068; user screenshot preserved; explicit integration repair request, preserve concurrent Claude edits |
| R-055 | 3 Oct | Create a ticket for every possible issue discovered during work, with owner and future verification | Codex | RULE | Record reproduced failures separately from hypotheses; severity, files and acceptance required |
| R-057 | 3 Oct | Dashboard: no pagination; heatmap and research views (Stocks / F&O) always visible as individual buttons/icons, not hidden behind tabs. Orchestrator page: same compaction — remove unwanted information, compact cards, icons over buttons, space optimisation, relevant information only. Stale quotes must stay visibly flagged | Claude (user, special case) | IN PROGRESS | T-075 (deploy), T-079 |
| R-058 | 3 Oct | Production stabilisation: full audit (stack, secrets, code review), one-command Windows→WSL bootstrap (idempotent), `app.sh` control + `doctor`, supervised services with auto-restart and reboot recovery, real liveness/readiness/dependency health, stable vs development branch strategy with tagged releases, safe deploy/rollback, HTTPS/reverse-proxy review, log rotation, backups, CI gate, and full setup/deployment documentation. Phase 0 audit first; no destructive or history-rewriting actions without explicit approval | Claude (user) | IN PROGRESS | T-080–T-089 |
| R-061 | 4 Oct | Bundle MIA + AIAD as one project (new repo **MarketMind**, github.com/Utkarshmishraa/MarketMind) with the launcher, so a fresh clone on another machine runs both; one VS Code workspace with two split terminals only; AI and Data tabs move to AIAD and AI responsibility belongs solely to AIAD; detect failures and restart or diagnose with our AI system, at least better debugging details; a 10-agent test committee with final orchestration for Sunday's full test; work towards beating Liquide; nothing relevant deleted; everything running by Sunday morning | Claude (user) | IN PROGRESS | T-091–T-097 |
| R-063 | 4 Oct | Move the MIA and AIAD code into the MarketMind repository itself (no submodule pointers), strip AI features out of MIA into AIAD, then continue the backlog and fix pending issues. User decisions: repo merge now as a single snapshot commit; AI removal after Monday's session | Claude (user) | IN PROGRESS | T-103, T-104 |
| R-062 | 4 Oct | MarketMinds Monday readiness (supersedes conflicting earlier architecture notes): MIA and AIAD independent; MIA keeps all market logic and stays authoritative; AIAD analyses evidence via capability requests (MIA never names a model), local-first (Qwen 8B minimum), never blocks MIA; statuses SUPPORTED/CONTRADICTED/INCONCLUSIVE/UNAVAILABLE/ERROR with visible failure codes; no fake confidence; every signal traceable (decision, evidence, AI request/result, notification) for post-market review; absolute no-trade invariant; stability over features; everything else ticketed (P0/P1/P2/backlog) | Claude (user) | IN PROGRESS | T-098–T-102 |
| R-060 | 3 Oct | Codebase still shows ~10k file changes: review, clean up code, update README with the commands to run the repo, push to develop | Claude (user) | IN REVIEW | T-090 |
| R-059 | 3 Oct | Make the code run on the RTX 5070 Ti machine with fully automatic installation and server start via script; commit and push; fix main/develop/other branches so the code can be cloned from `develop`. Supersedes earlier no-commit/scoped-commit notes for this batch (user authorised committing the full working tree) | Claude (user) | IN PROGRESS | T-081–T-089 |
| R-056 | 3 Oct | **Special-case reassignment to Claude (user):** professional dashboard — relevant details on top, no pagination, stock heatmap with top-10 rising/falling (Claude decides best layout, no artificial limits), informative rather than static, use space well; re-ramp all page headers to focus on content; compact cards with details on hover; icons instead of big buttons; show Codex the pattern and update the ticket | Claude | IN PROGRESS | T-075–T-077; supersedes header/heatmap parts of T-066 and T-044 |

## 3. Task board

### Current UI and development workspace batch — Codex, 2 October 2026

New requirements R-037–R-048 are captured here pending consolidation into the register. User explicitly assigns these UI refinements to Codex; Claude reviews and owns backend trading/Insight/model work. File claims below prevent concurrent agent edits. App shell stays within one viewport; Orchestrator's chart workspace may scroll/expand internally (specific chart exception retained). No removal of data accessibility to achieve this.

| ID | Requirement / task | Owner | Reviewer | Status | Scope / acceptance |
|---|---|---|---|---|---|
| T-040 / R-037 | F&O first, bought CE/PE only; active, target-hit and stop-near priority groups; compact expandable Orchestrator details | Codex UI / Claude risk | each other | IN PROGRESS | UI only: orchestrator/dashboard/ideas-view.js, dashboard.css, index.html; no invented live premiums or short-option entries; backend lifecycle T-031 |
| T-041 / R-038 | Compact news cards, one controlled scroll area; useful stock research dialog | Codex | Claude | IN REVIEW (3 Oct) | Compact news/pins/pagination/one-scroll checks pass; selected quote and cited evidence dialog, keyboard/Escape/focus tests pass; QA report |
| T-042 / R-039 | Shared backtest and chat workspace, questions alongside results | Codex UI / Claude tools | each other | IN PROGRESS | backtesting/page.jsx, chat/page.jsx, new shared ResearchWorkspace and CSS; keep backend/data tools existing, label context limits |
| T-043 / R-040 | Clear compact settings/holdings, consistent typography, Data icon alignment | Codex | Claude | IN PROGRESS | settings/page.jsx, portfolio/page.jsx and local CSS, data.module.css; preserve actions and account privacy |
| T-044 / R-041 | All-page viewport, consistent colours, accessible compact icons, fast navigation and measured proxy audit | Codex | Claude | IN PROGRESS | globals.css, AppShell.jsx, PageFrame.tsx, Orchestrator embed; remove only proven unnecessary proxy usage |
| T-045 / R-042 | Batch job investigation page with results/status/failures | Codex | Claude | IN REVIEW (read model/UI, 3 Oct) | Existing jobs/result detail verified; Loading/Unavailable/No reports distinct; durable missing histories and new schedulers remain T-024/T-028 |
| T-046 / R-043 | Development-only visual task board: owners, blockers, backlog, reviews, user tasks, counts and task detail | Codex | Claude | IN REVIEW (3 Oct) | Canonical tracker read model, owner filtering and task details verified; local-only access tests; malformed T-049 row and failed-loading label fixed |
| T-047 / R-044 | Verify Insight/FYERS provenance, accuracy and ecosystem integration | Claude | Codex | IN REVIEW (3 Oct) | `_fetch_fyers()` had stale `"FYERS" not in upstream` check rejecting `NSE_LIVE`; fixed to `.endswith("_LIVE")`; regression test added (`test_nse_live_source_accepted_by_fetch_fyers`). Insight API returns `source: NSE_LIVE`; data verified (NIFTY 22421.95, BANKNIFTY, FINNIFTY, MIDCPNIFTY). Provider label `Source.FYERS` is internal to Orchestrator; upstream provenance is `INSIGHT / NSE_LIVE`. No branding change made — R-051 says UI may label as "Market insights" (Codex UI task). 169 tests pass |
| T-048 / R-045 | User-requested video/repository research: relevant suggestions only, no implementation | User (review) / Codex (research) | Claude | IN REVIEW (3 Oct, code-backed suggestions; transcripts unavailable) | docs/VIDEO_RESEARCH_REVIEW.md; user decisions T-052–T-055; no video-content or performance claims |
| T-049 / R-046 | Backend enforcement that F&O opens long CE/PE only; distinguish PE bearish direction from option selling | Claude | Codex | IN REVIEW (3 Oct) — option_type guard + `long_option` field in `ideas/service.py`; 5 segment tests pass; pushed commit 131ddef | Verify option-entry and exit semantics; retain cash-equity separation |
| T-050 / R-047 | Record all review findings/requirements and suggest next independent work; cross-agent handoffs | Codex + Claude | each other | IN PROGRESS | This board and linked review evidence; no cross-lane silent edits |
| T-051 / R-048 | Capture dashboard layout reference screenshot unchanged | Codex | Claude | IN REVIEW | evidence/ui/2026-10-02/manifest.json and original PNG; full SHA-256 verified 3 Oct |

### User research review queue — suggestions only

| ID | Task | Owner | Reviewer | Status | Scope / acceptance |
|---|---|---|---|---|---|
| T-052 | Review separate model-selection and untouched chronological test periods | User | Claude | TODO (user decision) | docs/VIDEO_RESEARCH_REVIEW.md; if approved, assign within T-021/T-025 |
| T-053 | Review replay gap, cost and ambiguous-bar validation | User | Claude + Codex | TODO (user decision) | Existing replay only; real option costs and deterministic regressions before any adaptation |
| T-054 | Decide whether to investigate an offline learned-policy experiment | User | Claude | BLOCKED (dataset, rights and user assignment) | Bought CE/PE only; SHADOW baseline evaluation; no training or promotion authorised |
| T-055 | Review read-only chart/research tooling after obtaining transcript evidence | User | Codex + Claude | BLOCKED (video contents unavailable) | Verify capabilities/provenance/permissions; title alone is insufficient |
| T-056 | Verify all Athena routes and changed UI in Playwright | Codex | Claude | IN REVIEW (3 Oct) | evidence/reviews/2026-10-03-playwright-pages.md; baseline 40/50; final full 52/56 plus final dashboard 6/6; four service/CORS integration failures retained |
| T-057 | Repair chart renderer/review failures and visible compact priority layouts | Codex; Archimedes Data only | Anscombe source review; Claude final | IN REVIEW (scoped fixes; broader T-040–T-044 pending) | Chart v5/readiness/timer/abort, mobile Data, News metadata/header, stop/active/target separation, safe JSON errors; 22 review tests + 7 auth tests; full browser 52/56, final dashboard 6/6; no financial release sign-off |
| T-058 | Saved Kite credential rotation across stale startup worker snapshots | Codex targeted lead takeover | Anscombe + Claude | IN REVIEW | kite_auth_service.py _read_env and fake-token tests only; 7 auth tests pass; repeated stock/index probes and actual dashboard/chart checks pass; no token values or orders |

### WSL resume verification — Codex, 3 October 2026

Playwright page verification requested 3 Oct: Codex claims `athena/app/client/tests/e2e/all-pages-verification.spec.ts`, `athena/app/client/playwright.verification.config.ts` and `evidence/reviews/2026-10-03-playwright-pages.md`, plus this shared tracker. Test against the running WSL build with desktop/mobile viewport checks and read-only UI interactions. Keep Claude's staged documentation migration and candle edits untouched. No settings writes, approvals, broker orders or Telegram sends. Existing generated test artifacts remain local-only.

Additional test-only scope: make `market-desk-readability.spec.ts` and `dashboard-index-selection.spec.ts` use the installed Chromium on Linux while retaining Edge on Windows. Reuse their existing isolated fixture regressions for index switching, dialogs, watch/trigger labels and news pagination. A read-only Codex reviewer checks the new suite; this is not Claude sign-off.

User requires verification of the committed WSL migration and no conflict with Claude. Source is the existing checkout mounted at `/mnt/d/Projects/Market Inteli Assist`, not a new clone. Claude's runtime migration moved from 40a82b6 to e8ea4ef during verification. Codex claims only `athena/app/ai/tests/test_development_workspace.py`, this shared tracker, `docs/VIDEO_RESEARCH_REVIEW.md` and `evidence/reviews/2026-10-03-wsl-ui-verification.md` for this resumed batch. No runtime/migration edits, restart or deployment. T-045/T-046 remain IN PROGRESS until browser verification and Claude review; source/read-model tests are recorded in the evidence note.

Video suggestions are User-owned review tickets; they cannot advance to implementation until the user assigns them. Insight naming requested for ecosystem UX does not authorise deleting third-party licence notices or falsifying FYERS provenance; T-047 must establish permitted integration scope.

### 3 Oct — Claude batch: equity pipeline, bug fixes, test repair

| ID | Task | Owner | Reviewer | Status | Scope / acceptance |
|---|---|---|---|---|---|
| T-059 | Wire stock equity ideas into Trade Tracker approval/notification chain: `EquityIdea` contract, `/api/orchestrator/equity-quote`, `equity_handoffs` table + delivery loop in Orchestrator, `/api/equity-ideas` POST + monitoring in Trade Tracker, `equity_transition()` state machine | Claude | Codex | IN REVIEW (3 Oct) — 8 files changed; 153 tests pass | R-052; see summary below |
| T-060 | Fix ISO timestamp `+0530` → `+05:30` in `orchestrator/ideas/series.py:bars_from_kite()` (second location of same Kite API format issue; `candles.py` was fixed in prior session) | Claude | Codex | DONE (3 Oct) | Addresses part of F-013/F-014 candle failures in WSL |
| T-061 | Fix `orchestrator/tests/test_runtime.py` asserting 200 for deleted `ORCHESTRATOR_ARCHITECTURE.md` documentation endpoint | Claude | Codex | DONE (3 Oct) — now requests `/documentation/readme` | Runtime test suite green: 153 pass |
| T-062 | Fix `wsl/units/mia-insight.service`: wrong `WorkingDirectory` (`/mnt/d/Projects/Insight` → `/mnt/d/Projects/Project insight`) and wrong `ExecStart` (`npm run preview` → `node server.cjs`) | Claude | Codex | ON DISK — pending WSL deploy (copy unit + daemon-reload + start) | Addresses F-015 Insight :4173 unreachable |
| T-063 | Improve `start-mia.sh`: colour-coded live log stream per service (ANSI prefixes via sed), `mia-insight` included in all log commands, `logs-insight` sub-command added | Claude | Codex | DONE (3 Oct) | — |
| T-064 | **WSL restart pending**: `sudo systemctl restart mia-athena mia-orchestrator` + deploy T-062 insight fix. Code changes on disk; services still running pre-fix binaries | User / Claude | — | DONE (3 Oct) — all services healthy: `orchestrator:healthy, athena:healthy, insight:healthy, tracker:healthy` | T-062 Insight unit still needs separate deploy (`sudo cp wsl/units/mia-insight.service /etc/systemd/system/ && sudo systemctl daemon-reload && sudo systemctl start mia-insight`) |
| T-065 / R-053 | Reconcile implementation, fixed bugs, deployment gaps and backlog into one current status summary | Codex | Anscombe evidence review; Claude final | IN REVIEW (3 Oct) | Current summary and stale statuses reconciled; independent evidence review approved with notes, conflicts corrected; 3 board tests pass and T-059/T-065 detail parsing verified; documentation only |
| T-066 / R-054 | Compact holistic dashboard redesign and readable cards | Codex | Anscombe + Claude | IN PROGRESS | SignalHeatmapDashboard.jsx, IndexMonitor.jsx, TradeReviewCard.jsx, new dashboard CSS/overview, dashboard page wrappers, scoped old CSS cleanup and browser tests; preserve data/actions, verify above-fold content |
| T-067 / R-054 | Resolve remaining Insight/Tracker/Notifier integration failures | Codex explicit user assignment; Turing diagnosis | Claude | IN PROGRESS | Existing server health consumer in dashboard.js; verify/deploy existing Insight unit when correct; no live notifications, no blind edits to Claude API/providers/Tracker changes |
| T-068 / R-054 | Development board current stages and refresh evidence | Codex / Archimedes | Claude | IN PROGRESS | DevelopmentBoard.jsx + local CSS, development_workspace.py stage parsing if needed, isolated tests; tracker remains source, no invented completion |
| T-069 | P0: review Insight unknown timestamps and provider attribution | Claude | Codex | TODO — blocks acceptance of provider changes | adapters/insight.py and providers.py; unknown time must not become now, upstream identity must be verified; malformed/missing-time and mismatched-source regressions required; Turing read-only finding |
| T-070 | P1: make aggregate health required/deferred and configured-service states explicit | Claude | Codex | TODO | orchestrator/api.py /health currently only considers Athena for overall status and reports config-presence broker connection; preserve per-service states, test missing required vs deferred services |
| T-071 | P2: trade-review dialog focus, capture races and account-data state review | Codex | Claude | TODO | TradeReviewCard.jsx: verify rapid session changes, stale retained fills, keyboard focus trap/Escape/restore and save notices; no raw account evidence in test artifacts |
| T-072 | P2: consolidate superseded dashboard CSS after isolated redesign acceptance | Codex | Claude | TODO | globals.css + MarketDeskLayout.module.css have layered legacy dashboard overrides; remove only reference-proven unused rules after screenshot parity on affected routes |

### 3 Oct — Claude batch: Insight fixes, candle error surfacing, duplicate route removal

| ID | Task | Owner | Reviewer | Status | Scope / acceptance |
|---|---|---|---|---|---|
| T-069 | Fix `orchestrator/.env` + `orchestrator/adapters/insight.py` + `orchestrator/api.py` + `orchestrator/providers.py`: Insight URL pointed at static :4173 frontend instead of remote API; wrong config attribute name; probe used non-existent `/api/health`; empty timestamp crash on off-market response; `NSE_LIVE` source check rejected as non-FYERS | Claude | Codex | DONE (3 Oct) — 160 tests pass | Addresses F-015; `INSIGHT_API_BASE_URL=http://137.23.42.11:8000` on disk; WSL `.env` must also be updated (T-072) |
| T-070 | Fix `orchestrator/candles.py:fetch_zerodha_candles`: 401/403 Kite auth failures silently returned `[]`; now raises `PermissionError` with actionable message. Fix `orchestrator/api.py` watch_chart / option_alert_chart / replay endpoints to catch `PermissionError` and return HTTP 503 with "Kite access token rejected — refresh via Athena auth page" | Claude | Codex | DONE (3 Oct) — 160 tests pass | Non-auth errors (500, 503, conn-refused) still silently return `[]`; see T-073 |
| T-071 | Remove dead duplicate `/ai/llm-status` and `/ai/gpu-stats` route definitions from `athena/app/ai/src/controllers/news_controller.py` (lines 260–311). Canonical versions live in `system_controller.py` and were already first-registered via `router.include_router(system_router)`. Removed implementations had garbled UTF-8 hint strings and missing `profiles`/`recommendations` fields | Claude | Codex | DONE (3 Oct) — 113 Athena tests pass (1 pre-existing failure) | F-022 pre-existing test failure recorded separately |
| T-072 | Update WSL `.env` file with `INSIGHT_API_BASE_URL=http://137.23.42.11:8000` before service restart. Windows-side `.env` is already correct; WSL file likely still has old `:4173` value | User / Claude | — | DONE (3 Oct) — `insight: healthy` confirmed via `/health` endpoint | `wsl/setup.sh` also updated with re-sync comment |
| T-073 | Surface non-auth HTTP errors from `fetch_zerodha_candles`: added `logging.getLogger` + warning log with HTTP status code and instrument token for `httpx.HTTPStatusError` and other errors; 401/403 still raises `PermissionError` | Claude | Codex | DONE (3 Oct) — 168 tests pass | `orchestrator/candles.py` |
| T-075 / R-056 | Dashboard rebuild (user reassigned Codex→Claude, 3 Oct): one-line header with index pulse + icon actions; index strip (Insight NSE indices + VIX/breadth, independent of Kite); compact KPI cards with hover detail; full sector-grouped heatmap (no pagination) with hover cards; top-10 gainers/losers with proportional bars; compact research rail | Claude | Codex | IN REVIEW (3 Oct) — fixture specs 10/10 desktop+mobile (dashboard-redesign, rewritten dashboard-index-selection, market-desk-readability); production build + lint/types pass; screenshots reviewed (fixed truncated symbols, wasted sector rows, mobile panel collapse, sector-leader bug when unpriced). NOT yet verified on live :3000 — needs client rebuild/deploy. Removed superseded IndexMonitor.jsx, DashboardOverview.jsx, ApplicationDashboard.module.css | Claims: `SignalHeatmapDashboard.jsx`, `IndexMonitor.jsx`, `DashboardOverview.jsx`, new `components/dashboard/*`, new `components/ui/*`. Codex's uncommitted T-066 work preserved as base (backup patch in Claude scratchpad). Stale/missing quotes must stay labelled; colours are movement, not recommendations |
| T-076 / R-056 | Shared compact `PageHeader` + `IconButton` across all Athena pages; remove eyebrow/subtitle clutter; actions become labelled icons with tooltips | Claude | Codex | IN REVIEW (3 Oct) — 12 routes screenshot-checked; `all-pages` heading list updated; `PageFrame` now renders the `onRefresh` its callers already passed (previously ignored). Settings body still has its own duplicate 'Refresh settings' button (Codex follow-up) | Claims header blocks only in: `PageFrame.tsx`, `news/page.jsx`, `chart/page.jsx`, `data/page.jsx`, `BatchWorkspace.jsx`, `DevelopmentBoard.jsx`, `ResearchWorkspace.jsx`, `ai/page.jsx`, `insight/page.jsx`, `orchestrator/page.jsx`. Page bodies untouched |
| T-077 / R-056 | Codex handoff: UI pattern guide (`docs/UI_PATTERNS.md`) — header, icon buttons, compact cards, hover detail, heatmap/movers patterns, do/don't list | Claude | Codex | DONE (3 Oct) — `docs/UI_PATTERNS.md` |
| T-078 | Fix Orchestrator CORS rejecting Athena `tracedFetch` correlation headers (`x-request-id` etc.) → every browser call through tracedFetch to :8001 failed preflight with 400 (user-visible 'Orchestrator reports unavailable' on Batch jobs) | Claude | Codex | IN REVIEW (3 Oct) — `orchestrator/api.py` allow_headers; regression `test_cors_preflight_accepts_athena_correlation_headers`; 170 tests pass; needs Orchestrator restart | Written after T-075/T-076 land so it documents real code |
| T-079 / R-057 | Orchestrator dashboard compaction (user special case): one-line sticky top bar (brand, workspace tabs, NIFTY + H/L/VWAP, provider dots with status/latency in tooltips, mode, clock, SVG sound + refresh icons); trade-sound banner only when alerts await acknowledgement; trade-monitor segments/filters/live-replay in one row; descriptions moved to tooltips; shorter lane/inbox text. NIFTY price shows a stale marker unless a VALID LIVE observation <120s old exists | Claude | Codex | IN REVIEW (3 Oct) — live screenshots standalone + embedded; 171 tests pass. Files also contain Codex's uncommitted T-040 work → not committed (backup patch in Claude scratchpad) |
| T-080 | **Honesty fix (P0):** Insight empty timestamp was stamped with receipt time (Claude T-069 regression) so weekend data appeared VALID/LIVE. Now mode UNKNOWN + STALE → provider DELAYED, never recorded as a live observation. Resolves the earlier Codex T-069 review finding ("unknown time must not become now"). Athena index strip + dashboard header now show stale markers from the Orchestrator verdict | Claude | Codex | IN REVIEW (3 Oct) — `orchestrator/adapters/insight.py`; regression `test_insight_quote_without_timestamp_is_never_live`; deployed (Orchestrator restarted; Fyers now DELAYED) |
| T-081 / R-058 | P0: single uvicorn worker for Athena/Orchestrator (multi-worker supervisor killed blocked workers → dropped requests; duplicate background loops), `PartOf=mia.target`, `TimeoutStopSec=20` | Claude | Codex | IN REVIEW (3 Oct) — deployed to this machine (units backed up in /root/mia-unit-backup-*); 1 process each, health 200 in 4 s, restart 21 s instead of 90 s SIGKILL |
| T-082 / R-059 | One-command new-machine install: `bootstrap.ps1` (Windows/GPU/WSL/systemd/.wslconfig/logon task) → `scripts/bootstrap-wsl.sh` (idempotent: packages, Node 20, `mia` user, `/opt/mia` clone, locked venv, Ollama + qwen3 models by VRAM, `/etc/mia` config, Next build, rendered units, journald cap, health) + `scripts/app.sh` (`mia` status/health/doctor/logs/update with rollback); `requirements/runtime.lock.txt`; `.nvmrc`; `.gitattributes` LF for scripts; `deploy/`; docs/setup/NEW_MACHINE_SETUP.md | Claude | Codex | IN REVIEW (3 Oct) — WSL bootstrap run on this machine into an isolated `/opt/mia-bootstrap-test` (Ollama skipped): steps 1–9 PASS (packages, system Node 20, `mia` user, clone from local checkout, locked venv, GPU detect, `/etc/mia`, `npm ci`, production build), unit guard correctly refused to replace live units; rendered units pass `systemd-analyze verify`; Athena/Orchestrator/Tracker/client from the test install returned HTTP 200 running as `mia`; test install removed. Fixed during validation: git 2.34 ignores `-c safe.directory` → system trust entries; Windows npm leaking via WSL PATH and nvm-only node → system `/usr/bin` Node and PATH sanitising; duplicate NodeSource apt source → reuse existing. Not yet validated: `bootstrap.ps1` on a fresh Windows (first run on the RTX 5070 Ti PC), Ollama install/model pull, logon task |
| T-083 | P0 security: keep Kite API secret out of browser localStorage during OAuth (settings/kite-callback); rotate the Kite API secret | Codex (UI) / Claude (API) | each other | TODO |
| T-084 | Current machine: remove ZERODHA_* from `/etc/mia/athena.env` so the in-app login's `.env.local` is the only credential source | User / Claude | — | TODO (manual, after migration decision) |
| T-085 | P0: same-origin API routing (browser → Next server proxies), fix invalid Caddyfile, decide LAN/HTTPS access | Claude | Codex | TODO |
| T-086 | Migrate this machine from legacy `wsl/units` + `/mnt/d` runtime to `/opt/mia` (`bootstrap.ps1 -ReplaceUnits`) with data copy plan | Claude / User | — | TODO (needs data migration plan for orchestrator/athena DBs) |
| T-087 | SQLite `busy_timeout` in tracker/notifier/orchestrator storage helpers (project rule) | Claude | Codex | TODO |
| T-088 | Liveness/readiness/dependency health + version/commit endpoint per service | Claude | Codex | TODO |
| T-089 | P1 security: CSRF/local-token protection on mutating endpoints; SSRF allowlist for research URL ingest; remove 0.0.0.0 legacy launchers | Claude | Codex | TODO |
| T-090 / R-060 | Repository cleanup (user, 3 Oct): `* text=auto` + renormalisation — WSL/VS Code git showed 329 phantom modified files (CRLF working copies vs LF blobs; Windows git autocrlf=input hid it); removed superseded launchers (root `start.ps1`/`start.sh`, Athena-only `scripts/start*`, `_start-*.cmd`, Dockerfiles/compose binding 0.0.0.0, broken `wsl/install-wsl.ps1`, `scripts/market-intelli.ps1`) and 11 unreferenced client files (verified by repo-wide grep); README rewritten with a single "How to run" section | Claude | Codex | IN REVIEW (3 Oct) — WSL git clean; client build/lint/types pass; vitest 65/65 |
| T-091 / R-061 | MarketMind bundle repo: MIA (develop) + AIAD (claude/market-intelligence-1) submodules, `Launch-MarketMind.cmd` (first run installs, builds Desktop `MarketMind.exe`), suite `bootstrap.ps1`, `MarketMind.code-workspace` (one window, terminals: MIA servers · AIAD servers), `marketmind` command | Claude | Codex | IN REVIEW (4 Oct) |
| T-092 / R-061 | AIAD runs inside WSL under systemd (`/opt/aiad`, Python 3.11, API :8766, web :3100, data `/var/lib/aiad`), installed by MarketMind `scripts/install-suite.sh`; no AIAD source changes | Claude | Codex | IN REVIEW (4 Oct) — installed and healthy on this machine |
| T-093 / R-061 | MIA AI and Data tabs removed (sidebar → AIAD link); `docs/AI_MIGRATION_PLAN.md` (MarketMind) phases the backend AI move to AIAD via its `/v1/intelligence` service-client API | Claude | Codex | IN REVIEW (4 Oct) — tabs removed live (/ai, /data 404); backend migration TODO after Monday |
| T-094 / R-061 | Self-healing: `marketmind-watchdog.timer` (60 s): restarts stopped/failed or unresponsive services (3 failed checks), restart budget 3/hour then `needs-human`; advisories for Kite token expiry on market days, degraded platform, low disk; incident reports with redacted logs + local-AI analysis (AIAD chat, Ollama fallback); `docs/RUNBOOK.md` | Claude | Codex | IN REVIEW (4 Oct) — fault-injection drill is test-committee agent 1 |
| T-095 / R-061 | WSL mirrored networking: WSL reuses the Windows Ollama (GPU, models present) and Windows reaches WSL services on 127.0.0.1; bootstrap reuses an existing Ollama | Claude | Codex | DONE (4 Oct) — verified both directions |
| T-096 / R-061 | Migrate this machine from the legacy `/mnt/d` runtime to `/opt/mia` (data copied, SQLite integrity-checked, single Kite credential file, legacy untouched, rollback script) — supersedes T-084/T-086 | Claude | — | DONE (4 Oct 00:36–01:00 IST) — copied orchestrator 175M, athena 509M, replay 445M, ai data 18M, tracker/notifier; every SQLite copy passed `quick_check`; DB sizes identical; APIs return the migrated ideas (1 Oct 5/5), 200 decisions, news; Kite valid from the single `.env.local`, ZERODHA_* removed from `/etc/mia/athena.env`; services run as `mia` from `/opt/mia`; health all PASS; legacy checkout untouched; backup `/root/mia-migration-backup-20261004003636`, rollback `MarketMind/scripts/rollback-legacy-mia.sh` |
| T-097 / R-061 | Test committee for Sunday: `docs/TESTING_COMMITTEE.md` (10 areas, charters, ground rules, evidence format, orchestration → GO/NO-GO); `docs/LIQUIDE_PLAN.md` scoreboard | Claude | — | BLOCKED (4 Oct) — all agents stopped by the weekly usage limit (resets 7 Oct 21:30 IST) before producing evidence; re-run after reset |
| T-098 / R-062 | P0: MIA → AIAD advisory validation of WATCH/ARMED/ALERT decisions via AIAD's existing `/v1/intelligence` capability API (`market/explain_decision`, bearer client `mia`); background worker, 15-min cooldown, queue bound 3; `ai_validations` table (status SUPPORTED/CONTRADICTED/INCONCLUSIVE/UNAVAILABLE/ERROR + error code, model, latency, request + full result); read-only `/api/orchestrator/ai-validations`; off without `AIAD_CLIENT_TOKEN` | Claude | Codex | IN REVIEW (4 Oct) — `orchestrator/aiad_validation.py`, 16 tests, full suite 220 passed |
| T-099 / R-062 | P0: review Codex's 4 Oct pre-open fixes hot-installed into `/opt/mia` (checkpoint commit `ab8fc75`) | Claude | — | TODO |
| T-100 / R-062 | P1: retire Orchestrator's direct Ollama explanation (`api.py` explain, `ideas/router.py`, `local_llm.py`) in favour of AIAD; Athena AI services per MarketMind `docs/AI_MIGRATION_PLAN.md` phases 2–5 (MOVE/RETIRE) | Claude | Codex | BACKLOG |
| T-101 / R-062 | P1: post-market evaluation over `decisions` + `ai_validations`: outcomes at 5/10/15/30/60 min, MFE/MAE, target/stop reached, AI usefulness, alert latency, source disagreements | Claude | Codex | BACKLOG |
| T-102 / R-062 | P2 (AIAD): explicit assessment field + application/capability registry metadata (tags, priority queues), paid-AI escalation by capability, token/cost accounting, AIAD UI for request history — via AIAD tickets/governance | Claude | Codex | BACKLOG |
| T-103 / R-063 | MIA and AIAD become normal folders of MarketMind (snapshot, user chose no history import; old MIA/AIAD repos stay as archives and must stay reachable while `main` still uses submodules). Installers: fresh install clones the suite to `/opt/marketmind` with `/opt/mia`, `/opt/aiad` symlinks; `scripts/migrate-to-monorepo.sh` switches an installed machine (moves runtime state, auto-rollback); `marketmind update` refuses on the old layout | Claude | Codex | IN REVIEW (4 Oct, MarketMind `develop`) — snapshot verified blob-identical (673 + 174 files); fresh install and migration not yet run; this machine's live stack deliberately left on the old layout until after Monday's session |
| T-104 / R-063 | Strip AI features from MIA into AIAD (AI_MIGRATION_PLAN phases 2–5, supersedes T-100 scope) | Claude | Codex | IN REVIEW (4 Oct, user asked to start now; MarketMind `develop`, not deployed) — AIAD: text/generate capability, /v1/intelligence/status, knowledge store + API + import CLI, Knowledge tab (609 tests); MIA: ai_gateway + knowledge_client, Ollama client/GPU/runtime/RAG/chat removed, Orchestrator explanations via AIAD (Athena 274 pass + 4 pre-existing failures; Orchestrator 220 pass; client build OK). Open: batch jobs review (knowledge intake → AIAD?), Ollama install from MIA bootstrap → suite, live deploy + knowledge import after Monday |
| T-074 | Create `config/release_approval.json.example` documenting the five release gate requirements and exact fields the STRATEGY_VALIDATION gate needs (status, report_file, report_sha256, reviewed_by, minimum_sample_size, all report fields with explanations) | Claude | Codex | DONE (3 Oct) | `config/release_approval.json.example`; gate is informational in SHADOW mode |

**T-069–T-071 detail** (3 Oct, Claude):
- `orchestrator/.env` + `.env.example` — `INSIGHT_API_BASE_URL` corrected to `http://137.23.42.11:8000` (was `:4173` static frontend)
- `orchestrator/api.py` — fixed `config.insight_url` → `config.insight_base_url`; probe switched from nonexistent `/api/health` to `/api/fyers/status`; operations monitor URL reads from config
- `orchestrator/adapters/insight.py` — empty timestamp fallback for off-market hours (`"timestamp": ""` → `datetime.now(utc)`)
- `orchestrator/providers.py` — source check changed from `"FYERS" not in` to `.endswith("_LIVE")` (API returns `NSE_LIVE`, not `FYERS_LIVE`)
- `orchestrator/candles.py` — HTTP 401/403 now raises `PermissionError` with user-readable token-refresh message instead of silent `[]`
- `orchestrator/api.py` — three chart/replay endpoints catch `PermissionError` and return HTTP 503
- `athena/app/ai/src/controllers/news_controller.py` — removed 52 lines of dead duplicate `/ai/llm-status` and `/ai/gpu-stats` route handlers

**T-059 equity pipeline detail** (3 Oct, Claude):
- `market_contracts/trades.py` — new `EquityIdea` Pydantic model with side-aware level validation
- `orchestrator/tracker_quotes.py` — `/api/orchestrator/equity-quote` endpoint (stale-quote guard, sha256 event_id)
- `orchestrator/ideas/store.py` — `equity_handoffs` table; `save_equity_handoff`, `pending_equity_handoffs`, `accept_equity_handoff`
- `orchestrator/ideas/router.py` — `approve` endpoint queues equity handoff after live STOCK_IDEA approval
- `orchestrator/api.py` — `deliver_equity_handoffs()` background coroutine; removed stale `_DOCUMENTATION` entries for deleted .md files
- `trade_tracker/lifecycle.py` — `equity_transition()` state machine (BUY: price≤stop→STOP_HIT, price≥target→TARGET_HIT; SELL: price≥stop→STOP_HIT, price≤target→TARGET_HIT)
- `trade_tracker/storage.py` — `equity_setups` table; `accept_equity_idea`, `tracked_equity_setups`, `observe_equity`, `equity_monitoring_state`
- `trade_tracker/api.py` — `/api/equity-ideas` POST and `/api/equity-ideas/active` GET; wired `poll_equity_once` into monitor task
- `trade_tracker/monitor.py` — `poll_equity_once()`: polls active equity ideas, fetches equity-quote, emits state-change events

### P0 — before and during the live test on Mon 5 Oct

| ID | Task | Lane | Owner | Reviewer | Status | Links / notes |
|---|---|---|---|---|---|---|
| T-001 | Live-session recorder: pass timing and lag during the session; after the close, archive the day's 1-minute bars (F&O stocks, NIFTY, sector indices, option contracts used by ideas) for live-vs-replay parity | Orchestrator | Claude | Codex | IN REVIEW (3 Oct) — `replay_lab/tools/live_session_recorder.py`; polls /inbox every 60s, logs timing+lag to `replay_lab/data/live_sessions/`; post-close archiving via `fetch_minute_history.py`; 5 tests pass | R-016 |
| T-002 | Monday checklist: Kite token refreshed before 09:15, TEST-mode state, worker status, 09:30 NIFTY plan, staged pass timing, inbox volume vs budget, forwarding off | Orchestrator | Claude | Codex | IN REVIEW (3 Oct) — `docs/MONDAY_LIVE_CHECKLIST.md` created; 12 steps pre/during/post session | R-016 |
| T-003 | After the close: replay Monday from the archive and compare with live events | Replay | Claude | Codex | TODO (needs T-001) | R-016 |
| T-004 | Kite access token for Monday: who logs in and how (token expires daily) | Ops | User + Codex (launcher) | Claude | TODO | — |

### P1 — stock selection (R-013 … R-015)

| ID | Task | Lane | Owner | Reviewer | Status | Links / notes |
|---|---|---|---|---|---|---|
| T-010 | Sector inputs on past sessions: 1-minute history Jul–Oct for 213 F&O stocks and sector indices (`replay_lab/tools/fetch_minute_history.py`); sector strength, breadth, cluster, rank in sector at each watchlist minute | Replay / AI | Claude | Codex | IN PROGRESS (history downloading) | Proposal §2 |
| T-011 | Shadow selection score; label every candidate (0.28 ATR before 0.44 ATR by 15:00, underlying-only); per-session top-5 vs rest test (≥20 sessions) | AI / Replay | Claude | Codex | TODO | Proposal §2 |
| T-012 | Scheduled calendar download (results / board meetings, F&O ban list, RBI MPC, auto-sales rule, index rebalances) with `known_at`; history backfill | Orchestrator input / batch | Codex (schedule), Claude (contract) | each other | TODO (source research running) | R-014; handoff schema first |
| T-013 | F&O ban hard gate: no new option idea for a stock in its ban period | Orchestrator | Claude | Codex | IN REVIEW (3 Oct) — `orchestrator/ban_list.py` (BanListStore, WAL+busy_timeout, cache); gate in `intraday_pass` and `staged_pass`; `GET/POST /api/orchestrator/ban-list`; 8 tests pass (168 total) | R-014; MIA plan P0; ban list populated manually or via T-012 automated feed |
| T-014 | News features for selection: Claude writes the as-of feature contract; Codex builds the read-only Athena endpoint | News / AI | Claude (spec) · Codex (build) | each other | TODO | Proposal §2 |
| T-015 | Selection diagnostics in the daily report (notified vs rest label rates) | Batch | Codex | Claude | TODO (after T-011) | — |
| T-016 | Medium-term stock family (±1.2 ATR buying range, target rule, "Why this trade?") | Orchestrator | Claude | Codex | BLOCKED (initial stops, holding period) | R-024 |
| T-017 | Cost-to-cost rule: replay test of "stop to cost after a favourable move" before any adoption | Replay | Claude | Codex | TODO (P2) | R-025 |
| T-018 | Stock cards show sector and market-cap category (needs NIFTY 100 / Midcap 150 membership) | Orchestrator + UI | Claude (data) · Codex (UI) | each other | TODO (P2) | R-024 |

### Platform roadmap (MIA proposal v3, `docs/MIA_IMPLEMENTATION_PLAN.md`)

| ID | Task | Lane | Owner | Reviewer | Status |
|---|---|---|---|---|---|
| T-020 | P0 risk inputs: fresh option quotes, bid/ask/spread, account-wide daily loss and cooldown state | Orchestrator | Claude | Codex | TODO |
| T-021 | Release validation: out-of-sample report with real option outcomes and costs | Replay | Claude | Codex | TODO |
| T-022 | RAG: reviewed held-out questions with negatives, BM25, learned-embedding decision | RAG | Claude | Codex | TODO |
| T-023 | Chat tools: setup ranking, performance, portfolio (portfolio data from Codex's lane) | Chat | Claude | Codex | TODO |
| T-024 | Daily batch: exchange-aware scheduler, missed-job recovery, costs, session report | Batch | Codex | Claude | TODO |
| T-025 | Datasets: SelectionExample writer and leakage tests | AI / Replay | Claude | Codex | TODO |
| T-026 | Historical contract metadata and universe for replays (survivorship) | Replay | Claude | Codex | TODO |
| T-027 | Orchestrator dashboard health-bar CORS / 404 probe noise | UI / integration | Codex UI; Claude services | each other | IN PROGRESS — Athena /health path fixed; Tracker browser/CORS failure and service readiness unresolved, F-015 |
| T-028 | Daily external-reference evidence comparison: idempotent intake, verified transcriptions, session matching, lag/missed trades, separate strategy families, complete/incomplete outcome report and missed-job recovery | Batch | Codex | Claude | TODO; depends on T-001/T-003/T-024 and timestamped evidence |
| T-029 | Reviewed chronological training/evaluation dataset from reference and system evidence; include losses, negatives, costs, universes and leakage checks; compare models to deterministic baseline in SHADOW | AI / Replay | Claude | Codex | TODO; requires T-021/T-025/T-026/T-028; no automatic live promotion |
| T-030 | Verify current checkpoint, commit authorised changes, push enable-notification to the user's exact repository | Operations | Codex | Claude | DONE (3 Oct, Claude) — remote added, 129 files committed, pushed to https://github.com/Utkarshmishraa/MIA.git |
| T-031 | Preserve current-session exits and active lifecycle states in /ideas/top; exclude watch-only options from triggered-only lists or expose an explicit stage; test populated default/list-size contract | Orchestrator | Claude | Codex | IN REVIEW (3 Oct) — `_LIVE_OR_EXIT` set in `ideas/service.py`; 5 segment tests pass; pushed commit 131ddef; review F-007 addressed |

### Reviews and Codex pick-ups

| ID | Item | Owner | Status |
|---|---|---|---|
| RV-001 | Review Claude's Stocks / F&O change in Codex files: `SignalHeatmapDashboard.jsx`, `globals.css`, `lib/market-display.js`, `tests/market-display.test.js`, `tests/e2e/market-desk-readability.spec.ts` | Codex | IN REVIEW; read-only findings saved; watch labels and service-failure UI corrected, Claude sign-off pending |
| RV-002 | Review the Orchestrator segment API (`/inbox?segment=`, `/ideas?segment=`, `/ideas/top` `stocks`/`fno`) for impact on Athena consumers | Codex | REVIEWED WITH FINDINGS; exact segment split consistent, lifecycle/selection issues assigned T-031 |
| RV-003 | Review Codex's RAG, intake, grounded chat, tracker monitoring and evidence-image backend (now Claude's lanes) | Claude | APPROVED WITH NOTES (3 Oct) — all safety/boundary checks pass; temporal filtering and hash fallback rejection correct; see F-024, F-025; two NOTEs in evaluate_rag.py/retrieval_evaluation.py fixed inline |
| RV-004 | Reconcile the third-batch analysis with `LIQUIDE_EQUITY_REFERENCE_REVIEW.md` (GOODLUCK open idea, ±1.2 ATR range) | Codex | TODO |
| C-1 | Add any requirements from Codex sessions missing from §2; confirm R-026…R-031 | Codex | IN REVIEW; R-032…R-036 recorded; earlier implementations confirmed as author-tested, peer review still required |
| C-2 | Save Codex's eleven screenshots and evaluation outputs under `evidence/` with index rows | Codex | IN REVIEW; eleven archived, full hashes / one duplicate in manifest, linked existing evaluation outputs |
| C-3 | Pick up T-014 (news features build), T-015, T-024, T-027 when free | Codex | TODO |
| C-4 | Confirm lanes for: Trade Tracker and notifier, launcher scripts, calendar downloader (T-012), Orchestrator dashboard UI | Codex + Claude | IN REVIEW; current user lanes applied in ownership table and COLLABORATION.md; agree file claims before writes |
| RV-005 | Peer review collaboration rules, evidence archive, updated ownership and requirement history | Claude | TODO; Codex read-only subagent verification recorded in evidence/reviews/2026-10-02-codex-coordination.md |

## 4. Decisions

| ID | Date | Decision | By |
|---|---|---|---|
| D-001 | 2 Oct | Telegram forwarding stays off; every notification is approved in the Orchestrator first | User |
| D-002 | 2 Oct | No commits or pushes for the current batch — superseded by R-036 / D-008 | User |
| D-003 | 2 Oct | Stocks and F&O are separate views everywhere | User |
| D-004 | 2 Oct | Selection optimises outcomes; agreement with the reference app is a diagnostic only | User |
| D-005 | 2 Oct | Calendar inputs are downloaded on a schedule | User |
| D-006 | 2 Oct | Sector inputs first, tested on past sessions this week; live test Mon 5 Oct with a capture service | User |
| D-007 | 2 Oct | Lanes and collaboration rules as in this file | User |
| D-008 | 2 Oct | Current work may be committed and pushed; exact remote must be supplied before push | User request; URL subsequently configured by Claude, T-030 |

## 5. Review log and flags

| ID | Date | Raised by | Finding | Status |
|---|---|---|---|---|
| F-001 | 2 Oct | Claude | Research shortlist shows 6 per side (Codex, `ranking.top_n: 6`) while the user asked Claude for top 5 Buy / top 5 Sell (R-002) | Open — ask the user |
| F-002 | 2 Oct | Claude | Codex's review says GOODLUCK had no candidate; the engine's full history shows a breakout BUY open from 30 Jun, which blocked a second idea on 9 Jul | Addendum written; Codex to confirm (RV-004) |
| F-003 | 2 Oct | Claude | Claude edited Codex-owned UI files for R-012 (user request) | Codex to review (RV-001) |
| F-004 | 2 Oct | Codex context subagent | MIA plan describes completed RAG/intake/tracker scopes as missing in later sections | Current scope corrected; older sections labelled historical, peer verification pending |
| F-005 | 2 Oct | Codex context subagent | GOODLUCK target 615 in Codex's original screenshot vs 614 in later Claude card; single-day evaluation vs prior open-trade history differ | RV-004; preserve both observations, no silent rewrite or rule tuning |
| F-006 | 2 Oct | Codex | Legacy Athena Copilot instructions could select an older roadmap's next task instead of current assigned lane | Root tracker/protocol priority added to nested instructions; RV-005 |
| F-007 | 2 Oct | Codex reviewer subagent | /ideas/top omits current-session exits against prior-session scan; ACTIVE overrides lifecycle states; WATCH_ONLY can be listed as triggered | Open; Claude T-031, reproduction scope in evidence/reviews/2026-10-02-codex-coordination.md |
| F-008 | 2 Oct | Codex reviewer subagent | F&O empty text masks initial or retained-data fetch failure; fresh WATCHLIST can be labelled a trigger | Client fixes IN REVIEW; watch/armed not-entered regression; Claude reviewer |
| F-009 | 3 Oct | Codex | WSL HTTP checks succeed but app browser reports connection refused at Windows localhost:3000; external UI verification cannot yet establish page rendering | Open; Claude migration/forwarding handoff, no public bind or firewall change made |
| F-010 | 3 Oct | Codex | Installed frontend unit path differs from repository unit; Athena/Orchestrator run two workers while some jobs/state are process-local | Review deployment consistency and singleton worker ownership; evidence/reviews/2026-10-03-wsl-ui-verification.md; no duplicate-run claim without measurement |
| F-011 | 3 Oct | Codex | Malformed T-049 table row omitted task from development board | Scope cell restored, regression added; awaiting Claude review; test compatibility fixed for WSL Starlette |
| F-012 | 3 Oct | Codex | Board keeps Loading label after failure; batch page can show NO_RECORDED_REPORTS before successful fetch; older page E2E mocks need direct-API review | IN REVIEW — status handling fixed; direct-API fixtures and live page checks pass; T-045/T-046 |
| F-013 | 3 Oct | Codex Playwright | Market Chart throws TypeError on desktop/mobile: installed lightweight-charts 5.2.0 has addSeries, page uses v4 APIs; init timing and fixed height also need review | IN REVIEW — v5 renderer, timer/readiness/cleanup fixed; live and populated desktop/mobile checks pass, T-057 |
| F-014 | 3 Oct | Codex Playwright | Dashboard quotes and Orchestrator watch charts return 503 in WSL; empty charts cannot be accepted as populated UI | IN REVIEW — post-reconnect quotes/chart/replay now pass; saved credential rotation fixed T-058; broader provider/interval/reconnect consistency pending |
| F-015 | 3 Oct | Codex Playwright | Orchestrator health calls wrong Athena path; Tracker browser request fails; Insight :4173 and Notifier :8003 unreachable | OPEN — Athena /health path fixed by Codex; Tracker CORS pending; Insight unit fix on disk T-062 awaits deployment; Notifier inactive; four full-suite integration failures retained |
| F-016 | 3 Oct | Codex Playwright | Populated Data summary cards clipped Overview on mobile | IN REVIEW — compact metrics/layout; populated Overview in viewport test passes |
| F-017 | 3 Oct | Codex / Turing | Saved reconnect token was overridden by stale Athena worker environment | IN REVIEW — targeted credential precedence/fingerprint fix, 7 tests and repeated HTTP200 quote probes; broader consumer lifecycle pending |
| F-018 | 3 Oct | Codex / Anscombe | Dashboard company tiles clipped on mobile; test-mode badge hidden inside scrolling status strip | IN REVIEW — compact layout plus permanently visible mode column; first tile and full badge visibility verified, final dashboard 6/6 |
| F-019 | 3 Oct | Codex reconciliation | Supporting architecture matrix still says Tracker not built and older supporting-document links overlap Claude's staged documentation cleanup | OPEN — T-050 documentation reconciliation after migration; current tracker summary takes precedence; do not restore/delete Claude files blindly |
| F-020 | 3 Oct | Claude | Pre-existing: `athena/app/ai/tests/test_gpu_telemetry.py::test_record_usage_accumulates_by_task` fails — asserts `defaultModel == "qwen3:8b"` (scalar) but `llm_status()` returns `["qwen3:8b", "qwen3:b"]` list. Confirmed on baseline before today's changes. Test assertion is mismatched with actual runtime shape | OPEN — `athena/app/ai/src/controllers/system_controller.py:95` or test fixture mismatch; no trading logic involved; low urgency |
| F-021 | 3 Oct | Claude | Pre-existing: `orchestrator/tests/test_evidence_photo.py` fails to import — `ModuleNotFoundError: No module named 'PIL'`. Pillow IS declared in `orchestrator/requirements.txt` (>=11,<13) but not installed in the active Windows test venv. Fix: `pip install -r orchestrator/requirements.txt` | OPEN — operational; no code change needed; `orchestrator/evidence_image.py:5` |
| F-022 | 3 Oct | Claude | `fetch_zerodha_candles` broad `except httpx.HTTPError: return []` (after T-070 partial fix) still silently swallows 500 / 503 / connection-refused — manifests as empty chart data with no diagnostic. Only 401/403 now surface a PermissionError | OPEN — see T-073; no data loss, purely observability; `orchestrator/candles.py:258` |
| F-023 | 3 Oct | Claude (T-047) | `orchestrator/providers.py:_fetch_fyers()` had a stale `"FYERS" not in upstream.upper()` check that rejected the real Insight API `NSE_LIVE` source, causing FYERS provider to report `DISCONNECTED` even after the URL fix in T-069. The partner fix to `fetch_fyers_indices()` only addressed the first occurrence | FIXED (3 Oct) — `_fetch_fyers()` updated to `.endswith("_LIVE")`; regression test `test_nse_live_source_accepted_by_fetch_fyers` added; 169 tests pass |
| F-024 | 3 Oct | Claude (RV-003) | `athena/app/ai/src/services/rag_repository.py:803` — `_historical_candidates`: documents with empty `published_at` are silently dropped (NULL comparisons in SQLite). Market event / ticker_snapshot paths always populate `published_at`, so current impact is low. Risk: future ingestion paths omitting `published_at` become invisible to all historical queries with no warning | OPEN — low urgency; fix: treat NULL `published_at` as 0.0 freshness rather than silent drop |
| F-025 | 3 Oct | Claude (RV-003) | `athena/app/ai/src/services/rag_repository.py:957` — evidence_tokens for hash fallback gate includes `symbol` field, meaning a document whose symbol alone matches a query term passes the gate regardless of body relevance. Conservative (over-retrieval, not under-retrieval) and mitigated by low lexical_overlap score; comment should document the intended behavior | OPEN — doc-only fix needed |
| F-026 | 3 Oct | Claude | Pre-existing: `athena/app/ai/tests/test_universe_sync_route.py` fails with `ModuleNotFoundError: No module named 'core.events'` — `athena/app/ai/src/core/` module directory was deleted in a prior checkpoint (commit ea9458a+); `test_universe_sync_route.py` and `app_factory.py` still reference it | OPEN — pre-existing; Codex lane (universe sync route); no trading logic involved |
| F-027 | 3 Oct | Claude | Pre-existing: `test_holding_analysis_backtest_metrics::test_backtest_exposes_extended_validation_metrics` fails — asserts `profitFactor == 1.67` but gets `2.0`; `test_signal_calibration_service` two failures (calibration candidate selection and alignment bonus); all confirmed pre-existing on baseline HEAD | OPEN — pre-existing; Codex lane (backtest metrics, calibration); no trading logic |

## 6. Evidence

See `evidence/README.md` (screenshots, hashes, where each is analysed). Main analyses:
`docs/SIGNAL_REVERSE_ENGINEERING.md` (Claude, three batches), `docs/LIQUIDE_EQUITY_REFERENCE_REVIEW.md` (Codex),
`replay_lab/reference_alerts.json` (transcriptions), `docs/evaluation/` (Codex benchmarks), `replay_lab/reports/` (replays).

Codex attachments: `evidence/external_app/2026-10-02/codex/manifest.json`. Images are local-only and git-ignored;
manifest and sanitised review notes are versioned. Daily comparison is T-028, not yet an executed scheduler.

## 7. Where details live

| Topic | Document |
|---|---|
| Verified work and pending items per batch | `docs/ENHANCEMENT_REVIEW_AND_TASKS.md` |
| Codex's plan and backlog | `docs/MIA_IMPLEMENTATION_PLAN.md` |
| Roadmap and selection proposal | MIA proposal v3 (claude.ai artifact; the user has the link) |
| Replay lab and TEST switch | `replay_lab/README.md` |
| Shared file claims, review gates, evidence and model-use protocol | `COLLABORATION.md` |

## 8. Handoff prompt template

```text
Read AGENTS.md, docs/PROJECT_TRACKER.md and docs/COLLABORATION.md first.
Task <ID>: <title>. Context: <links>. Acceptance: <what proves it is done>.
Set the row to IN PROGRESS with your name, then IN REVIEW with evidence (tests, screenshots) and name the reviewer.
Record any new requirement in §2 and any inconsistency in §5. Do not commit or push unless the user asks.
```

## 3 Oct — R-050 professional UI recovery (Codex lead, user reassignment)
User requests all-page header/viewport repair, visible priority information, chart/review/replay error diagnosis and Playwright verification. T-057 IN PROGRESS: Codex owns globals.css, chart/page.jsx, chart/chart.module.css and Orchestrator dashboard presentation/health URL. Archimedes owns Data page.jsx/data.module.css only. Turing performs read-only backend diagnosis; active Claude edits in wealth_db.py, candles.py and market_contracts/trades.py are preserved. Independent review required. Baseline: full 50 checks 40 passed/10 failed; populated Data mobile regression additionally fails (desktop passes). F-016: populated Data summary cards clip Overview on mobile. Provider 503, invalid JSON, chart library API mismatch and unavailable services are separate failures; no live release gate changes authorized by this UI work.
Targeted cross-lane reassignment T-057: user lead-developer request covers review.py guard only (clean preflight), with a new isolated regression file. No edits to Claude's active API, candle, series, store, contracts or wealth DB paths. Codex also claims clean dashboard index.html/ideas-view.js/option-alerts.js/replay-view.js/related-charts.js/workspace.js for shared sanitized JSON response handling. Current backend diagnosis: expired Kite token; candle failures become empty history; startup credential snapshots/interval aliases/proxy routing require Claude review. No demo substitution for failed live charts.

### R-051 — user repeats full acceptance list (3 Oct, preserved)
T-057 Codex: distinct Stop approaching / Active / Target hits priority groups, F&O first and CE/PE buy-only display; compact consistent headers/theme; Orchestrator expands for charts while other pages retain one viewport with internal details; News compact cards, two pins excluded from feed, one scroll owner; useful stock detail modal; merged research/backtest/chat; clean settings/holdings; Data icon alignment. Existing batch-results and development-board pages must be verified with real content, not heading-only checks. Codex owns presentation and performance measurements; Claude owns missing backend evidence/AI/run integrations, Insight provenance/accuracy and live approval gates. Insight UI may be labelled Market insights in Athena; do not remove third-party notices or modify its source. Evidence/acceptance is item-specific; no blanket DONE. Current verified isolated checks: news pagination/pin dedupe, 25-company pagination, six per-side research cards, source-backed detail dialog, backtest/chat panes, settings/portfolio tabs. Larger layout review remains IN PROGRESS.
Additional Codex scope claim: MarketDeskLayout.module.css compact headers. Shared chart library migration/readiness/abort/timer fixes and Data compact layout require independent review and new full-browser run. Provider connected user update triggers live recheck, not assumed health.
Codex claims clean DevelopmentBoard.jsx and BatchWorkspace.jsx for F-012 status honesty: Loading after failed board fetch; report absence before a successful result. Acceptance: unavailable != no reports; retained data labelled stale. No API/job changes.
Visual screenshot review found overlong merged news source labels consuming multiple headline rows. Codex claims clean news/page.jsx to show compact source metadata with full attribution in disclosure; MarketDeskLayout.module.css owns density. Correct shared embed-header selector is insight-embed-header (not embed-header); compact outer Orchestrator header must retain its page name/link without competing with the trade desk. No content or attribution removed.
F-017 / T-058 Codex targeted lead reassignment: stale per-worker Kite credential reads cause dashboard quotes 503 despite user reconnect. Clean preflight kite_auth_service.py; owns _read_env precedence only and new test_kite_credential_refresh.py. Saved credential values must take precedence over startup worker environment, fingerprint cache updates automatically. No credential values read/logged, no broker mutations, no changes to Claude's active backend files. Require peer review and live repeated quotes; broader broker state/typed failure work stays Claude.
T-041 modal follow-up scope 3 Oct: Archimedes owns only MarketResearchPanel.jsx, SignalHeatmapDashboard.jsx selected-item prop wiring and optional local MarketResearchPanel.module.css. Acceptance: selected company price/change/sector/as-of/quality alongside grounded evidence, limitations and sources; keyboard close/focus; no extra broker fetch or synthesized trade recommendation. Main Codex owns deployment/test evidence. Settings/holdings style review and measured navigation/proxy work stay open rather than treated complete from tab checks alone.
Shared PageFrame header now omits a permanent Waiting for sync label when a page never supplies update time; real supplied times show IST. Exact header typography normalized across module pages. News QA now explicitly asserts one vertical scroll owner and no nested vertical scrollbars, rather than only recording root viewport dimensions.
Local browser QA output now ignored via .gitignore (clean preflight); no tracked prior artifacts removed. T-058 independent source/fake-token review APPROVED WITH NOTES (Anscombe). Seven auth tests pass, including persisted rotation + verification fingerprint invalidation. After services settled: five quote probes and 50-company batch HTTP200, KITE provenance preserved, STALE correctly shown off-market; actual dashboard/chart browser checks 4/4 pass. Existing other Kite consumers/disconnect semantics remain Claude follow-up; not claimed fixed.
Actual trade-desk screenshot revealed priority group headings still spread vertically despite existing controls. Fixed via three compact desktop lanes (Stop approaching, Active, Target hits) sharing the first row; expanded evidence occupies full width; mobile stacks without constraining charts. Screenshot and rendered group tests required, not merely control presence. Trade sound strip and repeated explanatory text use compact readable styling; audio/approval behavior unchanged.
Historical F-018 finding: stronger populated mobile dashboard regression found first company tile clipped beneath pinned cards, despite viewport and DOM-count checks passing. Root causes: header status wraps plus oversized scan row, duplicated card padding and tall filter controls. The subsequent compact layout and fixed mode-badge placement passed the explicit viewport checks. This scoped fix is IN REVIEW; broader T-044 remains IN PROGRESS for performance and remaining all-page acceptance.

Final T-056/T-057 acceptance: full Playwright **52/56** across desktop/mobile eighteen routes; **6/6** affected dashboard checks after last header deployment. Production build/lint/type check passed. F-018 first tile visible; TEST MODE badge permanently outside scrolling status strip and fully visible in both viewports. Source review Anscombe APPROVED WITH NOTES; Claude final review pending. F-013 chart library/timer/lifecycle repaired; F-014 live chart/replay and dashboard probes now succeed after broker reconnect and targeted reader fix. F-015 remains OPEN for Insight/Notifier readiness and Tracker browser/CORS; four full-suite failures retained. Full chronology, hashes, safety and handoff: evidence/reviews/2026-10-03-playwright-pages.md. Broader T-040–T-044, T-028 and financial validation are not marked done from this scoped QA batch. No commits, orders, approvals or Telegram sends performed in this batch.

T-067 implementation scope confirmed 3 Oct: Insight installed unit invokes Node 12 (/usr/bin/node), which cannot resolve node:http; update only ExecStart to verified /usr/local/bin/node (20.20.2), preserve external Insight source. Replace dashboard.js direct browser probes with existing same-origin /health aggregator; this removes CORS-only Tracker failures and labels Notifier deferred instead of probing an intentionally absent service. No Notifier startup or delivery enabled. Claude's backend /health overall flag is not used as a data-validity claim.
P0 peer finding for Claude, T-047: Turing's read-only review of current dirty adapters/insight.py + providers.py reports missing event timestamps replaced with now and permissive *_LIVE source accepted as FYERS. Needs explicit upstream identity and unavailable/invalid unknown timestamps; deployment success must not promote this data into valid live evidence. Codex did not overwrite Claude's active provider changes.

## 4 Oct — bundled MarketMind pre-open recovery (Codex, user reassignment)

R-054: user reports connected Zerodha still rejected in Orchestrator, duplicated headers, missing Market/Contract/Replay charts, asks to inspect actual Insight feature use and prepare next live session/release. User explicitly assigns this recovery to Codex in the merged MarketMind checkout. Work on current clean MIA `develop` submodule; no branch switch or alternate checkout. This session's bundled scope supersedes the older standalone checkout/branch assumptions for these changes only. Preserve SHADOW, forwarding off, broker read-only and all financial evidence/release gates.

T-074 / R-054 — IN PROGRESS, Codex, 4 Oct. Credential refresh across config/providers/pipeline/chart/replay; exact root file claim: orchestrator/config.py, providers.py, pipeline.py, api.py, replay.py, release.py, dashboard/release-ui.js; new orchestrator/tests/test_credential_refresh.py and release readiness tests. Acceptance: persisted atomic credentials supersede stale process snapshots; no stale-token reuse after reconnect/disconnect; quote/candle/replay requests use current pair; safe diagnostics; actual existing broker session verified without revealing credentials. No changes to Insight source or trading policy.

T-075 / R-054 — IN PROGRESS, Codex UI subagent orchestrator_ui; exact file claim: orchestrator/dashboard/index.html, dashboard.css, workspace.js, related-charts.js, replay-view.js, option-alerts.js. Acceptance: compact shared header; hidden charts resize on tab reveal; independent timeframe errors preserve successful charts; replay rendered and error/empty states safe; desktop/mobile browser validation. New UI test file must be claimed separately. Root owns other files. Independent Codex review supplements pending Claude acceptance.

T-076 / R-054 — IN PROGRESS, Codex readiness review. Actual Insight consumption and release blockers documented in parent evidence/testing/2026-10-04; distinguish SHADOW observation from ALERT release. No fabricated validation reports or approvals. Tomorrow 5 Oct requires a fresh daily Kite session and market-time provider verification; no GO-for-alerts claimed from Sunday operational tests.
T-075 additional exact claim: orchestrator/dashboard/ideas-view.js for chart locale only; core/tests/test_orchestrator_chart_ui.js for chart lifecycle/partial-failure/replay regressions. Populated QA exposed invalid environment locale `en-US@posix`; explicit en-IN added across chart renderers without modifying financial data.
T-077 / R-054 — IN PROGRESS (4 Oct), Codex user-assigned Insight consumer repair. Exact claim: orchestrator/insight_options.py (new), orchestrator/tests/test_insight_options.py (new), existing claimed config.py/providers.py/pipeline.py; docs/MONDAY_LIVE_CHECKLIST.md for obsolete Windows/token-copy instructions. Actual remote API exposes /api/market/option-chain/{symbol}; old consumer calls nonexistent /api/options/chain (404). Correct route/strikes/OI/totalTradedVolume mapping; accept only exact requested strike, verified fresh dated upstream data, preserve zeros, never substitute first row or fabricated timestamps/expiry. Current MARKET_CLOSED/untimed/CURRENT response remains ineligible. No modifications to Project Insight, live release gates or strategy thresholds.

4 Oct verification update: T-074/T-075/T-076/T-077 IN REVIEW (Codex), pending named Claude acceptance. Scoped evidence: ../../evidence/testing/2026-10-04/08-PREOPEN-READINESS.md. Current valid saved Kite session accepted profile/quote/history HTTP200; credential refresh installed, charts/replay working. Full Orchestrator200 PASS before final option-identifier correction, affected Insight23 PASS after it (overlapping counts); chart UI4 PASS; existing Orchestrator/Insight desktop/mobile4/4 PASS; final populated ATM CE charts four frames and 1 Oct replay both viewports pass with no page errors. Independent Codex review approved with reported findings fixed; not attributed to Claude. T-027/F-015 earlier Tracker/Insight connectivity issues not reproduced; broader financial/data provenance and market-open verification remain outstanding. SHADOW observation conditional go; ALERT release still blocked by missing genuine strategy approval and live evidence. No recorder active Sunday; Monday start required. Installed scoped runtime files with backups; no orders/approvals/Telegram/push/commit or mode changes.
