# Phase 0 — Gap Analysis

Date: 2026-08-05

Maps every confirmed finding from the Phase 0 audit set to the roadmap phase that
closes it. Findings come from the four audit documents:
`PHASE_0_ARCHITECTURE_AUDIT.md`, `PHASE_0_SECURITY_AUDIT.md`,
`PHASE_0_PERFORMANCE_AUDIT.md`, `PHASE_0_AI_MODEL_RUNTIME_AUDIT.md`, and the
`PHASE_0_PRODUCTION_READINESS_SCORE.md`.

---

## Architecture gaps

| Finding | Severity | Phase | Deliverable |
|---|---|---|---|
| `ticker_intelligence_service.py` is a ~3 300-line god module | High | Phase 1 | Split by domain: scan orchestration, universe management, alert lifecycle, snapshot persistence |
| Controllers contain inline SQL (e.g., `api/wealth_routes.py`) | Medium | Phase 1 | Enforce Controller → Service → DTO boundary; push SQL into services |
| Raw `sqlite3.connect` bypasses shared `connect_db` wrapper | Medium | Phase 2 | Repository abstraction; single connection factory with WAL/busy_timeout guard |
| No dependency injection; module-level singletons block isolation | Medium | Phase 1 | Composition root at app startup; inject DB path and config objects |
| Circular import risk in `holding_analysis_service` → `market_data_service` → `technical_decision_service` | Medium | Phase 1 | Explicit dependency graph; introduce interface/abstract layer to break the cycle |
| Cross-module private symbol imports (`finance_service` imports `market_feed._connect_db`) | Low | Phase 1 | Expose public API surfaces; remove private-symbol references across module boundaries |
| No repository interface for SQLite persistence | Medium | Phase 2 | Define abstract storage interfaces; implement SQLite adapters; PostgreSQL remains an ADR-010 deferred decision |

---

## Market data / Phase 3 gaps

| Finding | Severity | Phase | Deliverable |
|---|---|---|---|
| No candle integrity check: gaps, duplicates, ordering | High | Phase 3 | Historical candle integrity validator with gap detection and deduplication |
| NSE and BSE source validation absent | High | Phase 3 | Source validation layer: schema, timestamp, OHLCV sanity checks |
| Kite source read-only boundary not tested | Medium | Phase 3 | Kite boundary tests verifying no write operations reachable via API |
| No circuit breaker for yfinance rate limiting | High | Phase 3 | Source circuit breaker with bounded retries and global RL pause |
| No cross-source reconciliation | Medium | Phase 3 | Normalization layer compares yfinance vs Kite prices; surfaces discrepancies |
| No delisting and symbol-change handling | Medium | Phase 3 | Symbol lifecycle events from NSE/BSE bulletin feeds |
| No market calendar / holiday service | Medium | Phase 3 | Deterministic holiday calendar for India; gated to prevent analysis on non-trading days |
| Per-symbol data-quality score absent | Low | Phase 3 | Attach quality confidence to each symbol's candle series |

---

## Technical analysis gaps

| Finding | Severity | Phase | Deliverable |
|---|---|---|---|
| Indicator implementations not validated against trusted fixtures | High | Phase 4 | Golden-fixture regression tests for SMA, EMA, MACD, RSI, ATR, Supertrend |
| No multi-timeframe analysis | Medium | Phase 4 | Weekly and monthly timeframe computation and cross-timeframe signal aggregation |
| Signal confidence not calibrated against historical outcomes | High | Phase 8 / Phase 12 | Outcome tracking; calibration feedback loop |
| Strategy backtest engine lacks point-in-time replay | High | Phase 10 | Look-ahead-bias-free backtest with corporate-action adjustment |

---

## Fundamental analysis gaps

| Finding | Severity | Phase | Deliverable |
|---|---|---|---|
| Fundamentals sourced from best-effort yfinance `.info` only | High | Phase 5 | Structured fundamental pipeline from official NSE/BSE filings |
| Promoter and institutional holding history absent | High | Phase 5 | Promoter/FII/DII historical series from quarterly disclosures |
| `research_fundamental_snapshots` table mostly empty for live stocks | High | Phase 5 | Automated fundamental ingestion from NSE XML feeds and annual reports |
| No DCF or valuation scenario engine | Medium | Phase 5 | Deterministic valuation scenarios (base/bear/bull) from fundamental inputs |
| `_FUND_CACHE` process-lifetime, no eviction | Medium | Phase 5 / Phase 13 | TTL-bounded LRU cache for yfinance fundamentals |

