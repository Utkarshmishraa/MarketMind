# MarketMind modular application architecture

MarketMind should use a **modular, MVC-inspired layered architecture**. Classic MVC maps imperfectly to a Next.js App Router and to independently deployed Python services, so the project uses the same separation of responsibilities without forcing every language or service into one framework.

The architecture is incremental. Existing service ownership, public API contracts, storage, trading safeguards, and working pages remain in place while each feature is moved behind clear boundaries and protected by behavior tests.

## Current structure

The repository already has useful layers, but they are applied unevenly:

| Concern | Current implementation | Direction |
| --- | --- | --- |
| Page and view | Next.js App Router pages such as `mia/athena/app/client/app/settings/page.jsx`, plus shared and feature components under `components/` | Pages compose views and page state. Feature components own presentation. Pages do not call brokers or contain business rules. |
| HTTP controller | Next.js route handlers under `mia/athena/app/client/app/api/`, including `mia/athena/app/client/app/api/broker/kite/credentials/route.js` | Route handlers validate transport details, apply access policy, call one use case, and map its result to HTTP. |
| Client service | `mia/athena/app/client/lib/api-client.js` and shared transport helpers | Browser code calls same-origin Next.js endpoints. A feature client module may wrap those calls and map DTOs to view state. |
| Server service | Next.js server helpers and Python service modules | Services perform a use case and coordinate adapters. They do not render UI or depend on an HTTP response object. |
| DTO / schema | Python Pydantic types under `mia/athena/app/ai/src/dto/`; request models also exist beside some controllers | DTOs define validated input and output at a process or browser boundary. They are explicit allowlists, not persistence models. |
| Domain model and policy | Domain logic lives in service-owned Python packages such as `mia/orchestrator/ideas/`, `mia/trade_tracker/`, and `mia/signal_engine/` | Keep business rules with the service that owns them. Extract pure policies when that improves reuse and tests. |
| Persistence | Service-owned SQLite stores and repositories, including `mia/athena/app/ai/src/services/wealth_db.py` and Orchestrator storage modules | Persistence stays behind the owning service's repository or store. Use the established connection helpers and keep database records separate from API DTOs. |

The Next.js client is a browser-facing application and a same-origin API boundary; it is not another owner of Kite, Orchestrator, or Tracker state. Python processes remain separate services. For example, Athena owns Kite authentication, Orchestrator owns decisions and risk gates, Tracker owns trade lifecycle, and Insight data owns its read-only Kite-derived analytics. AIAD remains a separate advisory application.

## Responsibility rules

**Pages and views** (`app/**/page.jsx`, layouts, and components) render the route and collect user input. They call feature client functions and display explicit loading, stale, unavailable, and error states. They contain no broker calls, database access, risk policy, or hidden write behavior.

**Controllers** are transport adapters. A Next.js `app/api/**/route.js` or a Python FastAPI controller parses the HTTP request, checks authorization and request limits, invokes a service, and maps a result to an HTTP status and response DTO. Controllers do not own calculations, persistence, retry policy, or presentation formatting.

**Services** implement named application actions, such as saving broker credentials, loading positions, or recording a tracked trade. A service can coordinate domain policies and repositories, but it does not import React, `NextResponse`, FastAPI request objects, or another MarketMind service's private Python package.

**DTOs** are explicit, validated boundary shapes. They use the validation tools already present at that boundary (Pydantic for Python APIs and small explicit JavaScript validators where a client route currently uses plain JS). Input DTOs accept only the fields the use case needs. Output DTOs omit secrets, internal paths, database fields, and provider payloads that the caller does not need. Do not introduce a new validation dependency as part of a file move.

**Domain models and policies** represent concepts and rules owned by one service. They do not contain HTTP, React, browser storage, or infrastructure code. A DTO is not a domain model and neither is automatically a database row.

**Repositories and adapters** hide storage and external provider details from use cases. SQLite continues to use the repository's WAL and busy-timeout connection helpers. Kite credentials and access tokens remain server-side; the browser receives only safe confirmation and status fields.

