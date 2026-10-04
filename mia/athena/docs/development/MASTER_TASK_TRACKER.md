# Athena — Master Task Tracker

> Living source of truth for Athena's 12–18 month commercial-product roadmap.
> Complete phases in order unless a dependency or production incident is explicitly
> recorded. Every phase must leave the application working.
>
> Read [Master Development Prompt](../../.github/copilot-instructions.md) and
> [Master Engineering Spec](./MASTER_ENGINEERING_SPEC.md) before starting work.

Legend: `[x]` done · `[~]` in progress · `[ ]` not started · `[>]` deferred

## Delivery rules

1. Build the platform first, intelligence second, and optimization third.
2. Extend working architecture; do not perform phase-wide rewrites.
3. Complete the next unchecked item in the earliest active phase.
4. A phase closes only when its exit criteria and cross-cutting quality gates pass.
5. Local-only AI, deterministic financial math, explainability, and human approval are
   permanent invariants.

---

## Phase 0 — Foundation & Audit `[x] COMPLETE`

**Goal:** establish an evidence-backed baseline before further structural change.

- [x] Repository and folder audit
- [x] Runtime dependency and layering map
- [x] Architecture review and technical-debt register
- [x] Security audit
- [x] Performance and resource-utilization audit
- [x] AI/model/runtime audit
- [x] Production-readiness score with measurable rubric
- [x] Gap analysis mapped to Phases 1–19
- [x] Publish consolidated audit outputs under `docs/development/`

**Exit:** audit, gap analysis, debt register, roadmap mapping, and readiness score exist;
no runtime behavior changed by audit work.

---

## Phase 1 — Architecture Refactoring `[ ]`

**Goal:** create clear, typed boundaries without replacing working functionality.

- [ ] Enforce Controller → Service → DTO boundaries
- [ ] Split remaining god controllers by domain
- [ ] Define domain and repository interfaces where persistence needs substitution
- [ ] Consolidate shared libraries without cross-module service imports
- [ ] Establish dependency-injection composition at application startup
- [ ] Centralize typed configuration and environment validation
- [ ] Detect and remove circular dependencies
- [ ] Add architecture-boundary tests

**Exit:** module boundaries are explicit, imports are acyclic, configuration is typed,
and existing API contracts remain compatible.

---

## Phase 2 — Core Infrastructure `[ ]`

**Goal:** provide reusable production services behind interfaces.

- [ ] Structured configuration and environment profiles
- [ ] Structured logging and correlation IDs
- [ ] Cache abstraction; benchmark in-process cache versus Redis
- [ ] Persistence abstraction and SQLite-to-PostgreSQL migration decision
- [ ] Queue and worker framework with idempotency
- [ ] Scheduler ownership, locking, and missed-job recovery
- [ ] Health, readiness, and dependency checks
- [ ] Metrics and OpenTelemetry foundations
- [ ] Docker development and deployment baseline

**Exit:** infrastructure is reusable, observable, replaceable, and tested. Redis and
PostgreSQL are adopted only if benchmarks and operational requirements justify them.

---

## Phase 3 — Market Data Platform `[~] IN PROGRESS`

**Goal:** produce reliable, normalized, auditable market data.

- [x] Unified market-data service boundary
- [x] Canonical symbol and instrument identity
- [x] Yahoo Finance guarded access
- [x] Corporate-action normalization and split/bonus/dividend rebasing
- [x] Configurable five-year candle bootstrap and automatic short-cache backfill
- [x] Historical candle integrity: gaps, staleness, deduplication, ordering
- [ ] NSE and BSE source validation
- [ ] Kite source validation and read-only boundary
- [ ] Source rate limits, bounded retries, timeouts, and circuit breakers
- [ ] Cross-source normalization and reconciliation
- [ ] Delisting and symbol-change handling
- [ ] Market calendar and holiday service
- [ ] Per-symbol and per-source data-quality confidence
- [>] Alpha Vantage, Finnhub, and Polygon adapters pending licensing/need review

**Exit:** every symbol resolves consistently; candles and actions are validated; source
quality and provenance are visible.

---

## Phase 4 — Technical Analysis Engine `[ ]`

- [ ] Validate SMA, EMA, MACD, RSI, ADX, ATR, VWAP, Supertrend, Ichimoku, and OBV
- [ ] Volume, momentum, support/resistance, breakout, and candlestick engines
- [ ] Multi-timeframe analysis with aligned market calendars
- [ ] Deterministic signal aggregation and confidence grading
- [ ] Golden-fixture comparison and numerical regression tests

