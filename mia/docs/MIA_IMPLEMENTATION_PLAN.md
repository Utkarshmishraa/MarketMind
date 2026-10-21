# MIA implementation plan and pending work

## Current status pointer — 3 October 2026

The current fixed/partial/pending summary, assignments and review gates are in [PROJECT_TRACKER.md](PROJECT_TRACKER.md#current-status-summary--3-october-2026). Latest UI QA: 52/56 full checks, then 6/6 affected dashboard checks; remaining service integration failures are retained. Claude's newer equity handoff and Insight unit changes have separate review/deployment states (T-059–T-064). Earlier sections below are implementation history, not a claim that every change is deployed or financially validated. T-030 records the configured remote and pushed checkpoint; later shared changes are still pending scoped commit/review.

## Current coordination checkpoint — 2 October 2026

Current assignments, requirements and review states are canonical in PROJECT_TRACKER.md; read it and
COLLABORATION.md before each batch. Root AGENTS.md and both agent entry points now require this preflight.
User authorises commit/push of the current work; earlier no-commit entries below are historical. An exact Git
repository URL was subsequently configured and the checkpoint pushed by Claude on 3 October (T-030). No branch switch or worktree is authorised.

Codex's eleven reference screenshots are archived with full hashes and one duplicate in evidence/external_app/
2026-10-02/codex/manifest.json. Daily reference comparison and reviewed model datasets are T-028/T-029, not
already-running jobs. Peer-review reports are preserved in evidence/reviews. Claude review remains pending.

Read-only subagent review found shortlist API issues: current-session closed outcomes omitted against a
previous-session scan, active lifecycle events flattened to TRIGGERED, watch-only rows admitted as triggers.
Claude owns T-031 for these corrections. Codex's UI now labels explicit watch/armed states as not entered and
shows failed F&O research fetches even with retained cards. Top-five/top-six remains an explicit unresolved
request conflict; no strategy or notification-budget threshold was changed in this coordination batch.

## Liquide equity reference / market desk verification — 2026-10-02

Four user-supplied medium-term equity cards compared with read-only Kite history using prior completed daily bars and pre-publication 5m bars. PITTIENG and MUFIN produced existing flash trigger approximations within the displayed ranges; EIMCOELECO remained a watch candidate; GOODLUCK had no candidate. This does not prove medium-term reproduction, live alert delivery or superiority. See LIQUIDE_EQUITY_REFERENCE_REVIEW.md and evaluation/liquide-equity-reference-check.json. Equity, stock-option and NIFTY option methodologies stay separate; no financial thresholds were tuned to these screenshots.

Dashboard: exact favourite buttons, independently loaded index/membership quotes, more informative 25-company tiles, sector filters, wider overview/smaller broker review, source-backed research dialog. Research displays up to six buy/sell entries with asset type, watch versus recorded-trigger/exit states, timestamps and stale/untimed warnings. Only the future-scan display shortlist changed to six; notification budgets and strategy formulas did not. Cached five-entry scans remain five until refreshed. Removed unused old heatmap signal/liquidity reinterpretation; price colours are monitoring data.

News: two pins excluded from feed, canonical URL dedupe, server cursor pagination, retained loaded pages through refresh, explicit publication window. Removed per-story Ollama HTTP model lookup during ingestion; previews marked NOT_RUN and missing publication times stay unknown. Live recent-news availability rose from two visible records during stalled processing to 344 source records after restart. Single-sample local /news response timings were 25ms (3 days) and 5ms (7/30 days), not a latency percentile or provider guarantee.

Verification so far: 63 frontend unit tests, 15 affected Server tests, 11 stock/option research regressions, three installed-Edge dashboard/news browser tests; production build passed. Initial Python test attempt hit sandbox temporary-directory permissions; rerun passed with that access. Live 1440×900 dashboard/news checks showed no page errors or failed requests, 25 dashboard tiles, no root-page overflow, and source pagination available. Desktop screenshots reviewed; live 390×844 Dashboard/News checks also had no root overflow or page errors. Remaining: medium-term rationale/stops and losing lifecycle examples; original-time membership/selection and costs; independent held-out/forward testing; Next 100 provider support; learned semantic/generative research promotion. No commits, pushes or live Telegram sends.

## Dashboard-owned indices and trade learning — 2026-10-02

The user's revised ownership instruction moves general index browsing to Server Dashboard. New dashboard index/membership/quote endpoints have no Orchestrator dependency. Selecting an index changes its company list; Nifty 50, Next 50 and Midcap 150 source lists were verified as 50/50/150 records. Missing or unsupported membership never silently uses another index's stocks. Old fixed 50-stock dashboard hook and visible NSE/BSE lookup details were removed; exchange identity remains internal where required for correct provider mapping. Existing Orchestrator compatibility consumers are listed for follow-up migration, not deleted blindly.

Pinned cards now include index selection and executed broker-fill learning. Same-day FIFO matching, partial/short fills, account separation and duplicate capture have tests. Background capture persists fills and content-versioned after-session reports; the user can select captured sessions, record Liquid observations and system references, and save lessons. Fees and overnight basis remain unresolved, so results are labelled gross matched portions rather than net account P&L or strategy accuracy. Automatic Liquid matching and verified comparison remain pending.

Shared viewport framing excludes Orchestrator. Dashboard companies paginate and research uses a separate view; Data/News lists stay bounded; Chat, Settings, Backtesting and AI sections use tabs with internally scrollable details. Browser checks at 1440x900 confirmed document and workspace height equal the viewport for all eight checked pages. Question-mark help and card/field descriptions distinguish user meaning from source/file ownership. Some explanations remain domain-level rather than a bespoke description of every individual field.

VS Code tasks expose stack startup output and the existing central Operations stream; no additional logging backend. See UI_OWNERSHIP_AND_DUPLICATION_REVIEW.md for repetitions to review before removal and operational usage.

Verified: 59 frontend tests; 29 affected Server API/market/journal tests; production build; targeted installed-Edge test for index switching, source ownership, tooltip and review dialog. The first browser-test invocation required an unavailable bundled Chromium; it was rerun successfully using installed Edge. No commits, pushes or live Telegram sends.

## 2026-10-02 uncommitted implementation checkpoint

At the user's request, do not commit or push this batch. Preserve the current branch and other agents' changes.

Implemented in this batch:

- Append-only RAG revisions with database immutability triggers and availability-time retrieval. Pre-migration overwritten history cannot be recovered.
- Durable, idempotent HTTP intake of recent Orchestrator decisions, daily summaries and closed idea reviews; restart-safe pending jobs. Intake is bounded to recent records, not a complete historical backfill. Idea reviews are strategy outcomes, not broker executions; costs remain unverified.
- Grounded research routing for recorded setups, data coverage and daily decision counts. Citations, timestamps, stale/unavailable states and limitations are displayed in chat. Portfolio questions explicitly require portfolio selection; no invented account P&L.
- Real-news development embedding comparison: 287 cached public news documents and 20 provisional title-derived questions. Hash/lexical recall@5 0.80 versus local nomic-embed-text:v1.5 1.00; MRR 0.7125 versus 0.8392. Learned retrieval had higher latency. See evaluation JSON for model digest and measurements. Labels are not independently reviewed and this is not a production strategy or retrieval accuracy claim. Production retrieval remains hash/FTS.
- Autonomous approved-trade quote monitoring through a read-only Orchestrator boundary, exact instrument validation, stale/outage degradation, expiry handling and restart persistence.
- Deterministic underlying chart PNG from immutable trigger evidence; future candles rejected. Notifier accepts the known local evidence ID, prepares the image before sending, safely retries preparation failures and marks ambiguous Telegram sends for review. Current image shows underlying candles/forecast levels and separately labelled option premium plan; full indicator overlays remain pending.
- Launcher reuse now retains verified parent/child process ownership. Parser validation passed; repeat-start runtime validation remains to be recorded.

Verification: affected Server temporal/intake/grounded-research tests: 11 passed. Frontend checkpoint: 59 tests and production build passed. Orchestrator/service regression: 146 passed, including fake Telegram photo delivery, future-candle rejection, tracker outage/restart recovery and expiry without fabricated quotes. Existing test warnings remain. PowerShell parser validation passed and repeat-start retained every saved process identity. Updated services are running; Data/Chat pages were checked in headless installed Edge. Runtime HTTP intake began queuing real recent records; indexing is asynchronous and initial backlog completion is not claimed. No real Telegram message was sent and delivery remains disabled/unconfigured.

Still required before live release: independent held-out evidence labels, learned-model abstention calibration and promotion review; genuine option/OI/cost inputs and stock-specific risk gates; complete historical backfill and session-aware outcome reports; selectable portfolio tools; forward market observation and reviewed strategy validation. These depend on real evidence and cannot be replaced by synthetic success or decision counts.

Reviewed against the current working tree on 2026-10-02. This plan reconciles `server/docs/MASTER_IMPLEMENTATION_PLAN.md`, the shared enhancement ledger, architecture documents and actual code. Earlier claims that RAG/chat/charts do not exist are outdated. Do not implement old infrastructure recommendations blindly.

## Working rules

Before every implementation batch: read AGENTS.md, PROJECT_TRACKER.md, COLLABORATION.md, this plan, the affected domain documentation and current code; check Git status for concurrent ownership; identify the actual gap; implement in the existing owner; run affected tests; update verification and limitations. Work in the current checkout on enable-notification. No new worktrees. Preserve Insight and Server research. Claude currently owns Orchestrator/idea/replay changes; coordinate before editing those files.

## Current foundations

- Market adapters, provenance, frozen decisions, release checks, sessions, manual contract charts, off-market fixtures and replay exist. They do not establish financial accuracy.
- Tracker intake/lifecycle persistence, autonomous quote monitoring and notifier inbox/evidence-image isolation passed local fake-transport/restart tests in the checkpoint above. Independent review and real forward-session acceptance remain pending.
- The server has news ingestion, technical/research services, local Ollama, knowledge ingestion and SQLite/FTS plus 64-dimensional hash-vector retrieval. Hash vectors are not learned semantic embeddings.
- The server chat now has cited retrieval and structured routing for recorded setup/coverage/decision counts. Selectable portfolio tools and reviewed generative/learned-semantic promotion remain pending.
- Operations telemetry is separate from financial outcome validation.
- Concurrent Orchestrator idea engine/review/replay work is present but uncommitted by its owner. Treat its reported results as provisional, not as this task's verification.

## Prioritized backlog

| Priority / milestone | Remaining work | Owner / dependency | Acceptance |
|---|---|---|---|
| P0 / M1 correctness | Actual fresh option quotes, bid/ask/spread, contract expiry and stock-specific event/ban gates; durable account-wide daily loss/cooldown state | Orchestrator + Tracker; Claude's active changes | Every missing/invalid input blocks entry; restart tests; no demo evidence admitted |
| P0 / release | Reviewed out-of-sample validation with real option outcomes, costs and matching config; forward-session observation | Independent validation / release owner | Auditable approval and sample coverage; no accuracy claims from code tests |
| P1 / lifecycle | Independent review and forward-session acceptance of locally tested quote monitoring, outage recovery, evidence images and fake-transport notification tests | Tracker/Notifier + Orchestrator boundary | Entry to target/stop survives outages/restart; no duplicate logical alert |
| P1 / operations | Independent repeat-stop review; saved child-process ownership and repeat-start identity retention already locally verified | Root launcher | Reuse retains ownership; stop affects only managed processes |
| P1 / M2 grounded chat | Intent routing to structured market, portfolio, setup and performance tools; as-of/freshness/coverage envelopes | Server APIs, read-only external service APIs | Exact deterministic figures; explicit unavailable/stale data; source evidence for answers; LLM cannot approve a trade |
| P1 / M3 RAG evaluation | Representative question/expected-source dataset, recall/MRR/latency measurements, baseline vs local learned embeddings | Server RAG, reusable existing corpus | Reproducible benchmark before selecting embeddings/store; no new vector service by default |
| P1 / M3 ingestion | Review locally implemented recent-record durable intake; complete historical backfill and coverage/retry acceptance | Server consumes versioned Orchestrator HTTP APIs | Idempotent ingestion, explicit knowledge availability time, restart/retry tests; no shared database reads |
| P1 / M3 historical evidence | Review implemented append-only document revisions; complete original-time universe/source lineage | Server knowledge repository | Reconstruct available revisions; pre-migration overwritten history remains unrecoverable |
| P1 / M3 daily analysis | Exchange-aware scheduler, missed-job recovery, deterministic costs/MFE/MAE/outcomes and revisioned reports | Existing batch/analysis owners | Incomplete inputs marked; narrative uses only report facts; reporting independent of Telegram |
| P1 / M4 replay/datasets | Historical contract metadata/universe, verified option fills, spread/slippage/costs, ambiguous bar policy, chronological datasets | Independent validation layer | No future-data leakage; underlying-only replay never presented as option P&L |
| P2 / retrieval | True BM25 relevance and semantic candidate recall/reranking, retrieval score labeling and index/model versioning | Server RAG; evaluation first | Measured gain on held-out questions; score is relevance, not success probability |
| P2 / research UX | Grounded answer UI, unavailable evidence handling, user pin preferences and report navigation | web client | Source links/time scope visible; compact responsive cards |
| M5 predictive baseline | Dataset/model registry, walk-forward calibration, baseline comparison | Requires sufficient verified M4 data | Net risk/performance measured against deterministic baseline in shadow mode |
| M6 promotion | Drift monitoring, reviewed promotion/rollback; optional explanation fine-tuning | Requires M5 evidence | No automatic trading-rule changes from AI |

## Historical time-aware retrieval batch (superseded in scope by checkpoints above)

1. Time-aware knowledge search `as_of` requires an aware timestamp and normalizes to UTC. Both source publication and stored revision timestamps must be at/before the cutoff. Undated evidence is excluded from historical searches.
2. SQL applies the time filter before candidate limits for both FTS and non-FTS paths. Historical searches do not lazily create current ticker snapshots. Freshness ranking uses the requested historical clock.
3. Retrieval cache keys include cutoff and retrieval version. Changed-document ingestion invalidates cached answers. Citations carry source publication, indexed revision time and content hash.
4. Research UI consumes the actual `results` response, shows evidence excerpts/source timestamps and exposes a local-time cutoff selector converted to UTC.

Limitations: current corpus replaces changed documents, so an overwritten earlier revision is excluded rather than reconstructed. Historical searches therefore return a conservative available subset, not a complete historical market archive. Corpus size is not query coverage. Semantic quality has not been benchmarked. No new embedding/store dependency, model download, fine-tuning or live decision change was introduced.

Verification: 8 affected RAG tests passed, including FTS/non-FTS historical exclusion, publication-vs-ingestion timing, cutoff cache isolation, ingestion invalidation and timezone rejection. 56 frontend tests passed. Production build including lint/type checks passed.


## Historical retrieval evaluation batch (current scope in checkpoints above)

Completed development evaluation runner, versioned SIMULATED corpus and recorded baseline/current reports in docs/evaluation. Found and fixed unsupported hash-fallback results using a conservative lexical relevance gate; retrieval version is time-aware-v2 with separate cache identity. Ten affected RAG tests pass. This closes the evaluation harness and fallback-abstention task, not representative semantic/model/store evaluation. Larger independently labelled evidence, learned embeddings, durable ingestion and immutable revision storage remain pending.
