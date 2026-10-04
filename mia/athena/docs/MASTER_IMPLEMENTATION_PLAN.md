# ATHENA — Master Implementation Plan
**Version 2.0** | Last Updated: 2026-08-01

---

## Executive Summary

Athena is an enterprise AI Stock Intelligence Platform. This document captures the
complete gap analysis between the current state and the production-grade target state,
and defines the phased roadmap to close every gap.

**Technology Stack**
- Frontend: Next.js 14 App Router + TypeScript + React
- API: Next.js API Routes (BFF layer)
- AI Engine: Python 3.12 + FastAPI + Uvicorn
- AI Inference: Ollama (local-first), with cloud fallback
- Vector Store: ChromaDB
- Relational Store: SQLite (dev) → PostgreSQL (production)
- Caching: DiskCache + Redis (production)
- CI/CD: GitHub Actions
- Containers: Docker + Docker Compose

---

## Current State Audit (2026-08-01)

### Backend (Python / FastAPI)
| Component | Status | Notes |
|---|---|---|
| FastAPI app factory | ✅ Exists | Needs CORS hardening, auth middleware |
| News ingestion (RSS) | ✅ Exists | Needs entity extraction, source credibility |
| News consolidation | ✅ Exists | Basic; needs event detection, dedup improvement |
| Sentiment analysis | ✅ Exists | VADER only; needs multi-model support |
| Backtest service | ✅ Exists | Missing Sortino, profit factor, rolling perf |
| Signal calibration | ✅ Exists | Functional; DB locking issues |
| Portfolio optimizer | ✅ Exists | Markowitz; needs more strategies |
| Macro collector | ✅ Exists | Basic macro events |
| Market regime | ✅ Exists | ADX/ATR-based |
| Recommendation engine | ✅ Exists | Deterministic; lacks AI narrative |
| Fact checker | ✅ Exists | Numeric claim validation |
| Signal feedback | ✅ Exists | User action/outcome tracking |
| AI Orchestrator | ✅ Exists | Ollama-backed; needs RAG integration |
| Knowledge repository | ✅ Exists | SQLite event store; no RAG |
| RAG platform | ❌ Missing | chromadb removed; needs full rebuild |
| Technical analysis engine | ❌ Missing | No indicator library; relies on raw yfinance |
| Fundamental analysis | ❌ Missing | DCF, PE, PB, ROE not implemented |
| Watchlist service | ❌ Missing | Not implemented |
| Alert engine | ⚠️ Partial | DB tables exist; no push notifications |
| Authentication | ❌ Missing | No auth at all |
| Rate limiting | ❌ Missing | Not implemented |
| OpenTelemetry | ❌ Missing | structlog only |
| Health endpoints | ⚠️ Partial | Basic health; no readiness/liveness |
| Docker | ❌ Missing | Not containerized |
| Clean architecture | ❌ Missing | Mixed concerns in services/ |

**Test Baseline: 94 passing / 23 failing (as of 2026-08-01)**

### Frontend (Next.js)
| Component | Status | Notes |
|---|---|---|
| App Router | ✅ Exists | Needs Suspense/error boundaries |
| TypeScript | ❌ Missing | All files are .jsx |
| Dashboard | ✅ Exists | Basic; needs real-time updates |
| Portfolio page | ✅ Exists | Static |
| Holdings page | ✅ Exists | Kite integration |
| News page | ✅ Exists | Basic feed |
| Tickers page | ✅ Exists | Basic list |
| Alerts page | ✅ Exists | Basic |
| Settings page | ✅ Exists | Basic |
| Stock Analysis Modal | ✅ Exists | Needs enhancement |
| AI Chat | ❌ Missing | Not implemented |
| Watchlist UI | ❌ Missing | Not implemented |
| Signal/Recommendation UI | ⚠️ Partial | Basic cards |
| Backtesting UI | ❌ Missing | Not implemented |
| RAG search UI | ❌ Missing | Not implemented |
| Technical Chart | ❌ Missing | No charting |
| Error Boundaries | ❌ Missing | No error boundaries |
| Loading UI (Suspense) | ❌ Missing | Not implemented |
| SEO (metadata) | ⚠️ Partial | Basic metadata only |
| Accessibility | ❌ Missing | Not audited |
| Tests | ⚠️ Minimal | Only 3 test files |
| Playwright E2E | ❌ Missing | Not implemented |

