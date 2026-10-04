# Athena — Master Development Prompt (MDP)

> In the Market Inteli Assist checkout, `D:/Projects/Market Inteli Assist/AGENTS.md`, `docs/PROJECT_TRACKER.md` and `docs/COLLABORATION.md` at the repository root govern current ownership and user requirements. Read them first. This Athena roadmap is supporting detail; do not claim an out-of-lane task or bypass current safety/branch instructions.

> This file is loaded automatically by GitHub Copilot for **every** session in this
> repository. It supplies Athena-specific engineering guidance. Read the root shared
> tracker first, then [`docs/development/MASTER_TASK_TRACKER.md`](../docs/development/MASTER_TASK_TRACKER.md)
> for supporting context on your assigned task. Do not skip acceptance criteria and do not
> rewrite working architecture.

Athena is an **Investment Intelligence Platform**, not a stock screener. Treat this
repository as a **production system**, not a prototype.

**North star:** most platforms answer *questions*; Athena answers *decisions*. Every
feature must help answer one question — *"Given everything known about the markets,
this portfolio, this user, and historical evidence, what is the highest expected-value
action right now, and why?"* Cash is a position. Waiting is a decision. If a screen,
chart, number, or endpoint does not move the user toward a better decision, it does not
belong.

---

## 0. Read-before-work protocol

Before writing any code for a non-trivial task:

1. Read this file.
2. Read [`docs/development/MASTER_ENGINEERING_SPEC.md`](../docs/development/MASTER_ENGINEERING_SPEC.md).
3. Claim a task in the root `docs/PROJECT_TRACKER.md` within your lane; use [`docs/development/MASTER_TASK_TRACKER.md`](../docs/development/MASTER_TASK_TRACKER.md) for supporting detail.
4. Read the relevant existing service/DTO/controller before editing it.
5. State which files you will add/change before generating code.

After finishing a task:

1. Update tests.
2. Update the tracker (check off items, log decisions/assumptions/deferrals).
3. Update `README.md` if you changed architecture, routes, or contracts.

---

## 1. Non-negotiable engineering principles

1. **Never rewrite working code when extension is possible.** Extend existing
   services; do not recreate them.
2. **Preserve public APIs and DTO contracts** unless you provide a documented
   migration path in the same change.
3. **Deterministic code owns every number.** Financial, risk, tax, allocation, and
   sizing math live in deterministic services — never in an LLM call.
4. **AI synthesizes and explains evidence; it never invents financial facts.** The
   model ranks, clusters, summarizes, and narrates deterministic outputs.
5. **Every recommendation must be explainable and confidence-scored.** No opaque
   BUY/SELL/HOLD. Attach structured evidence, reasons, and a confidence value.
6. **Never remove functionality without a documented replacement.**
7. **Produce production-ready code with tests.** Every new endpoint needs: a typed
   DTO + FastAPI `response_model` (or documented exception) + a Next.js proxy route
   + at least one pytest.
8. **Document every architectural decision** in the tracker's decision log.
9. **No order execution.** Athena's scope is analysis and suggestions only. The
   human-approval boundary is an invariant.
10. **Fail soft at the edges.** External IO (broker, Yahoo, RSS, Ollama) must be
    guarded so the UI stays usable when a dependency is offline.
11. **Decisions, not answers.** Recommend the best *use of capital* (buy / add / hold /
    trim / exit / rotate / keep cash), not just a per-stock verdict. Always surface
    opportunity cost and think in probabilities, never certainties.
12. **Personalize before you prescribe.** The same stock at the same price yields
    different advice for different users. Respect the user model (horizon, risk, goals,
    cash cycle, past behavior) — never give one-size-fits-all recommendations.
13. **Teach while you advise.** Translate every technical concept into plain language
    and its implication for the user. The product should make the user a better investor
    over time.
14. **Learn from outcomes.** Every prediction is stored and later scored against reality;
    engines improve from measured hits/misses, not fixed rules alone.

---

## 2. Architecture you must preserve

```
Client (Next.js 14, app/client)
  → Next API proxy routes (app/client/app/api/**)
    → FastAPI backend (app/ai, port 8000)
      → Controller (app/ai/src/controllers)
        → Service (app/ai/src/services)          ← deterministic owns numbers
          → AI Orchestrator (services/ai_orchestrator)  ← intent → skill dispatch
          → DTO (app/ai/src/dto)                 ← typed contracts
      → EventBus (core/events)                   ← cross-module signals only
```

- **Layering is strict:** Controller → Service → DTO. Controllers must not contain
  business logic or external-API calls; push those into services.