**Exit:** indicators are deterministic, benchmarked against trusted fixtures, and signals
include evidence, confidence, and invalidation conditions.

---

## Phase 5 — Fundamental Analysis Engine `[ ]`

- [ ] Normalize income statement, balance sheet, and cash-flow data
- [ ] ROE, ROCE, P/E, P/B, leverage, growth, and quality metrics
- [ ] Deterministic valuation and DCF scenarios
- [ ] Promoter and institutional holding history
- [ ] Fundamental quality score with missing-data treatment
- [ ] Source provenance and freshness

**Exit:** auditable fundamentals and valuation scenarios feed a deterministic company score.

---

## Phase 6 — News Intelligence Platform `[ ]`

- [ ] Source health and schema validation
- [ ] RSS/API ingestion with guarded IO
- [ ] Cleaning and topic-aware deduplication
- [ ] Entity extraction and canonical ticker mapping
- [ ] Local FinBERT sentiment benchmark and integration
- [ ] Importance, freshness, and source-reliability scoring
- [ ] Evidence-preserving local summarization

**Exit:** news is deduplicated, attributable, ticker-linked, scored, and usable offline from
the latest valid snapshot.

---

## Phase 7 — RAG Platform `[ ]`

- [ ] Document ingestion and versioned source registry
- [ ] Annual, quarterly, presentation, transcript, news, and exchange-filing adapters
- [ ] Structure-aware chunking with metadata and lineage
- [ ] Benchmark local embedding candidates, including BGE-M3
- [ ] Hybrid vector + BM25 retrieval
- [ ] Benchmark Qdrant against the simplest viable local store
- [ ] Local reranker benchmark, including BGE reranker
- [ ] Portfolio-aware retrieval and caching
- [ ] Citation engine with source-span verification
- [ ] Retrieval quality evaluation set

**Exit:** retrieval is measurable, cited, versioned, portfolio-aware, and fully local.

---

## Phase 8 — AI Recommendation Engine `[ ]`

- [ ] Versioned prompt and structured-output registry
- [ ] Local model router and capability-based task dispatch
- [ ] Benchmark Qwen 3 Instruct, DeepSeek R1 Distill, and suitable Llama Instruct models
- [ ] Benchmark Ollama and vLLM on the target GPU before production runtime selection
- [ ] Portfolio-context and evidence aggregation
- [ ] Deterministic confidence calibration
- [ ] BUY/ADD/HOLD/TRIM/EXIT/ROTATE/KEEP-CASH recommendation contract
- [ ] Entry, target, stop/invalidation, risk, and opportunity-cost fields
- [ ] Supporting and contradicting evidence
- [ ] Hallucination and deterministic-disagreement guardrails

**Exit:** every recommendation is local, explainable, validated, confidence-scored, and
advisory only. Cloud LLMs and automatic order execution remain prohibited.

---

## Phase 9 — Portfolio Intelligence `[ ]`

- [x] Position intelligence baseline exists; contract verification remains
- [x] Portfolio Run Insights reuses position intelligence and measured market/sector/news/strategy evidence
- [ ] Portfolio, watchlist, and transaction domain model
- [ ] Performance, P&L, sector exposure, and concentration analytics
- [ ] Correlation, drawdown, and diversification analysis
- [ ] Position sizing and capital-allocation engine
- [ ] Rebalancing, tax-aware, and cash-deployment suggestions
- [ ] Opportunity-cost and rotation engine

**Exit:** Athena recommends the best portfolio-level use of capital for the specific user.

---

## Phase 10 — Backtesting Engine `[ ]`

- [ ] Point-in-time historical replay without look-ahead bias
- [ ] Signal and strategy comparison
- [ ] Corporate-action and transaction-cost modeling
- [ ] Drawdown, Sharpe, Sortino, profit factor, and win rate
- [ ] Reproducible fixtures and benchmark reports

**Exit:** results are reproducible, bias-controlled, and traceable to data versions.

---

## Phase 11 — Alerting & Automation `[ ]`

- [ ] Idempotent rule engine and alert lifecycle
- [x] Dashboard and Alerts resolve one current alert state; alert-to-Tickers navigation preserves symbol focus
- [ ] Price, news, signal, portfolio, and risk alerts
- [ ] In-app and email delivery
- [>] Push, Telegram, and Discord pending product/privacy review
- [ ] Delivery retries, deduplication, throttling, and audit history