---

## News intelligence gaps

| Finding | Severity | Phase | Deliverable |
|---|---|---|---|
| No entity extraction or canonical ticker mapping | High | Phase 6 | NER pipeline linking news items to canonical symbols |
| No deduplication beyond basic hash matching | Medium | Phase 6 | Topic-aware semantic deduplication |
| Source health and schema validation absent | Medium | Phase 6 | Per-source health monitor; reject malformed feeds |
| No FinBERT or specialist financial sentiment model | Medium | Phase 6 | Local FinBERT benchmark; integrate if quality exceeds current heuristic |

---

## RAG platform gaps

| Finding | Severity | Phase | Deliverable |
|---|---|---|---|
| FTS5 BM25 only; no vector/hybrid retrieval | High | Phase 7 | Benchmark BGE-M3 embeddings; implement hybrid BM25 + vector search |
| No citation engine linking retrieved passages to source spans | High | Phase 7 | Citation metadata attached to every retrieved chunk |
| No reranker | Medium | Phase 7 | Benchmark BGE reranker; integrate if retrieval quality improves |
| No retrieval quality evaluation set | High | Phase 7 | Labeled Q&A evaluation set for Indian equities; measure MRR and recall |
| Qdrant evaluation deferred | Low | Phase 7 | Benchmark Qdrant vs. local FTS5+SQLite on evaluation set |
| RAG read-path can block on schema bootstrap writes | Medium | Phase 2 / Phase 7 | Lock-tolerant read with short-timeout fallback (partially addressed: `rag_repository` 3 s timeout) |

---

## AI recommendation engine gaps

| Finding | Severity | Phase | Deliverable |
|---|---|---|---|
| No versioned prompt registry | High | Phase 8 | Prompt versioning with hash + date; A/B comparison infrastructure |
| No local model benchmark | High | Phase 8 | Benchmarks for Qwen 3 Instruct, DeepSeek R1 Distill, and Llama Instruct on RTX 5070 Ti |
| Recommendation contract not fully typed at output | Medium | Phase 8 | Typed DTO for BUY/ADD/HOLD/TRIM/EXIT/ROTATE/KEEP-CASH with evidence + confidence + invalidation |
| No hallucination guardrail | High | Phase 8 | Cross-check AI narrative against deterministic outputs; reject claims that contradict measured data |
| vLLM benchmark not performed | Low | Phase 8 | Benchmark Ollama vs. vLLM on RTX 5070 Ti for throughput and latency |
| `finance_allocation_explain` calls all failing (Ollama offline) | Medium | Phase 2 / Phase 13 | Availability probe before inference call; clearer offline fallback in skill layer |

---

## Portfolio intelligence gaps

| Finding | Severity | Phase | Deliverable |
|---|---|---|---|
| No transaction domain model | High | Phase 9 | Typed transaction ledger with buy/sell/dividend/split events |
| No tax-aware rebalancing | Medium | Phase 9 | Capital-gains tax modeling in rotation suggestions |
| No opportunity-cost engine | Medium | Phase 9 | Compute expected value of cash vs. deployment alternatives |
| No correlation or drawdown analysis | Medium | Phase 9 | Portfolio-level correlation matrix and drawdown surface |

---

## Security gaps

| Finding | Severity | Phase | Deliverable |
|---|---|---|---|
| No authentication or authorization on FastAPI backend | Critical | Phase 14 | Local auth token or API-key middleware; `/tickers/reset` and data-mutation routes must be gated |
| Kite `access_token` persisted plaintext | High | Phase 14 | Encrypted credential store or OS keychain integration |
| No rate limiting on public API routes | High | Phase 14 | Per-IP rate limiting middleware on all inference and data-write routes |
| No input length validation on freeform text | Medium | Phase 14 | Max-length guards on all `/chat`, `/knowledge/search`, and `/ai/*` text inputs |
| Dependency and container scanning absent | Medium | Phase 14 | `pip-audit` in CI; container image scanning if Docker is adopted |

---

## Performance gaps

