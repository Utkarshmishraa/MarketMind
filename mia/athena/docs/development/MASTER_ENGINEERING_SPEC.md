# Athena — Master Engineering Specification

Version: 1.0 · Status: Living document · Owner: Athena core
Companion documents:
[Master Development Prompt](../../.github/copilot-instructions.md) ·
[Master Task Tracker](./MASTER_TASK_TRACKER.md) ·
[Phase 0 Architecture Audit](./PHASE_0_ARCHITECTURE_AUDIT.md) ·
[Master Specification v6](../architecture/Master_Specification.md) ·
[Dependency Architecture](../architecture/Dependency_Architecture.md)

This specification is the single source of truth for **what** Athena is, **how** it is
built, and the **acceptance criteria** every subsystem must meet. It survives chat
history; every development session aligns to it.

---

## 1. Product Vision

Athena is an **offline-first, local-AI Investment Intelligence Platform** for a serious
individual investor. It thinks like a **portfolio manager**, not a screener: for every
position and opportunity it answers —

- What should I do, and why?
- How confident is the system, and what would invalidate the view?
- At what price should I add or exit?
- What is the expected return versus the risk?
- What is the opportunity cost of holding versus rotating?

All numbers are deterministic and auditable. AI narrates and synthesizes evidence; it
never fabricates a figure. No trade is ever executed automatically — the human approves
every action.

---

## 2. Engineering Standards

- **Layering:** Controller → Service → DTO. Controllers are thin adapters; no business
  logic, no external IO in controllers.
- **Module independence:** News (A), Finance (B), Portfolio/Holdings (C) never import
  each other's services; they communicate via the EventBus (`core/events`).
- **Deterministic authority:** finance/risk/tax/sizing math lives in services and is
  unit-testable without AI.
- **Guarded IO:** every external dependency (Kite, Yahoo, RSS, Ollama) is wrapped with a
  timeout and an offline-safe fallback.
- **No silent removals:** functionality is only removed with a documented replacement.
- **Tests are part of the change**, never a follow-up.

## 3. AI Standards

- Single entrypoint: `AIOrchestrator.handle(intent, payload)` dispatched through the
  capability registry (`services/ai_orchestrator/registry.py`).
- Each intent maps to a skill: deterministic pre-processing → one bounded LLM call with
  a strict output shape → deterministic validation before the result reaches the client.
- Skills never call other skills; cross-module needs publish an event.
- **Local, GPU-accelerated inference only.** AI runs on-device via Ollama; when a CUDA
  GPU is present (`services/hardware.py` detects it via `nvidia-smi`) Ollama offloads the
  model to the GPU automatically for low-latency generation. No cloud LLM API, no API
  keys, no network AI dependency. Every AI path has a deterministic CPU/offline fallback
  so the product works with no GPU and no model installed.
- **Quality first, then speed.** The primary reasoning model is the strongest practical
  local model that satisfies measured quality, VRAM, throughput, and latency constraints
  on the target RTX 5070 Ti. Small models are used for specialist workloads or fallback,
  not as an unmeasured default.
- **Capability routing.** Reasoning, embeddings, reranking, financial sentiment, OCR, and
  evaluation are separate capabilities. The orchestrator routes each intent to a
  benchmark-selected local model and preserves model/version provenance.
- **Useful utilization only.** CUDA is preferred for supported AI workloads. Model
  residency and batching are governed by measured VRAM budgets and service-level
  objectives; keeping hardware busy is not itself an objective. CPU runs orchestration,
  IO, workers, and deterministic engines. NPU support is optional.
- AI output is advisory narration over deterministic evidence. If AI and deterministic
  logic disagree, deterministic logic wins and the disagreement is surfaced.

## 4. Investment Decision Standards

- Every recommendation carries: `recommendation`, `confidence` (0–100), `reasons[]`,
  structured `evidence`/`checks`, `scenarios` (bull/base/bear summing to 100), and
  actionable levels (add zone, exit level, targets, risk-reward).
- Confidence is derived from graded checks, not hand-tuned constants.
- "Never average a loser" and "book partial into strength when stretched" style rules
  are explicit, deterministic, and testable (see `services/position_intelligence.py`).
- Unavailable data is represented as `na` checks, never silently dropped or faked.

## 5. UX Standards

- Every visualization answers a specific user question and leads to an action.
- Beginner mode (plain-language decision cards) and Advanced mode (full evidence grid).
- Confidence, risk, and scenario probabilities are always visible for a recommendation.
- The UI stays usable when the backend or a data source is offline (graceful states).

## 6. Architecture Standards

Runtime shape (must be preserved):

```
Next.js 14 (app/client) → Next API proxies (app/client/app/api/**)
  → FastAPI (app/ai, :8000) → Controller → Service → DTO
     Service → AIOrchestrator (intent → skill) and/or deterministic engines
     EventBus (core/events) for cross-module signals only
Storage baseline: SQLite (news, finance) + JSON snapshots (data/) + JSONL event log
```