---

## Gap Analysis

### Critical Gaps (Production Blockers)
1. **No RAG platform** — core differentiator; completely absent
2. **No TypeScript** — type safety missing across entire frontend
3. **No authentication/authorization** — security vulnerability
4. **No Docker** — cannot deploy
5. **23 failing tests** — existing regressions
6. **No Technical Analysis engine** — core functionality missing
7. **No Fundamental Analysis** — core functionality missing
8. **No Observability (OpenTelemetry)** — cannot operate in production

### High Priority Gaps
9. No rate limiting on API endpoints
10. No Watchlist feature (listed in end-goal)
11. No AI Chat interface
12. No Backtesting UI
13. No Playwright E2E tests
14. Missing signal engine fields (time horizon, historical similarity, supporting/contradicting indicators)
15. No source credibility scoring in news engine
16. No entity extraction in news engine
17. No proper chunking for RAG

### Medium Priority Gaps
18. SQLite → PostgreSQL migration path
19. No Redis caching layer
20. No CI/CD coverage gates
21. No API documentation (OpenAPI enrichment)
22. No Deployment Guide
23. No Operations Runbook
24. No Security Checklist
25. Missing frontend pages (AI Chat, Watchlist, Backtesting, Technical Analysis)

---

## Architecture Design

### Target Clean Architecture (Python)

```
app/ai/
├── domain/                    # Pure business logic; no I/O
│   ├── models/                # Pydantic domain models
│   │   ├── signal.py          # Signal, Recommendation
│   │   ├── stock.py           # Stock, OHLCV, Indicator
│   │   ├── portfolio.py       # Portfolio, Holding, Position
│   │   ├── news.py            # Article, SentimentScore
│   │   └── backtest.py        # BacktestResult, Trade
│   ├── services/              # Domain services (pure functions)
│   │   ├── technical.py       # All TA indicators
│   │   ├── fundamental.py     # DCF, ratio analysis
│   │   ├── signal_generator.py # Signal derivation logic
│   │   └── risk.py            # Position sizing, Kelly
│   └── events/                # Domain events
├── application/               # Use cases; orchestrates domain
│   ├── use_cases/
│   │   ├── analyze_stock.py
│   │   ├── run_backtest.py
│   │   ├── generate_recommendation.py
│   │   ├── ingest_news.py
│   │   ├── rag_query.py
│   │   └── optimize_portfolio.py
│   └── ports/                 # Interfaces (ABCs)
│       ├── market_data.py
│       ├── news_source.py
│       ├── vector_store.py
│       └── llm_client.py
├── infrastructure/            # External I/O; implements ports
│   ├── db/
│   │   ├── sqlite/
│   │   └── migrations/
│   ├── cache/
│   │   └── disk_cache.py
│   ├── market_data/
│   │   ├── yfinance_adapter.py
│   │   └── kite_adapter.py
│   ├── llm/
│   │   └── ollama_client.py
│   ├── vector_store/
│   │   └── chroma_adapter.py
│   └── news/
│       ├── rss_fetcher.py
│       └── news_api_client.py
└── presentation/              # FastAPI routes; thin layer
    ├── routers/
    │   ├── analysis.py
    │   ├── backtest.py
    │   ├── news.py
    │   ├── portfolio.py
    │   ├── rag.py
    │   ├── signals.py
    │   └── health.py
    ├── middleware/
    │   ├── auth.py
    │   ├── rate_limit.py
    │   └── observability.py
    └── schemas/               # Request/Response DTOs
```

### Target Architecture (Next.js)