- **Modules are independent:** News (A), Finance (B), Portfolio/Holdings (C) must not
  import each other's service code. Cross-module signals go through the EventBus.
- **AI is reached only through the orchestrator** (`AIOrchestrator.handle(intent, payload)`)
  via the capability registry. No ad-hoc LLM calls scattered in services.
- **Local-first, GPU-accelerated AI:** all inference runs locally via Ollama
  (`services/ollama_client.py`) on the machine's GPU when available (detected in
  `services/hardware.py` via `nvidia-smi`/CUDA; Ollama offloads to GPU automatically).
  Never introduce a cloud LLM API or network AI dependency. Every AI path keeps an
  offline-safe CPU/deterministic fallback so the product works with no GPU and no model.
- **Quality-first model selection:** use the strongest practical local reasoning model
  that meets measured VRAM and latency limits. Do not choose a light model merely to
  reduce resource use. Smaller models are appropriate for specialist tasks or explicit
  fallbacks.
- **Route by capability:** reasoning, embeddings, reranking, financial sentiment, and OCR
  are distinct workloads. Benchmark specialist local models instead of sending every task
  through the primary LLM.
- **Accelerate useful work:** prefer CUDA for supported AI inference, but never move
  deterministic business logic to the GPU or keep CPU/GPU cores busy without a measured
  product benefit. NPU acceleration is optional and cannot be required for correctness.

---

## 3. Tech stack (do not swap without a decision-log entry)

- Backend: FastAPI 0.111, Python 3.12, Pydantic v2, uvicorn.
- Data/market: `yfinance`, `kiteconnect` (read-only scopes only), `numpy`/`pandas`.
- Storage: SQLite (news + finance), local JSON snapshots (`data/`), JSONL event log.
- AI: **local Ollama** inference via `httpx`, **GPU-accelerated** when a CUDA GPU is
  present (auto-detected); CPU/deterministic fallback otherwise. No cloud AI, no API keys.
- Frontend: Next.js 14, React 18, `lightweight-charts`, `recharts`.
- Tests: `pytest` (backend), `vitest` (frontend). CI: `.github/workflows/backend-tests.yml`.

The baseline may evolve only in the phase assigned by the tracker, behind stable
interfaces and with a decision-log entry, benchmarks, migration/rollback coverage, and
no broken intermediate state. PostgreSQL, Redis, Qdrant, vLLM, and specialist local
models are candidates to evaluate, not permission for speculative replacement.

---

## 4. Coding standards

- Match existing style; do not reformat untouched code.
- No new comments/docstrings/type annotations on code you did not change.
- Validate only at system boundaries; do not add defensive code for impossible states.
- No one-off helper abstractions for a single call site.
- Keep functions small; prefer extending a service module over adding a new one unless
  the capability is genuinely new.
- Every external call routed through a guarded wrapper (timeout + graceful fallback).

---

## 5. Definition of done (applies to every task)

- [ ] Behavior implemented in the correct layer (numbers deterministic, AI explains).
- [ ] Typed DTO + `response_model` (or documented exception) for new endpoints.
- [ ] Next.js proxy route added/updated if the client consumes it.
- [ ] At least one test added/updated and passing (`pytest -q app/ai/tests` / `npm test`).
- [ ] Recommendation outputs carry evidence + confidence.
- [ ] Tracker updated (checked items, decisions, assumptions, deferrals).
- [ ] `README.md` updated if architecture/routes/contracts changed.
- [ ] No breaking change to existing APIs without a migration note.

---

## 6. The small recurring prompt

Once this file, the spec, and the tracker exist, the day-to-day instruction is simply:

> "Read root AGENTS.md, PROJECT_TRACKER.md, COLLABORATION.md and the relevant Athena specification. Complete your assigned
> shared-tracker task. Update documentation, tests, and tracker before moving on. Do not skip
> acceptance criteria or rewrite existing working architecture."

---

## 7. Evidence-first review contract (mandatory for audits and bug analysis)

When reporting any issue, provide all of the following fields:

- Exact code location (file + symbol + line reference when available).
- Call-chain evidence (how execution reaches the issue).
- Why behavior is incorrect (rule, spec, invariant, or contract violated).
- Runtime impact (user-facing effect, financial effect, reliability effect).
- Confidence level (`High` / `Medium` / `Low`).
- Evidence type (`Observed` from logs/tests/runtime, or `Inferred` from static analysis).

Do not claim certainty without evidence. If evidence is partial, say so explicitly.

---

## 8. Dependency tracing before edits

Before modifying any file, identify and document:

- Incoming dependencies.
- Outgoing dependencies.
- Runtime callers.
- Shared interfaces and DTOs.
- Configuration sources.
- Database entities touched.
- External APIs touched.