## Target folder conventions

Use these as destinations for new code and gradual extraction; do not create empty folders or move entire packages merely to match a diagram.

```text
mia/athena/app/client/
  app/<route>/page.jsx                 # route composition / view entry
  app/api/<feature>/route.js           # HTTP controller
  features/<feature>/
    components/                         # feature views
    client/                             # same-origin API calls and hooks
    server/                             # server-only use cases and adapters
    dto/                                # validated boundary shapes
    domain/                             # feature-local pure policies/view models
  components/                           # genuinely shared UI
  lib/platform/                         # transport, auth, logging, configuration

mia/<service>/
  api/                                  # FastAPI controllers and app wiring
  dto/                                  # Pydantic request/response schemas
  services/                             # application use cases and provider adapters
  domain/                               # service-owned entities and pure policies
  repositories/                         # service-owned persistence
  tests/                                # tests next to the owning service
```

The Python tree is a destination convention, not a demand to relocate stable modules. Athena already has `mia/athena/app/ai/src/controllers/`, `mia/athena/app/ai/src/dto/`, and `mia/athena/app/ai/src/services/`. Orchestrator, Tracker, Insight data, and the signal engine can adopt the same vocabulary gradually while preserving their existing import paths and public HTTP contracts.

## Service and dependency boundaries

The dependency direction is:

```text
Page / View → Feature client → same-origin controller → application service
                                                     ↙              ↘
                                          domain policy        repository / adapter
```

For browser traffic, Next.js remains the same-origin controller and private-network gateway. Python service-to-service communication uses documented HTTP DTOs and configured service origins. Do not import Python code across service boundaries or have a browser page call a container API directly. Compose may change where a service listens, but it must not change who owns its data or decisions.

Shared code belongs in a small platform or contract module only when at least two owners need the same stable behavior. Do not make a generic base controller, universal service container, shared database model package, or cross-service dependency to avoid a few lines of duplication. Keep feature names and DTO versions explicit when changing a public contract.

## Migration sequence

1. Add or update a characterization test for one existing user-visible behavior and record the current API shape.
2. Extract boundary validation and response shaping into a DTO/schema module without changing the endpoint or UI.
3. Move orchestration and provider calls into one feature service; keep the controller responsible for HTTP and access checks.
4. Keep the page as a view by moving data loading and event actions behind a feature client/service while preserving its URL and visible behavior.
5. Run the feature unit tests, owning service tests, and mocked browser route test when UI behavior changes. Verify the Windows Docker build from that exact source commit.
6. Repeat one feature at a time. Split oversized service modules only when a testable responsibility has a clear owner; do not combine services or change trading rules as part of architecture work.

The first low-risk reference flow is Settings' Kite credential save: its page uses `mia/athena/app/client/lib/api-client.js`, while `mia/athena/app/client/app/api/broker/kite/credentials/route.js` is already the HTTP boundary and filters the upstream response. A follow-up implementation should extract request/response DTO mapping and the Athena call into a server-only feature service, preserving the current LAN refusal and ensuring neither API key nor secret is ever returned to the browser or logged.

## Required checks for each extraction

- A test demonstrates the old behavior or failure and the intended behavior with fixed fixtures.
- Controller tests cover invalid input, authorization/refusal, upstream failure, and safe response mapping as applicable.
- Service tests use fake provider/repository adapters; they never call live Kite or place, modify, or cancel orders.
- DTO tests verify required fields, unknown-field handling, and redaction of secret or internal data.
- UI behavior changes have mocked Playwright coverage at representative desktop and phone sizes; pure refactors retain the existing browser contract.
- Operational logs use `market_observability`; secrets, raw account responses, and credentials never enter logs, images, client bundles, or committed fixtures.
- Docker retains separate service containers, private API networking, health checks, and loopback-only host publication until a separately approved deployment design changes those controls.