| Finding | Severity | Phase | Deliverable |
|---|---|---|---|
| Ticker scan GIL starvation (P-01) | High | Phase 13 | Move scan to subprocess or reduce to cooperative async batches |
| Scanner starts eagerly at boot (P-02) | Medium | Phase 2 | Defer scanner to first request or explicit health-state transition |
| Signal calibration 30 s connection on cache miss (P-03) | Low | Phase 2 | Short-timeout read-only fallback; return cached defaults on miss |
| `_FUND_CACHE` unbounded growth (P-04) | Medium | Phase 13 | Bounded LRU cache with 15–30 min TTL |
| News scheduler spawns new executor each cycle (P-05) | Low | Phase 6 | Persistent thread pool; partial-fetch errors surfaced in telemetry |
| No VRAM residency measurement (AI audit) | Medium | Phase 13 | Ollama keep\_alive tuning; measure cold-load latency impact |

---

## Observability gaps

| Finding | Severity | Phase | Deliverable |
|---|---|---|---|
| No OpenTelemetry traces | High | Phase 15 | Trace context propagation from client → Next.js → FastAPI → SQLite |
| No Prometheus-compatible metrics | High | Phase 15 | `/metrics` endpoint; latency histograms for all service calls |
| No alerting or anomaly detection | Medium | Phase 15 | Thresholded alerts for scan failure rate, DB queue depth, and inference error rate |
| Log output to stdout only | Low | Phase 15 | Structured log aggregation (stdout JSON is acceptable for Phase 15 baseline) |

---

## Testability gaps

| Finding | Severity | Phase | Deliverable |
|---|---|---|---|
| Coverage unknown; no report in CI | High | Phase 16 | Coverage gated at ≥ 80 % meaningful (Phase 16 target: 95 %) |
| No Playwright E2E tests | High | Phase 16 | Critical-user-journey tests: ticker scan, alert dismiss, holdings analysis, knowledge search |
| No performance regression tests | High | Phase 16 | Latency benchmarks for ticker analysis, news refresh, and RAG search; CI gate |
| No AI evaluation regression suite | High | Phase 16 | Labeled recommendation evaluation set; precision and recall tracked per release |
| Module-level singletons block test isolation | Medium | Phase 1 | Dependency injection refactor removes process-lifetime state from modules |

---

## Production readiness gaps

| Finding | Severity | Phase | Deliverable |
|---|---|---|---|
| No tested Docker Compose topology | High | Phase 17 | Multi-service Compose stack: backend, Next.js client, Ollama |
| No CI/CD pipeline | High | Phase 17 | GitHub Actions: lint, test, build, release gate |
| No backup or restore procedure | High | Phase 17 | SQLite `.backup()` API; documented restore test |
| No crash-recovery / health-check endpoint | High | Phase 17 | `/health` and `/ready` endpoints for process supervisors |
| No runbook or incident-response docs | High | Phase 19 | Deployment and operations guide |
| No rollback strategy for schema migrations | Medium | Phase 17 | Versioned migration files with down-migration scripts |
| No feature flags | Low | Phase 17 | Environment-variable feature flags for incremental rollout |

---

## Summary by phase

| Phase | Gap count | Key theme |
|---|---|---|
| Phase 1 | 6 | Architecture boundaries and dependency injection |
| Phase 2 | 5 | Infrastructure: connection pooling, configuration, scheduler deferred start |
| Phase 3 | 8 | Market data integrity, source validation, circuit breakers |
| Phase 4 | 4 | Technical analysis fixture validation and multi-timeframe |
| Phase 5 | 5 | Fundamental data pipeline from official sources |
| Phase 6 | 5 | News NER, deduplication, source health, FinBERT |
| Phase 7 | 6 | Hybrid RAG, citation engine, reranker, evaluation set |
| Phase 8 | 6 | Prompt versioning, model benchmarks, hallucination guardrails |
| Phase 9 | 4 | Transaction model, tax-aware rebalancing, opportunity cost |
| Phase 10 | 1 | Point-in-time backtest replay |
| Phase 12 | 1 | Outcome calibration feedback loop |
| Phase 13 | 5 | Performance: scan isolation, cache TTL, VRAM residency |
| Phase 14 | 5 | Security: auth, credential encryption, rate limiting |
| Phase 15 | 4 | OpenTelemetry, Prometheus metrics, alerting |
| Phase 16 | 5 | E2E tests, coverage gate, performance regression, AI eval |
| Phase 17 | 6 | Docker, CI/CD, backup, health checks, runbooks |
| Phase 19 | 1 | Operations guide |