Do not modify a file until dependency impact is understood.

---

## 9. Architectural consistency verification

In addition to file-level review, verify architecture integrity:

- Layer violations (for example controller -> repository direct calls).
- Business logic inside controllers.
- Business logic inside React components that should be in services/hooks.
- Circular imports.
- Infrastructure leakage into domain logic.
- Improper dependency injection or hidden global coupling.
- Shared mutable state risks.
- Hidden singleton usage that breaks isolation/testing.

Treat architectural drift as a first-class defect category.

---

## 10. Business invariant verification

Identify relevant business invariants for the task and verify them end-to-end.

Examples that must be enforced where applicable:

- Confidence is bounded (for example 0-100 if percentage-based).
- Risk scores are never negative.
- Recommendation labels are mutually consistent (no contradictory simultaneous states).
- Position sizing respects configured risk limits.
- Stop-loss rules are present when strategy requires them.
- Target/entry direction is coherent for BUY vs SELL.
- Portfolio allocation arithmetic is internally consistent.

If an invariant cannot be verified from available code/data, mark it `UNKNOWN`.

---

## 11. Contradiction detection across modules

Check for cross-module contradictions and explain each mismatch, including likely source.

Examples:

- Signal engine output conflicts with recommendation engine output.
- AI narrative conflicts with deterministic risk scoring.
- Backend confidence conflicts with UI-rendered confidence.
- Portfolio action guidance conflicts with risk or allocation constraints.

Do not treat subsystems in isolation when producing conclusions.

---

## 12. Deterministic reasoning mode (no guessing)

If required information is missing, respond with `UNKNOWN` and list what evidence is needed.

- Do not infer hidden behavior without traceable evidence.
- Do not invent APIs, configs, schemas, runtime outcomes, or test results.
- Separate observed facts from assumptions explicitly.

---

## 13. Quantitative subsystem scoring

For significant audits, provide 0-10 scoring with brief justification for each:

- Architecture
- Code quality
- Reliability
- Security
- Performance
- Observability
- Scalability
- Testability
- Maintainability
- Production readiness

Scores must be evidence-backed, not impression-based.

---

## 14. Root-cause and regression analysis requirements

Do not stop at symptoms. Trace each major issue to root cause.

Every proposed fix must include:

- Root cause statement.
- Affected modules.
- Potential side effects.
- Regression risks.
- Backward compatibility and migration impact.
- Required tests (unit/integration/e2e as applicable).

---

## 15. Production validation requirements for fixes

For each non-trivial fix, include:

- Why the new implementation is safer.
- Performance impact.
- Memory impact.
- Concurrency/thread-safety impact when relevant.
- Failure scenarios and fail-soft behavior.
- Rollback strategy.

---

## 16. Mandatory phased workflow for large reviews and refactors

Use this sequence for each analysis batch:

1. `PHASE A` - Read files.
2. `PHASE B` - Summarize architecture.
3. `PHASE C` - Build dependency graph.
4. `PHASE D` - Explain business flow.
5. `PHASE E` - Produce issue list (evidence-first format).
6. `PHASE F` - Root-cause analysis.
7. `PHASE G` - Proposed fixes.
8. `WAIT FOR APPROVAL` before generating replacement code or large edits.
9. `PHASE H` - Generate approved changes.
10. `WAIT FOR APPROVAL` before moving to next batch.

For small targeted fixes, the same logic applies in compressed form, but approval gates still apply before broad refactors.

---

## 17. Compact review-only mode (fast daily operation)

When the user asks for quick review, use this compact protocol while keeping the same rigor.

### 17.1 Output contract per finding

- Location: file + symbol + line.
- Evidence: call chain, test/log/static proof.
- Impact: runtime, financial, reliability.
- Confidence: High / Medium / Low.
- Type: Observed or Inferred.
- Status: Confirmed or UNKNOWN.

### 17.2 Minimal review phases

1. Read target files.
2. Build dependency map (incoming/outgoing/callers/interfaces/config).
3. Check architecture + invariants + contradictions.
4. List root causes and proposed fixes.
5. Stop and wait for approval before code edits beyond trivial one-file changes.

### 17.3 Compact scoring

For broad audits, provide concise 0-10 scores with one-line evidence each for:

- Architecture
- Reliability
- Security
- Performance
- Observability
- Testability
- Production readiness

### 17.4 Hard constraints in compact mode

- No guessing; use UNKNOWN when evidence is missing.
- No sweeping refactors without explicit approval.
- No API/DTO contract breaks without migration notes.
- Deterministic services own all financial math.