Target subsystem map (engines are deterministic services; AI explains their output):

| Engine | Home (target) | Responsibility |
| --- | --- | --- |
| Market Data Layer | `services/market_data/` | unified candle + fundamentals + symbol resolution |
| Symbol Canonicalizer | `services/market_data/symbols.py` | one identity per instrument across sources |
| Market Intelligence | `services/intelligence/market.py` | regime, breadth, macro context |
| Sector Intelligence | `services/intelligence/sector.py` | rotation, relative strength |
| Company Intelligence | `services/intelligence/company.py` | fundamentals, quality, catalysts |
| Position Intelligence | `services/position_intelligence.py` (exists) | per-holding PM decision |
| Portfolio Intelligence | `services/intelligence/portfolio.py` | concentration, correlation, drawdown |
| Capital Allocation | `services/intelligence/allocation.py` | position sizing, cash deployment |
| Opportunity Cost | `services/intelligence/opportunity_cost.py` | hold vs rotate comparison |
| Decision Graph | `services/decision_graph.py` | evidence→assumption→recommendation→outcome |
| Explainability | `services/explainability.py` | evidence + confidence assembly |

## 7. Data Contracts

- DTOs live in `app/ai/src/dto` and are Pydantic v2 models.
- Shared card shape: `AIInsightCardDTO` (`dto/ai_insight_dto.py`) — reused by all modules.
- Holdings/portfolio: `dto/zerodha_dto.py`. News: `dto/news_consolidated_dto.py`.
- New contracts must be additive; breaking a field requires a migration note and a
  version bump of the affected endpoint.

## 8. Testing Standards

- Backend: `pytest -q app/ai/tests` (use the project venv; system Python has no pytest).
- Frontend: `npm test` (vitest) in `app/client`.
- Network-triggering tests must be mocked (`respx`); never let a unit test hit a live API.
- Each engine ships with contract tests asserting evidence + confidence presence.
- CI runs both suites: `.github/workflows/backend-tests.yml`.

## 9. Commercial delivery lifecycle

The authoritative tasks and exit criteria live in
[`MASTER_TASK_TRACKER.md`](./MASTER_TASK_TRACKER.md). Athena follows a platform-first,
20-phase lifecycle:

0. Foundation & Audit
1. Architecture Refactoring
2. Core Infrastructure
3. Market Data Platform
4. Technical Analysis Engine
5. Fundamental Analysis Engine
6. News Intelligence Platform
7. RAG Platform
8. AI Recommendation Engine
9. Portfolio Intelligence
10. Backtesting Engine
11. Alerting & Automation
12. Evaluation Framework
13. Performance Optimization
14. Security Hardening
15. Observability
16. Testing
17. Production Readiness
18. Advanced AI Features
19. Commercial Release

Each phase must end with a working application and satisfy the global acceptance
criteria. Work proceeds in order unless a documented dependency, defect, or production
incident requires otherwise. Completed capabilities are mapped into the new lifecycle;
adopting this roadmap does not authorize rewriting working systems.

### 9.1 Evolution rules

- SQLite, local snapshots, Ollama, and current process boundaries remain the working
  baseline until a phase produces measured evidence and a migration plan.
- PostgreSQL, Redis, Qdrant, vLLM, and auxiliary local models are candidate
  implementations, not predetermined replacements.
- Infrastructure changes must be introduced behind stable interfaces with rollback and
  data-migration tests.
- CUDA is preferred for suitable AI inference. CPU owns orchestration and deterministic
  analytics unless measurement proves acceleration is beneficial.
- The NPU is opportunistic and must never be required for correctness.
- Cloud portability means deployability, not cloud AI dependency. Model inference remains
  local/private unless this specification is deliberately revised through an ADR.

### 9.2 Model benchmark candidates

The following are evaluation candidates, not pinned dependencies:

| Capability | Initial candidates |
| --- | --- |
| Primary reasoning | Qwen 3 Instruct, DeepSeek R1 Distill, suitable Llama Instruct releases |
| Embeddings | BAAI/bge-m3 |
| Reranking | BAAI/bge-reranker-large |
| Financial sentiment | FinBERT |
| OCR | Docling, PaddleOCR, with Tesseract fallback |
| Inference runtime | Ollama baseline; vLLM candidate; TensorRT-LLM only if compatible and beneficial |
| Quantization | AWQ or GPTQ when evaluation confirms acceptable quality |

Selection requires representative Athena evaluation sets and measurements for reasoning
quality, retrieval quality, latency, throughput, peak VRAM, sustained thermals, and
fallback behavior. Multiple models remain resident only when the measured VRAM budget
leaves safe headroom and improves end-to-end latency.

## 10. Acceptance criteria (global)

A subsystem is "done" only when: it lives in the correct layer; numbers are
deterministic; AI output is validated narration; every recommendation has evidence and
confidence; tests pass; the tracker and README are updated; and no existing API broke
without a migration path.