```
app/client/
├── app/                       # App Router pages
│   ├── (dashboard)/           # Route group
│   ├── portfolio/
│   ├── watchlist/             # NEW
│   ├── analysis/              # NEW - Technical/Fundamental
│   ├── backtesting/           # NEW
│   ├── chat/                  # NEW - AI Chat
│   ├── news/
│   ├── alerts/
│   └── api/                   # BFF API routes
├── components/
│   ├── ui/                    # Primitive components
│   ├── charts/                # Recharts/lightweight-charts
│   ├── analysis/              # TA charts, indicators
│   ├── portfolio/
│   ├── news/
│   ├── signals/
│   └── layout/
├── lib/
│   ├── api/                   # Type-safe API client
│   ├── hooks/                 # React hooks
│   ├── types/                 # TypeScript types
│   └── utils/
└── tests/
    ├── unit/
    ├── integration/
    └── e2e/                   # Playwright
```

---

## Milestone Plan

### Milestone 0 — Foundation & Fix (Current Sprint)
**Goal**: Stable baseline. All tests pass. Plan documented. Docker ready.
- [x] Create MASTER_IMPLEMENTATION_PLAN.md
- [ ] Fix all 23 failing backend tests
- [ ] Add Docker + Docker Compose
- [ ] Enhance CI/CD pipeline (lint, type-check, coverage gate)

### Milestone 1 — Technical Analysis Engine
**Goal**: Full TA indicator suite operational and tested.
- [ ] Implement `domain/services/technical.py` with all indicators
  - EMA, SMA, VWAP, RSI, MACD, ADX, ATR, Bollinger Bands, Ichimoku, OBV
  - Volume, Momentum, Trend strength
  - Support/Resistance levels (pivot-based)
  - Breakout/Breakdown detection
  - Candlestick pattern recognition (15+ patterns)
  - Gap detection
  - Relative Strength vs index
- [ ] Refactor `market_data_service.py` to use new TA engine
- [ ] Expose TA via `/analysis/technical/{symbol}` endpoint
- [ ] Unit tests for every indicator (edge cases, empty data, insufficient data)

### Milestone 2 — Fundamental Analysis Engine
**Goal**: Full fundamental analysis with ratios and DCF.
- [ ] Implement `domain/services/fundamental.py`
  - DCF valuation
  - PE, PB, EV/EBITDA ratios
  - ROE, ROCE, ROIC
  - Debt/Equity, Interest Coverage
  - Cash Flow analysis (FCF, FCF yield)
  - Revenue and Earnings Growth
  - Promoter and Institutional Holding trends
- [ ] Fetch fundamentals from yfinance + BSE/NSE fallback
- [ ] Expose via `/analysis/fundamental/{symbol}` endpoint
- [ ] Test coverage ≥ 95%

### Milestone 3 — Signal Engine Enhancement
**Goal**: Production-grade signals with full metadata.
- [ ] Extend signal model with:
  - Time horizon (intraday / swing / positional / long-term)
  - Historical similarity score (cosine similarity to past patterns)
  - Supporting indicators list (with values)
  - Contradicting indicators list (with values)
  - Supporting news headlines (from knowledge repo)
  - Supporting fundamentals summary
  - Confidence calibration (precision-recall balanced)
- [x] Position intelligence now emits `signalProfile` with time horizon, supporting/contradicting indicators, a historical similarity proxy, and confidence-calibration context.
- [ ] Add signal versioning and audit trail
- [ ] Test all signal types with edge cases

### Milestone 4 — RAG Platform
**Goal**: Production-grade RAG with hybrid search.
- [ ] Add `chromadb>=0.5` and `sentence-transformers>=3` to requirements
- [ ] Implement `infrastructure/vector_store/chroma_adapter.py`
  - Collection management
  - Embedding generation (local: `all-MiniLM-L6-v2`)
  - Upsert with deduplication (content hash)
  - Hybrid search (semantic + BM25)
  - Cross-encoder re-ranking (`cross-encoder/ms-marco-MiniLM-L-6-v2`)
  - Time-decay ranking
  - Source citations
  - Confidence scoring
- [ ] Implement `application/use_cases/rag_query.py`
  - Chunking (512 tokens, 50 overlap)
  - Metadata enrichment (source, date, ticker, type)
  - Retrieval cache (DiskCache, 1-hour TTL)
  - Embedding cache
  - Prompt versioning (versioned YAML templates)
  - Retrieval metrics (MRR, NDCG)
- [ ] Document sources:
  - Financial news (from news engine)
  - Market events (from knowledge repository)
  - Historical recommendations
  - Backtest results
  - Company fundamentals