**Exit:** alerts are reliable and explainable; no alert can execute an order.

---

## Phase 12 — Evaluation Framework `[ ]`

- [ ] Persist recommendations, evidence, model/prompt/data versions, and timestamps
- [ ] Link predictions to realized outcomes
- [ ] Precision, recall, false-positive, and false-negative analysis
- [ ] Return, drawdown, Sharpe, and calibration metrics
- [ ] Cohort and market-regime evaluation
- [ ] Continuous-improvement workflow with human approval
- [ ] AI quality dashboard

**Exit:** recommendation quality is measurable over time and regressions are visible.

---

## Phase 13 — Performance Optimization `[ ]`

- [ ] Establish latency, throughput, memory, CPU, and GPU baselines
- [x] CUDA detection and per-inference GPU telemetry baseline
- [x] Resident Ollama model configuration baseline
- [ ] Benchmark the strongest practical AWQ/GPTQ reasoning models on RTX 5070 Ti
- [ ] Batch embeddings, reranking, sentiment, and LLM requests
- [ ] Worker-pool and multi-process benchmark
- [ ] Streaming and cache optimization
- [ ] VRAM residency and model-loading strategy
- [ ] Evaluate concurrent residency for reasoning, BGE-M3, BGE reranker, and FinBERT
- [ ] Verify thermal, power, and latency behavior under sustained laptop workloads
- [ ] Optional NPU capability probe; never a required dependency

**Exit:** quality-first service-level objectives are met on the target workstation with
measured GPU utilization and no correctness regression.

---

## Phase 14 — Security Hardening `[ ]`

- [ ] OWASP API and web review
- [ ] Secret inventory, rotation, and leak scanning
- [ ] Authentication/authorization threat model; JWT only if appropriate
- [ ] Input/output validation and rate limiting
- [ ] Dependency and container scanning
- [ ] Encryption at rest/in transit where required
- [ ] Broker read-only and human-approval invariants tested

**Exit:** documented threat model and security audit have no unresolved critical findings.

---

## Phase 15 — Observability `[ ]`

- [ ] OpenTelemetry traces across client, API, workers, and AI
- [ ] Prometheus-compatible application metrics
- [ ] Grafana or equivalent local dashboards
- [x] Basic AI/GPU inference telemetry
- [x] Dedicated AI platform page owns model/runtime policy and live GPU diagnostics
- [ ] Model, retrieval, worker, queue, and dependency metrics
- [ ] Actionable alerts and runbooks

**Exit:** failures and performance regressions can be diagnosed end-to-end.

---

## Phase 16 — Testing `[ ]`

- [ ] Unit and contract coverage for deterministic engines
- [ ] Integration tests for storage, queues, retrieval, and guarded external IO
- [ ] Playwright critical-user-journey tests
- [ ] Performance, load, stress, and soak tests
- [ ] AI and retrieval evaluation regression suites
- [ ] Meaningful coverage reaches 95% without test-only implementation distortion

**Exit:** CI is stable, critical journeys pass, and meaningful coverage is at least 95%.

---

## Phase 17 — Production Readiness `[ ]`

- [ ] Production Docker images and Compose topology
- [ ] CI/CD with gated releases and rollback
- [ ] Backups, restore tests, and disaster recovery
- [ ] Feature flags and safe migrations
- [ ] Deployment, operations, and incident-response guides
- [ ] Portability validation without weakening local-first defaults

**Exit:** a versioned release can be deployed, rolled back, restored, and operated.

---

## Phase 18 — Advanced AI Features `[ ]`

- [ ] Multi-stage and multi-agent workflows with bounded responsibilities
- [ ] Self-evaluation against deterministic evidence
- [ ] Prompt optimization using measured evaluation sets
- [ ] Strategy plugin contract and sandboxing
- [ ] Local AI memory with retention controls
- [ ] Continuous learning from scored outcomes with human approval
- [>] DSPy and knowledge graph pending demonstrated evaluation benefit

**Exit:** advanced features improve measured decision quality without reducing safety,
explainability, or determinism.

---

## Phase 19 — Commercial Release `[ ]`

