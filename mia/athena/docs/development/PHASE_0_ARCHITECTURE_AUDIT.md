# Phase 0 — Architecture Audit

Date: 2026-07-06 · Status: Complete · Breaking changes: none
Baseline for the [Master Task Tracker](./MASTER_TASK_TRACKER.md).

This audit is read-only. It records the current structure, layering, duplicated logic,
and technical debt so later phases extend rather than rewrite.

---

## 1. Project structure (as-built)

```
athena-clean/
├─ app/
│  ├─ ai/                        FastAPI backend (Python 3.12, :8000)
│  │  ├─ main.py                 sys.path bootstrap → create_app()
│  │  ├─ src/
│  │  │  ├─ app_factory.py       CORS, EventBus wiring, router include
│  │  │  ├─ controllers/         news_controller.py (single router)
│  │  │  ├─ services/            business logic + engines
│  │  │  │  └─ ai_orchestrator/  intent → registry → skills
│  │  │  └─ dto/                 Pydantic v2 contracts
│  │  └─ tests/                  pytest suite (12 files)
│  └─ client/                    Next.js 14 (React 18, :3000)
│     ├─ app/api/**              proxy routes → backend
│     ├─ app/{dashboard,holdings,finance,...}/
│     ├─ components/             DashboardApp, StockAnalysisModal, holdings/*
│     └─ lib/api-client.js       single client fetch surface
├─ core/events/                  EventBus + event schemas
├─ data/                         SQLite, JSON snapshots, event logs
└─ docs/                         architecture, migration, development
```

Layering intent (Controller → Service → DTO) is **mostly** respected, with the
exceptions noted in §4.

---

## 2. Runtime dependency map

```
Browser
  └─ Next.js pages (app/client/app/**)
       └─ lib/api-client.js
            └─ Next API proxy (app/client/app/api/**)  [timeout + graceful fallback]
                 └─ FastAPI router (controllers/news_controller.py)
                      ├─ services/market_feed.py        → SQLite (news)
                      ├─ services/news_consolidation_service.py → AIOrchestrator
                      ├─ services/finance_service.py     → SQLite (finance) → AIOrchestrator
                      ├─ services/zerodha_service.py     → Kite | snapshot → AIOrchestrator
                      ├─ services/holding_analysis_service.py
                      │     ├─ services/data_fetcher.py  → Yahoo/Stooq/NSE/Kite/BSE
                      │     └─ services/position_intelligence.py
                      └─ services/ai_orchestrator/**     → services/ollama_client.py (Ollama)
       app.state.event_bus (core/events) ← MarketIngested → event_sinks (JSONL + metrics)
```

External dependencies: Yahoo Finance (yfinance), Zerodha Kite (read-only), Google News
RSS, Stooq/NSE/BSE HTTP, Ollama local LLM. All are guarded with fallbacks.

---

## 3. Test & CI baseline

- Backend: `app/ai/tests` — 12 pytest files covering orchestrator contracts, API
  endpoints, DTO resilience, event bus/sinks, finance, market persistence, news
  consolidation + dedupe, Zerodha, recommendation schema.
- Frontend: vitest (`app/client`).
- CI: `.github/workflows/backend-tests.yml` runs pytest and `npm test` on PR/push.
- Known pre-existing failure: `test_zerodha_holdings_snapshot_fallback` makes a real
  Kite call when live credentials exist in `.env.local` (monkeypatch is overridden).
  Environmental, not a code regression.

---

## 4. Technical debt register

| ID | Severity | Location | Issue | Phase |
| --- | --- | --- | --- | --- |
| **DEBT-01** | High | `data_fetcher.py`, `holding_analysis_service.py`, `controllers/news_controller.py` | yfinance access + logger/stderr suppression duplicated in 3 places (`_quiet_yf_history`, `_quiet_yf_info`, inline `redirect_stderr`). No single market-data owner. | 1 |
| **DEBT-02** | High | `news_controller.py` (`_clean_ticker`, `_search_yf_symbol`, `_fetch_yf_info`), `data_fetcher.py` (`_search_yahoo_symbol`, `_name_cache`) | Symbol/name→ticker resolution implemented twice with different rules and caches. No canonical instrument identity. | 1 |
| **DEBT-03** | Medium | `controllers/news_controller.py` | "God controller": one router owns news, finance, Zerodha, broker, holdings analysis, and portfolio insights — and contains business logic (`portfolio_insights`, symbol resolution) that belongs in a service. Violates Controller→Service layering. | 2/7 |
| **DEBT-04** | Medium | `services/zerodha_service.py`, `holding_analysis_service.py` | Snapshot vs live-Kite path divergence; fallback analysis (`_default_analysis`) computes a parallel, simpler holding model than the full TA pipeline. | 1/2 |
| **DEBT-05** | Low | `requirements.txt` | RAG stack (chromadb, sentence-transformers) and cloud LLM (anthropic, instructor) removed; retrieval + memory not yet wired. Tracked as deferred. | 6 |
| **DEBT-06** | Low | holdings analysis | Daily-bar only; no intraday pipeline; peer table partly static; EMA-200 unavailable for short-history symbols. | 2/4 |

---

## 5. Strengths to preserve

- Clean intent→registry→skill orchestrator boundary (`services/ai_orchestrator`).
- Deterministic engines already own the numbers (TA pipeline, allocation, forecast,
  position intelligence).
- Proxy layer gives graceful degradation when the backend/data source is offline.
- Typed DTOs and a shared `AIInsightCardDTO` card shape across modules.
- Existing CI with both backend and frontend suites.

---

## 6. Recommended entry point for Phase 1

Introduce `app/ai/src/services/market_data/` as the **single owner** of:
1. candle fetching (absorb `data_fetcher.py`),
2. fundamentals fetching (absorb `holding_analysis_service._load_fundamentals`),
3. symbol canonicalization (absorb both resolvers),
4. yfinance log/stderr suppression (one wrapper).

Migrate call sites behind the new API **without changing endpoint contracts** (extend,
don't rewrite). This directly retires DEBT-01 and DEBT-02 and unblocks data-quality
scoring.

**Exit criteria met for Phase 0:** baseline documented, dependency map produced,
duplication and debt catalogued, zero breaking changes.
