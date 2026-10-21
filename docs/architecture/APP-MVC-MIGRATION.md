# Application-wide MVC migration ledger

This ledger covers the complete application surface, not only the Settings/Kite flow. The migration keeps each service as the owner of its domain and HTTP contract while applying the page/view → controller → service → DTO boundary consistently.

## Current inventory

Baseline: 12 October 2026, source tree used for the Docker MVC work cycle. The retired Wi-Fi login page and its two phone-access API modules are excluded from this inventory. The 21-22 October 2026 retirement deleted five unused web pages (audit, batches, ledger maintenance, session, settings), 47 unused web API route modules, five Server routes (including the F&O risk gate) and two Orchestrator routes; the counts below are after that deletion.

| Surface | Pages / route modules | HTTP handlers | Domain owner |
| --- | ---: | ---: | --- |
| Web Next.js pages | 15 | — | web client views |
| Web Next.js API | 0 pages | 9 across 8 route modules | Same-origin controllers; Server, Orchestrator, Tracker, or Insight Data owns the use case |
| AIAD Next.js web | 1 page | 2 handlers across 1 route module | AIAD |
| Server FastAPI | — | 128 declarations | Server |
| Orchestrator FastAPI | — | 139 declarations | Orchestrator |
| Trade Tracker FastAPI | — | 26 declarations | Tracker |
| Insight Data FastAPI | — | 35 declarations | Insight Data |
| **Total** | **16 pages** | **339 HTTP handlers** | **Five independently owned services** |

The Python count is the current explicit `@app.<method>` / `@router.<method>` route declaration inventory. A route can expose more than one HTTP method. The counts are guardrails for scope, not a target number of classes or folders.

## Page and API migration waves

