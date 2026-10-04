# Phase 0 — Production-Readiness Score

Date: 2026-08-05 · Method: evidence-backed static analysis of working tree

Scores use the 0–10 scale from the Athena Master Development Prompt §13.
Each score reflects only observable evidence; no speculation or aspirational credit.

---

## Dimension scores

### 1. Architecture — 5 / 10

**Rationale:**  
The declared layering (Controller → Service → DTO) is consistently documented and
broadly followed. The event bus provides cross-module decoupling. However, several
significant violations exist in the current tree:

- `ticker_intelligence_service.py` is a ~3 300-line god module combining universe
  management, scan orchestration, alert lifecycle, snapshot persistence, and
  background scheduling. All other modules import from it.
- Some controllers contain SQL queries (e.g., `api/wealth_routes.py` runs DDL
  inline). Direct `sqlite3.connect` bypasses the shared `connect_db` abstraction
  in `platform_service.py`.
- No repository interface or dependency injection framework: services instantiate
  their own DB connections, making substitution and isolated testing difficult.
- Circular import risk: `holding_analysis_service` calls `market_data_service`
  which calls `technical_decision_service`; `ticker_intelligence_service` imports
  from `holding_analysis_service`. The chain is unidirectional but fragile.

**Evidence:** Code-observed. Confirmed.

---

### 2. Code quality — 5 / 10

**Rationale:**  
Services follow consistent naming conventions, use Pydantic v2 DTOs at API
boundaries, and are type-annotated throughout. Logging is structured and consistent.
Deductions:

- God module at 3 300 lines (see Architecture).
- Raw `sqlite3.connect` in three locations without WAL/busy\_timeout guard
  (`platform_service.py`, `market_feed._connect_db`, `signal_calibration_service._connect_db`
  — the latter two do set PRAGMA but outside the shared abstraction).
- `_FUND_CACHE` is an unbounded process-lifetime dict (P-04 in performance audit).
- Several services import each other's internal helpers (e.g., `finance_service`
  imports `market_feed._connect_db`); cross-module private symbol references.

**Evidence:** Code-observed. Confirmed.

---

### 3. Reliability — 6 / 10

**Rationale:**  
The codebase has meaningful reliability controls:

- Background scanner recovers from exceptions and continues looping.
- `market_feed.refresh_cache()` serves stale data on cold/errored fetches.
- All external IO paths guarded with timeouts (`yfinance`, `httpx`, `urllib`).
- SQLite WAL mode + `busy_timeout` prevents hard lock failures on concurrent
  access.
- News ingestion has per-source and overall cycle timeouts.

Gaps:

- No idempotent retry framework with exponential backoff for external calls.
- No circuit breaker for yfinance or Kite (if both fail, each request waits for
  timeout on every call until the process restarts).
- `_scanner_loop` suppresses all exceptions with `except Exception` and no dead-
  letter handling — persistent failures are invisible until logs are inspected.
- No bounded queue or work-stealing model for scan jobs: a full 3 000-symbol
  scan can starve request handling for minutes.

**Evidence:** Code-observed. Confirmed.

---

### 4. Security — 6 / 10

**Rationale:**  
Strong controls:

- All SQLite queries use parameterized placeholders (no SQL injection risk).
- Kite integration is read-only by design; no order execution code exists.
- All AI inference is local (Ollama); no credentials passed to cloud services.
- No hard-coded secrets found in tracked files; `.env.local` is excluded from VCS.

Gaps:

- No authentication or authorization on the FastAPI backend; any process on
  localhost can call all endpoints including data reset (`/tickers/reset`).
- Kite `access_token` persisted plaintext in `data/broker_accounts.json`.
- No rate limiting on public API routes; a malformed client can flood `/ai/chat`
  and trigger repeated Ollama inference.
- No input length validation on freeform text inputs (prompt injection surface).

**Evidence:** Code-observed. Confirmed. (Security audit cross-reference: `PHASE_0_SECURITY_AUDIT.md`.)

---

### 5. Performance — 4 / 10

**Rationale:**  
Core paths are reasonably optimized:

- 5-min in-process caches for market data and signal calibration parameters.
- Scanner capped at 4 threads to avoid GIL starvation.
- Per-symbol candle cache prevents repeated yfinance calls within a scan.

Significant gaps (see `PHASE_0_PERFORMANCE_AUDIT.md`):

- Ticker scan holds GIL across 4 threads, degrading HTTP latency during scans.
- `_FUND_CACHE` grows unbounded; no TTL or eviction (P-04).
- Scanner starts unconditionally at boot, paying cost even for API-only users.
- SQLite `busy_timeout=30000` can queue up to 30 s on busy paths.
- No VRAM residency measurement; repeated model loading/unloading on RTX 5070 Ti
  is possible if Ollama keep\_alive expires during low-activity periods.
- No profiling fixtures or benchmarks in CI; no regression gate exists.

**Evidence:** Code-observed. Confirmed.

---

### 6. Observability — 5 / 10

**Rationale:**  
Present controls:

- GPU telemetry sampled per-inference via `hardware.GpuSampler` and surfaced in
  `/ai/llm-status` and `/ai/usage`.
- Ollama usage ledger (`ollama_usage.json`) tracks per-task token counts and
  error rates.
- Scanner progress state (`_scanner_state`) exposed via `/tickers/scan/status`.
- News ingestion scheduler health exposed via `/ai/metrics`.
- Structured Python logging throughout.

Gaps:

- No OpenTelemetry traces; no correlation IDs propagated end-to-end from client
  through Next.js proxy to FastAPI (tracing headers are set but not collected).
- No Prometheus-compatible metrics endpoint.
- No query latency histograms or P95/P99 tracking.
- No alerting or automated anomaly detection.
- Log output to stdout only; no aggregation or search capability.

**Evidence:** Code-observed. Confirmed.

---

### 7. Scalability — 3 / 10

**Rationale:**  
The current architecture is explicitly single-process, single-node, and SQLite-backed:

- SQLite WAL allows one writer at a time; concurrent scanner writes plus API writes
  serialize on the WAL lock.
- All state (caches, scheduler state, scan progress) is in-process; a second
  uvicorn worker would not share this state.
- No message queue; background work is done in daemon threads without back-pressure
  or work-limiting.
- No horizontal scaling path; no stateless service boundary between scan workers
  and the API tier.

Note: the architecture document (ADR-010) explicitly defers PostgreSQL, Redis,
and Qdrant to benchmarked phase decisions rather than immediate replacements.
Scalability investment is intentionally deferred per the roadmap.

**Evidence:** Code-observed. Inferred from architecture documents.

---

### 8. Testability — 5 / 10

**Rationale:**  
Surface area:

- 39 pytest test files covering: core services (market data, signals, position
  intelligence, RAG, company research), HTTP endpoints, DTO contracts, event bus,
  DB reliability, and AI orchestrator contracts.
- 12 Vitest test files covering: client-side proxies, decision envelope, alert
  classification, API client, and holdings logic.
- Tests use real SQLite temp DBs and `httpx.AsyncClient` with `TestClient`.

Gaps:

- Meaningful coverage percentage unknown; no coverage report in CI.
- No Playwright E2E tests for critical user journeys.
- No performance regression tests or latency benchmarks.
- No AI evaluation regression suite.
- Two known pre-existing test failures noted in tracker.
- `_FUND_CACHE` process-lifetime scope and other module-level singletons make
  cross-test state isolation fragile.

**Evidence:** File search + code-observed. Confirmed.

---

### 9. Maintainability — 5 / 10

**Rationale:**  
Positive:

- Consistent service naming, module layout, and DTO patterns.
- Comprehensive decision log (ADR-000 through ADR-039).
- Phase-by-phase tracker with explicit exit criteria.
- Engineering spec documents architecture contracts.

Gaps:

- `ticker_intelligence_service.py` at ~3 300 lines is the largest maintenance
  risk; changes to any of its sub-concerns (scan, alert, universe, snapshot)
  risk unintended side effects across all others.
- No centralized configuration object; scattered `os.environ.get` calls make
  tracing active config state difficult.
- `holding_analysis_service.py` has similar multi-concern scope (~850 lines
  combining candle loading, TA, fundamental loading, peer selection, and position
  intelligence dispatch).
- No dependency injection; mocking in tests requires monkey-patching module-level
  singletons.

**Evidence:** Code-observed. Confirmed.

---

### 10. Production readiness — 4 / 10

**Rationale:**  
Athena is a functioning local workstation prototype with strong feature coverage
for an early-stage product. It is not production-ready by the following criteria:

- No containerized deployment end-to-end (Docker files partially exist; no
  tested Compose topology for full stack).
- No CI/CD pipeline with automated test gate and deployment artifact.
- No backup or restore procedure tested against the SQLite data directory.
- No crash-recovery or health-check endpoint that a process supervisor can use
  to decide whether to restart.
- No runbook or incident-response documentation.
- No rollback strategy for failed schema migrations.
- No feature flags for phased rollout.

**Evidence:** Code-observed + file listing. Confirmed.

---

## Summary

| Dimension | Score |
|---|---|
| Architecture | 5 |
| Code quality | 5 |
| Reliability | 6 |
| Security | 6 |
| Performance | 4 |
| Observability | 5 |
| Scalability | 3 |
| Testability | 5 |
| Maintainability | 5 |
| Production readiness | 4 |
| **Overall** | **4.8 / 10** |

**Verdict:** Early Beta — suitable for controlled local use by a technical user on
a known workstation; not ready for multi-user, shared-infrastructure, or
unattended production deployment.

---

## Rubric thresholds

| Range | Label |
|---|---|
| 0.0 – 3.9 | Prototype / proof of concept |
| 4.0 – 5.9 | Early beta |
| 6.0 – 7.4 | Beta — internal production |
| 7.5 – 8.9 | Release candidate |
| 9.0 – 10.0 | Production |