- [ ] Architecture diagrams and complete API documentation
- [ ] SDK decision and implementation if externally required
- [ ] Deployment, operations, monitoring, and troubleshooting guides
- [ ] Performance benchmarks and security report
- [ ] Privacy, licensing, and third-party data review
- [ ] Release notes, migration guide, support policy, and semantic versioning
- [ ] Version 1.0 release candidate and acceptance review

**Exit:** all final acceptance criteria pass and Athena 1.0 is supportable as a commercial
local-first product.

---

## Cross-cutting phase gates

- **Code:** SOLID/DRY/KISS, strict typing, cohesive modules, no duplicated authority.
- **Reliability:** idempotency, bounded retries with backoff, timeouts, cancellation,
  circuit breakers where useful, and explicit graceful degradation.
- **AI:** local-only, evidence-backed, versioned, cited, calibrated, and validated.
- **Performance:** benchmark before optimizing; CUDA-first for suitable AI workloads,
  never GPU work merely to keep hardware busy.
- **Testing:** every behavior change has the smallest sufficient automated test.
- **Documentation:** update architecture, contracts, schema, workflows, deployment
  guidance, and decision log when affected.

## Final acceptance criteria

- [ ] Production-ready architecture with enforceable module boundaries
- [ ] Explainable recommendations backed by retrievable, cited evidence
- [ ] High-quality market, technical, fundamental, and news intelligence
- [ ] Reliable hybrid RAG with measured retrieval quality
- [ ] Continuous outcome and recommendation evaluation
- [ ] Comprehensive observability and actionable operations guidance
- [ ] At least 95% meaningful automated coverage
- [ ] Local-first workstation optimization with documented deployment portability
- [ ] No automatic order execution and no cloud AI dependency

## Architectural Decision Log