| Wave | Surface | Target structure | Current state |
| --- | --- | --- | --- |
| 0 | All services | Record ownership, contracts, tests, and rollout boundaries in `MODULAR-ARCHITECTURE.md` | Architecture baseline written; code migration remains open |
| 1 | Settings credential save | Thin Next route controller; explicit credential request/response DTOs; server-only Server application service | Complete as part of the broker feature extraction; credential payloads are allowlisted and secrets never return to the browser |
| 2 | All broker and account routes | Broker feature client, server use cases, DTOs, and thin `/api/broker/**` controllers | All 10 route modules delegate to a shared controller and server service with response DTOs; T-712 tightens the Kite browser boundary with explicit response allowlists, generic token-completion failure text, and bounded no-store upstream timeouts. Its mocked regressions failed against the previous DTO/error mapping. Exact client validation is being rerun on the consolidated candidate. |
| 3 | Portfolio, Tracker, and trade pages/routes | Portfolio and personal-trades page views call feature clients; controllers map stable Tracker DTOs; Tracker services/repositories own trade state | T-713 moves the high-traffic Zerodha holdings proxy behind a portfolio controller, server service and HoldingDTO allowlist while preserving its eight-second cache, request coalescing, stale fallback, trace headers and source metadata. T-714 moves candle-storage report transport behind a service/controller and allowlisted report DTO while preserving warm/cold timeouts, its 20-second cache, and last-good offline fallback. T-715 moves offline-data status transport behind the same portfolio boundaries with allowlisted coverage/status DTOs and its 20-second last-good fallback. T-717 moves the read-only live-prices proxy behind a controller, server service and DTO, preserving the consumer contract and 20-second timeout while replacing raw exception text with a safe offline error. Old-route and DTO regressions cover mocked upstream behavior. Other portfolio, Tracker and trade layers remain uneven; migrate by feature with contract tests. |
| 4 | Market insight, charts, tickers, and research | Page composition, feature views and client services; boundary DTOs; Python use cases remain in their owning FastAPI services | Chart and Market News routes compose feature views. T-692 passed four responsive browser checks and two visual captures; T-693 passed two functional and six visual page checks; T-694 moves candle-history and ideas reads into the Chart feature client service. T-696 moves ticker-universe proxy orchestration behind a server service/controller/DTO boundary; its contracts passed and exact client precheck passed 1,333 Vitest, 245 Playwright, and 18 visual checks. T-697 moves scan status/run handling into the same feature layers. T-698 moves the allow-listed, read-only Market Insight relay behind a server controller/service/DTO boundary while preserving its request and cache contracts. T-699 moves per-symbol ticker analysis transport behind the ticker server service and controller while preserving the response body and status. T-700 moves the non-secret config-file reads for Market Insight context behind a server service/controller/DTO boundary. T-701 moves consolidated-news transport behind its server service/controller/DTO boundary while retaining the existing empty-list fallback. T-702 moves stock deep-dive transport behind a server service/controller/DTO boundary while preserving the upstream response. T-703 moves News proxy transport and last-good stale fallback behind its server service/controller/DTO boundary. T-704 moves portfolio-analysis caching, in-flight coalescing, trace metadata, and fallback handling into the portfolio-analysis server service with a response controller and DTO. Remaining ticker routes, research, and their API/service layers remain open |
| 5 | Finance, settings, shell, news, knowledge, audit, and operations pages/routes | Feature-by-feature controllers/services/DTOs and page/view compositions | Settings route now composes SettingsSwitch and a dedicated legacy view component. T-707 moves the read-only finance forecast route behind a controller, server service, and allowlisted DTO; its old inline-route guard failed on the original implementation, and the focused MVC/API-client regressions pass. T-709 moves finance accounts GET/POST behind a feature controller, server service, and request/response DTOs; its exact client gate passed. T-710 moves finance transactions GET/POST behind feature layers while preserving the account filter; exact client validation passed. T-711 moves salary-credit POST behind its feature controller, server service, and request/response DTOs; its regression failed against the old inline route, and focused boundary tests cover allowlisting, upstream status, timeout, malformed responses, and error redaction. Other pages and endpoint families remain open. |
| 6 | Server, Orchestrator, Tracker, Insight Data, and AIAD Python APIs | Thin FastAPI routers, Pydantic DTOs, service use cases, domain policies, and repositories/adapters | Existing `controllers/`, `dto/`, and `services/` packages are partial foundations; inventory-wide migration is open |
| 7 | Every migrated route/page | Behavior, authorization, failure/redaction, service contract, and mocked browser regressions; Docker build from the exact consolidated commit | Release acceptance not met |

## Migration rules

1. Keep each URL, HTTP method, request/response contract, status, access rule, and user-visible behavior stable unless a separately scoped product change requires otherwise.
2. Keep Next pages and route components small. Pages compose a feature view; feature views use client services/hooks; client code calls same-origin routes.
3. Keep Next route handlers and FastAPI routers as transport controllers. They parse and validate transport input, enforce access policy, invoke one use case, and map the result to a DTO and HTTP response.
4. Keep provider calls, orchestration, persistence, and calculations in the owning service/application layer. A browser page or controller does not become a second owner of domain state.
5. Use Pydantic schemas for Python boundaries and small allowlist DTOs for JavaScript boundaries. Never return secrets, internal paths, raw provider payloads, or persistence rows to the browser.
6. Move one feature or page per reviewable task. Add a test that fails on the old structure/behavior, run the owning regression and affected service gate, then build and verify the Windows Docker image before promotion.

## Completion tracking

The migration remains incomplete: waves 3–6 are still open, including the other web pages, the remaining Next.js API modules, AIAD, and all four Python service route inventories. The migration is complete only when all 16 pages and all 339 declared HTTP handlers are accounted for in their target layers, the ownership and contract tests pass, no page/controller owns business persistence or cross-service internals, and the exact consolidated source builds and serves in Windows Docker. This ledger must be updated as each feature batch passes its exact-commit validation; a design document or a single Kite flow does not count as application-wide completion.