- [ ] Expose via `/rag/query`, `/rag/ingest`, `/rag/status` endpoints
- [ ] Background indexing job (APScheduler)
- [ ] Test: retrieval quality, dedup, chunking correctness

### Milestone 5 — News Engine Enhancement
**Goal**: Production news intelligence with entity extraction.
- [ ] Add entity extraction (ticker, company, person, location)
  - Use spaCy or regex + ticker mapping
  - Map extracted entities to NSE/BSE symbols
- [ ] Sector tagging (map tickers to sector/industry)
- [ ] Event detection (earnings, splits, dividends, acquisitions, regulatory)
- [ ] Source credibility scores (static config + dynamic scoring)
- [ ] Freshness scoring (exponential decay)
- [ ] Importance scoring (sentiment × credibility × freshness × entity count)
- [ ] Improved deduplication (title similarity + URL hash + content hash)
- [ ] Summarization pipeline using Ollama
- [ ] Tests for entity extraction, dedup, scoring

### Milestone 6 — Frontend: TypeScript + New Pages
**Goal**: Type-safe frontend with all planned pages.
- [ ] Migrate all .jsx → .tsx with strict types
- [x] Add TypeScript compiler config (strict mode)
- [ ] Add Error Boundaries for all major sections
- [ ] Add Suspense + Loading UI skeletons
- [ ] Implement missing pages:
  - [x] `/watchlist` — Watchlist management
  - [x] `/analysis/[ticker]` — Technical + Fundamental analysis with charts
  - [x] `/backtesting` — Strategy backtesting UI
  - [x] `/chat` — AI Chat with RAG
  - [x] `/signals` — Signal dashboard
- [ ] Add charting (lightweight-charts or Recharts)
- [ ] Improve accessibility (ARIA, keyboard navigation)
- [ ] SEO: proper metadata, Open Graph, structured data
- [ ] Bundle size optimization (dynamic imports, code splitting)

Notes:
- Typed scaffold added for the shared page frame and route-boundary state, but the full JSX → TSX migration remains open.
- Route-level loading/error boundaries were added for the new pages above.

### Milestone 7 — Observability
**Goal**: Production-grade observability stack.
- [ ] OpenTelemetry SDK (traces, metrics, logs)
  - Auto-instrumentation for FastAPI
  - Manual spans for AI calls, DB queries, external APIs
  - Correlation IDs (request → trace → span)
- [ ] Structured logging (structlog) with trace context
- [ ] Prometheus metrics:
  - Request latency (p50, p95, p99)
  - AI inference latency
  - RAG retrieval latency
  - Signal generation count
  - Error rates
- [ ] Health endpoints:
  - `GET /health/live` — liveness (is process alive)
  - `GET /health/ready` — readiness (can serve traffic)
  - `GET /health/detailed` — component-level status
- [ ] AI-specific metrics:
  - Recommendation count by signal type
  - Win rate (rolling 7-day, 30-day)
  - Confidence calibration score
  - RAG retrieval precision

### Milestone 8 — Security Hardening
**Goal**: OWASP Top 10 coverage.
- [ ] Rate limiting (per-IP, per-endpoint) using `slowapi`
- [ ] Input validation middleware (Pydantic + custom validators)
- [ ] Output sanitization
- [ ] API key authentication (Bearer token) for all AI endpoints
- [ ] CORS hardening (allowlist-only origins in production)
- [ ] Secrets management (.env validation at startup)
- [ ] Security headers middleware
- [ ] Dependency scanning in CI
- [ ] No sensitive data in logs (PII masking)

### Milestone 9 — Testing to 95% Coverage
**Goal**: Comprehensive test suite at ≥ 95% coverage.
- [ ] Fix all 23 failing tests
- [ ] New unit tests for all Milestone 1-5 features
- [ ] Integration tests (AI engine ↔ DB, AI engine ↔ ChromaDB)
- [ ] API contract tests (every endpoint)
- [ ] Frontend component tests (React Testing Library)
- [ ] Frontend Playwright E2E tests (all critical user journeys)
- [ ] Performance tests (k6 or Locust) — p99 < 500ms
- [ ] AI evaluation tests (signal quality, recommendation accuracy)
- [ ] Coverage gate: build fails if < 95%