| ID | Date | Decision | Rationale |
| --- | --- | --- | --- |
| ADR-000 | 2026-07-06 | Adopt repository-centric, spec-driven workflow | Preserves continuity across sessions |
| ADR-001 | 2026-07-06 | Introduce unified `market_data` service | Removes duplicate source and symbol logic |
| ADR-002 | 2026-07-06 | AI is local and CUDA-accelerated when available; deterministic CPU/offline fallback; no cloud LLM | Privacy, cost, resilience, and offline-first requirements |
| ADR-003 | 2026-07-06 | Report local AI execution and GPU capabilities through `/ai/llm-status` | One observable runtime-status surface |
| ADR-004 | 2026-07-06 | Centralize yfinance and instrument identity in `services/market_data/` | Establishes one market-data authority |
| ADR-005 | 2026-07-06 | Keep Ollama resident and record per-inference GPU telemetry | Avoids cold loads and makes utilization measurable |
| ADR-006 | 2026-07-06 | Add `/ai/gpu-stats` and surface telemetry in portfolio analysis | Makes GPU execution visible without requiring a GPU |
| ADR-007 | 2026-07-06 | Show GPU performance in portfolio and stock-analysis UX | Users can verify local inference behavior |
| ADR-008 | 2026-08-01 | Rebase full Yahoo history after newly observed corporate actions | Prevents mixed adjustment bases and false signals |
| ADR-009 | 2026-08-01 | Adopt the 20-phase commercial roadmap and platform-first sequencing | Gives Athena measurable 12–18 month delivery gates while preserving completed work |
| ADR-010 | 2026-08-01 | Treat PostgreSQL, Redis, Qdrant, vLLM, and auxiliary models as benchmarked phase decisions, not immediate replacements | Avoids speculative infrastructure and protects the working local architecture |
| ADR-011 | 2026-08-01 | Adopt quality-first, CUDA-preferred capability routing on RTX 5070 Ti; use specialist models and VRAM-aware residency | Maximizes local decision quality without selecting models by size alone or wasting compute merely to show utilization |
| ADR-012 | 2026-08-01 | Consolidate model, accelerator, runtime, and inference telemetry into the `/ai` client page | Gives operational AI information one discoverable owner and removes duplicated diagnostics from portfolio, stock, and news views |
| ADR-013 | 2026-08-01 | Grade actionable signal confidence relative to calibrated signal thresholds; do not reject an otherwise qualifying signal solely because its prior signal is unchanged | Keeps the deterministic confidence scale compatible with the alert gate while database deduplication prevents repeated same-day alerts |
| ADR-014 | 2026-08-01 | Version persisted ticker-scan checkpoints and restart scans created by an incompatible scoring algorithm | Prevents a resumed scan from mixing stale and current scoring results |
| ADR-015 | 2026-08-01 | Persist and publish qualifying ticker alerts as symbols finish scanning, subject to the existing deduplication and per-scan cap | Makes the SSE alert stream genuinely incremental instead of withholding all alerts until a full-market scan completes |
| ADR-016 | 2026-08-01 | Triage the Alerts page into deterministic Investigate, Wait, and Skip views; derive signal filters from the selected view | Directs users toward research priorities without misrepresenting a technical trigger as a trade recommendation or showing irrelevant filters |
| ADR-017 | 2026-08-01 | Enrich REST/SSE alert contracts from persisted ticker snapshots and let entry cards opt into tracked exit monitoring | Gives cards decision-relevant context without per-card market calls and closes the BUY-to-SELL lifecycle while suppressing irrelevant market-wide exit noise |
| ADR-018 | 2026-08-01 | Block immediate entry signals on ≥5% adverse daily moves or multiple fresh SELL crossovers; downgrade entries with adverse/misaligned momentum to confirmation watches | Prevents slow bullish indicators or oversold scoring from presenting a falling stock as an immediate BUY |
| ADR-019 | 2026-08-02 | Add a technical-only decision envelope and invalidate alert presentation against the latest scanner state | Provides deterministic risk/levels/plans now, labels missing evidence honestly, and prevents immutable historical triggers from masquerading as current recommendations |
| ADR-020 | 2026-08-02 | Separate technical-trigger confidence from evidence-layer readiness and calculate position size only from explicit user capital and loss-budget inputs | Makes score attribution auditable, avoids presenting missing layers as product errors, and keeps sizing deterministic, personalized, capital-capped, and advisory |
| ADR-021 | 2026-08-02 | Surface the existing deterministic position-intelligence engine on Holdings and scope its confidence to available evidence | Converts sparse broker rows into personalized ADD/HOLD/TRIM/EXIT/ROTATE decisions while keeping missing market, sector, news, and historical validation explicit and suppressing add/target framing for exit decisions |
| ADR-022 | 2026-08-02 | Canonicalize Yahoo suffix candidates by instrument identity and exchange before candle or fundamentals lookup | Prevents numeric BSE security codes from being probed as NSE tickers, eliminates false delisting noise, and keeps explicit exchange routing deterministic |
| ADR-023 | 2026-08-02 | Permit stale candle fallback for at most seven calendar days and withhold older data from current analysis | Preserves offline usability through short outages and market closures without generating decisions from materially outdated prices |
| ADR-024 | 2026-08-02 | Resolve alert presentation from one shared current-state classifier and reuse position intelligence for Portfolio Run Insights | Prevents Dashboard from promoting invalidated historical alerts and ensures Portfolio, Holdings, and deep dives derive actions from the same deterministic evidence engine and actual position context |
| ADR-025 | 2026-08-02 | Use short WAL-backed scanner transactions, five-year versioned candle backfill, and evidence promotion only from measured local sources | Prevents long scanner work from locking unrelated writes, restores full available chart history, and fills readiness layers without fabricating market, sector, news, probability, or backtest claims |
| ADR-026 | 2026-08-02 | Require every successful candle refresh path to return the merged series and expose only stable analysis error codes to clients | Prevents intermittent null candle results after complete backfills while preserving full tracebacks in backend logs instead of leaking internal Python errors into alert UX |
| ADR-027 | 2026-08-02 | Pass live quantity, cost basis, price, and portfolio weight into Holdings analysis and render cards from portfolio-wide Position Intelligence | Eliminates missing position context and repeated placeholder trend/confidence labels while keeping every card aligned with the same deterministic ADD/HOLD/TRIM/EXIT decision engine |
| ADR-028 | 2026-08-02 | Calibrate trigger confidence by corroboration strength, derive peers strictly from industry benchmarks, and surface one singular portfolio action in decision UX | Reduces false high-conviction technical SELL/BUY labels, prevents portfolio holdings from polluting sector-relative evidence, and removes conflicting multi-action cognitive overload from the same screen |
| ADR-029 | 2026-08-02 | Replace recommendation confidence with a weighted multi-factor model and expand evidence coverage to news/corporate events, ownership, governance, management commentary, analyst coverage, and RSI daily/weekly contexts | Keeps confidence deterministic and auditable across layers, prevents single-factor dominance, and exposes evidence provenance/completeness directly in backend contracts and UI panels |
| ADR-030 | 2026-08-02 | Unify holdings modal decision data with the same technical snapshot source and reclassify broken resistance levels before publication | Eliminates cross-panel RSI/ATR/level drift caused by mixed analysis pipelines and prevents stale below-price resistance levels from being presented as active overhead resistance |
| ADR-031 | 2026-08-02 | Make Data Explorer API fan-out routes fail-soft with deterministic 200 fallbacks and surface extended strategy validation metrics (profit factor, expectancy, max drawdown, Sharpe) in Holdings scorecards | Prevents noisy frontend fetch-failure banners during expected local-offline conditions and advances historical validation visibility without blocking core decision workflows |
| ADR-032 | 2026-08-02 | Add lock-tolerant RAG repository bootstrap/read paths with short DB timeouts and deterministic empty-state fallbacks | Prevents 30s `/knowledge/*` hangs and traceback noise during SQLite write contention while preserving local-first read availability semantics |
| ADR-033 | 2026-08-02 | Propagate unified tracing headers across client, Next proxies, and backend request middleware; ensure refresh events carry snapshot payloads and holdings/analysis proxies degrade to stable 200 payloads | Enables page/action-level root-cause tracing, prevents RAG refreshes from indexing empty snapshots, and avoids Holdings pending/error churn during transient upstream failures |
| ADR-034 | 2026-08-04 | Treat active holding context as an explicit backend signal and make shared stock modals render all research sections in one scrollable flow with tabs as jump navigation | Prevents non-held tickers from showing held-only wording, filters zero-quantity snapshot rows out of portfolio context, and keeps Decision/Position/Chart/Indicators/Strategies/Fundamentals/Peers accessible without tab switching across all modal entry points |
| ADR-035 | 2026-08-04 | Gate entry alerts on deterministic entry quality and publish live alert recency from current scanner state instead of first historical trigger time | Prevents low-upside/late-chase BUY alerts from remaining actionable after the easy move is gone, and stops the Alerts feed from showing every still-valid signal as stale simply because its first trigger was hours earlier |
| ADR-036 | 2026-08-04 | Introduce company-research ingestion + scoring APIs with local citation-backed RAG retrieval and structured-vs-unstructured storage split | Establishes a production-safe Phase-1/2/3 research backbone: official filing/report text is indexed with lineage and citations, fundamentals stay deterministic in structured snapshots, and company Q&A/timeline surfaces evidence without cloud AI dependency |
| ADR-037 | 2026-08-04 | Preserve last good news/settings payloads during transient backend/network faults, add explicit knowledge sync route, and apply backtest-support gating metadata to ticker alerts | Prevents UI blanking/flicker from short outages, makes chat knowledge sync deterministic (`/knowledge/sync` path instead of news refresh side-effects), and ensures actionable alerts carry historical support context before surfacing |
| ADR-038 | 2026-08-04 | Enforce accuracy-first local model routing with `maximum_accuracy`/`qwen3:14b` defaults and remove legacy `athena-local-*` frontend defaults from live AI/news paths | Keeps decision-critical reasoning on the strongest practical installed local model instead of silently downgrading to lighter aliases and makes runtime selection visible/auditable in telemetry |
| ADR-039 | 2026-08-04 | Add continuous background News→EventBus→RAG ingestion scheduler and expose scheduler/RAG health in AI telemetry | Keeps market knowledge flowing into local retrieval without manual refresh dependence and replaces static AI-page claims with live ingestion/index state |
| ADR-040 | 2026-08-05 | Add deterministic candle integrity validator with quality score, gap detection, OHLCV sanity, and staleness check; expose via GET /zerodha/candles/integrity | Closes Phase 3 candle-integrity item and provides a measurable per-symbol data quality signal without adding a market calendar dependency |

## Assumptions

- The project virtual environment is `app/ai/.venv`; on Windows it currently contains a
  Linux layout and tests run through WSL.
- Ollama is optional at runtime; AI paths degrade explicitly when it is offline.
- Kite credentials may be absent; valid local snapshots remain supported.
- The RTX 5070 Ti is the primary AI accelerator; the NPU is optional and non-essential.

## Known issues

- `test_market_persistence.py::test_refresh_persists_to_db_and_metrics_report_size`
  has a pre-existing isolated fixture failure.
- `test_zerodha_endpoints.py::test_zerodha_holdings_snapshot_fallback` may make a live
  Kite call when credentials exist, overriding its intended test isolation.