### Milestone 10 — Documentation & Production Readiness
**Goal**: Every deliverable from the spec complete.
- [ ] `docs/API.md` — OpenAPI reference with all endpoints
- [ ] `docs/AI_ARCHITECTURE.md` — AI engine design, model choices, trade-offs
- [ ] `docs/RAG.md` — RAG design, chunking strategy, retrieval approach
- [ ] `docs/DEPLOYMENT.md` — Docker, env vars, production config
- [ ] `docs/MONITORING.md` — Dashboards, alerts, runbooks
- [ ] `docs/OPERATIONS_RUNBOOK.md` — Day-2 operations, incident response
- [ ] `docs/SECURITY_CHECKLIST.md` — OWASP mapping, controls, findings
- [ ] `docs/PERFORMANCE_BENCHMARKS.md` — Baseline metrics, SLOs
- [ ] `docs/TESTING_REPORT.md` — Coverage report, test strategy
- [ ] `docs/PRODUCTION_READINESS_REPORT.md` — Sign-off checklist

---

## Dependency Graph

```
M0 (Foundation) ──► M1 (TA Engine) ──► M3 (Signal Enhancement)
                 ──► M2 (Fundamental) ──┘
                 ──► M4 (RAG)         ──► M5 (News)
                 ──► M6 (Frontend)    ──► M9 (Testing)
                 ──► M7 (Observability)
                 ──► M8 (Security)    ──► M9
M1–M8 ──────────────────────────────► M10 (Documentation)
```

---

## Technical Debt Registry

| ID | Item | Severity | Resolution |
|---|---|---|---|
| TD-001 | All frontend files are .jsx (no TypeScript) | High | Milestone 6 |
| TD-002 | 23 failing backend tests | High | Milestone 0 |
| TD-003 | SQLite DB locking in tests (no isolation) | High | Milestone 0 |
| TD-004 | chromadb/sentence-transformers removed from deps | Critical | Milestone 4 |
| TD-005 | AI engine has no authentication | Critical | Milestone 8 |
| TD-006 | No Docker configuration | Critical | Milestone 0 |
| TD-007 | Services have mixed concerns (no clean arch) | Medium | Milestone 1 |
| TD-008 | Knowledge module is a stub (no RAG) | Critical | Milestone 4 |
| TD-009 | No rate limiting anywhere | High | Milestone 8 |
| TD-010 | No OpenTelemetry | High | Milestone 7 |
| TD-011 | yfinance used directly in many services (no abstraction) | Medium | Milestone 1 |
| TD-012 | No fundamental analysis | High | Milestone 2 |
| TD-013 | test_db_path_resolution uses env-dependent paths | Medium | Milestone 0 |
| TD-014 | GPU stats returns string not int for num_gpu | Low | Milestone 0 |
| TD-015 | news_history table not created in migration | Medium | Milestone 0 |
| TD-016 | SQLite only (no PostgreSQL adapter) | Medium | Milestone 10 |

---

## Quality Gates

Each milestone must pass before proceeding:
1. All existing tests continue to pass
2. New code has ≥ 95% unit test coverage
3. No new TypeScript errors (`tsc --noEmit`)
4. No new linting errors (`ruff check` + `eslint`)
5. Docker images build successfully
6. API docs auto-generated and accurate

---

## Risk Register

| Risk | Likelihood | Impact | Mitigation |
|---|---|---|---|
| Ollama unavailable in CI | Medium | High | Mock LLM client in tests |
| ChromaDB performance at scale | Low | Medium | Index tuning, quantization |
| yfinance rate limits | Medium | High | Kite adapter as primary, yfinance as fallback |
| SQLite contention under load | High | High | WAL mode + write lock, migrate to PostgreSQL |
| Large bundle size from chart libs | Medium | Medium | Dynamic imports, tree shaking |

---

## Definition of Done

A feature is **Done** when:
- All acceptance criteria are met
- Unit tests pass with ≥ 95% coverage
- Integration tests pass
- API documentation updated
- No console errors in frontend
- No linting warnings
- Docker build succeeds
- Performance meets SLO (p99 < 500ms for API, < 2s for AI)
