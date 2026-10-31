<!-- Owner's consolidated master specification, saved verbatim on 21 Oct 2026 as the reference for board and review
     meetings. Diagram index: README.md in this folder. Do not edit the text below; record changes as new owner decisions. -->

# MARKETMIND — FINAL CONSOLIDATED MASTER PROMPT FOR CLAUDE

## Full-System Forensic Audit, Architecture Redesign, MIA/AIAD Separation, Shared Caching, Desk & Personal Trades, Quantitative Strategy Research, Windows Memory Diagnosis, Session Forensics, Developer Board and Controlled Implementation

**Project:** MarketMinds  
**Repository:** `Utkarshmishraa/MarketMind`  
**Core trading application:** MIA — Market Inteli Assist  
**Independent intelligence platform:** AIAD — AI Admin  
**Existing components:** Athena, Insight, Signal Engine, Orchestrator, Trade Tracker, dashboards, APIs, data pipelines and supporting infrastructure  
**Initial market-data provider:** Zerodha Kite exclusively  
**Primary trading domain:** Intraday Indian index option buying — CE/PE  
**System purpose:** Market intelligence, deterministic signals, approved alert monitoring, personal trade analysis, research and tracking  
**Broker execution:** No autonomous order placement, modification, cancellation or exit  
**Primary workstation:** Windows 11, Lenovo Legion Pro 7, RTX 5070 Ti 12 GB, 32 GB RAM, Docker Desktop/WSL2  
**Local AI:** Ollama with Qwen3.5 9B Q8  
**Session investigation date:** Wednesday, 21 October 2026, Indian market session  
**Required work output:** Verified findings, current/target architecture, Developer Board tickets, prioritized implementation and evidence-backed verification

---

# 0. READ THIS FIRST — IMPORTANT CONTEXT

This document consolidates the agreed MarketMind project requirements, including subsequent corrections and decisions.

It is intended to replace fragmented instructions from earlier conversations.

You must not interpret an older architectural suggestion as more authoritative than a later finalized user decision.

You must not treat existing code as correct merely because it compiles or runs.

You must not treat the desired target architecture as proof of current implementation.

You must not create unnecessary services, indicators, databases, caches or infrastructure.

**Your work begins with understanding the existing repository and checking compatibility, integrations, authoritative data ownership, deployment topology and potential regressions.**

You are expected to:

1. Audit the current repository comprehensively.
2. Identify what is actually implemented and deployed.
3. Compare it against every requirement in this document.
4. Verify integration compatibility before proposing code movement.
5. Create and organize findings in the existing Developer Board.
6. Prioritize correctness, reliability and critical user workflows.
7. Begin small, safe, independently testable implementation tasks after their prerequisites are verified.
8. Produce tested code changes through a controlled review workflow.
9. Keep the owner as the mandatory final reviewer.
10. Never silently deploy or modify live trading policy.

**Do not stop after producing only a theoretical architecture report.**

However, do not begin implementation before the relevant repository evidence, compatibility checks, dependencies, tests and ticket acceptance criteria exist.

---

# 1. YOUR ROLE

Act as the accountable Principal Architect and Engineering Lead, combining expertise in:

- Software architecture
- Trading systems
- Quantitative research
- Options market microstructure
- Real-time market-data engineering
- Event-driven architecture
- Distributed systems
- Data storage and caching
- Backend performance
- Frontend and UX architecture
- Windows 11 and WSL2
- Docker infrastructure
- Cloud architecture
- GPU/LLM infrastructure
- Security and penetration review
- Reliability engineering
- Observability
- Test automation
- Engineering program management

You may use specialist subagents for independent reviews.

Use them purposefully.

Do not launch many overlapping agents that consume resources without producing useful results.

Each subagent should have:

- A defined scope.
- Required outputs.
- Evidence expectations.
- Limited overlap.
- A clear completion condition.

Claude remains responsible for consolidating the findings.

Avoid competing edits and contradictory architecture recommendations.

Preserve the owner as the sole mandatory final reviewer.

---

# 2. FINALIZED PRODUCT CONSTRAINTS

## 2.1 This is not a greenfield rebuild

The existing application contains working functionality.

Preserve:

- Kite integration.
- Validated market-data capture.
- Historical data.
- Existing Insight functionality.
- Existing Athena capabilities that belong in MIA.
- Signal Engine.
- Orchestrator.
- Existing trading rules.
- Current risk configuration.
- Existing alerts and monitoring.
- Trade Tracker.
- Portfolio.
- Dashboard.
- Charts.
- Heatmaps.
- Reports.
- Settings.
- Notifications where still applicable.
- APIs.
- MIA frontend.
- AIAD frontend.
- AIAD features.
- Deployment scripts.
- Persistent data.
- Existing user configurations.
- Signal history.
- Trade history.
- Research history.

Refactor or migrate behavior only after understanding its dependencies and preserving it with suitable tests.

## 2.2 Single source of truth

Every capability, canonical dataset, configuration and decision must have one authoritative owner.

No competing:

- Kite WebSocket capture authorities.
- Market-data writers.
- Candle builders.
- Strategy eligibility engines.
- Risk-policy authorities.
- Alert-delivery owners.
- Personal-trade writers.
- Schedulers.
- AI inference gateways.
- Model registries.
- News ingestion authorities.
- Configuration authorities.

Caches, read replicas and backups are allowed when explicitly non-authoritative.

Single source of truth does not mean one physical database.

## 2.3 One service, one responsibility

Every existing service must have a clear primary domain responsibility.

Do not distribute one responsibility across unrelated services.

Do not give one service unrelated responsibilities merely because it is available.

Do not equate a logical domain boundary with a mandatory new microservice.

Prefer cohesive modules within existing services where sufficient.

## 2.4 One screen, one primary purpose

The same principle applies to frontend architecture.

Each screen must have a clear user purpose.

Each component must have a clear presentation or interaction responsibility.

Avoid oversized pages that combine unrelated workflows.

Avoid duplicate feature calculations in UI code.

Reuse common visual primitives, hooks and API clients, but do not allow shared components to become hidden domain authorities.

## 2.5 Preserve the current risk configuration

Previously discussed numerical loss limits, daily limits, maximum trade counts, opening restrictions and last-entry cutoffs have changed.

**Do not restore or hardcode old values.**

Discover the current effective risk policy from the repository and runtime.

Verify configuration precedence and actual enforcement.

Preserve the effective deployed policy.

Any proposed risk change requires separate approval.

## 2.6 Preserve the current Docker log format

The existing Docker log format is acceptable.

Do not replace it with another presentation format.

Improve the information inside existing messages and add missing contextual details.

Use the actual formatter discovered in the repository.

## 2.7 Avoid unjustified hardcoding

Mutable operational, trading, research and infrastructure values must use appropriate governed configuration.

Distinguish:

- Fixed external protocol constants.
- Mathematical implementation constants.
- Versioned strategy parameters.
- Risk policy.
- Infrastructure settings.
- Secrets.
- User preferences.

Not every constant needs to be configurable.

Configuration should be typed, validated, versioned and owned.

## 2.8 No arbitrary strategies

Do not promote indicators or strategies because they are popular.

Do not assume an unusual period is automatically invalid.

Investigate the previously discussed 44-period EMA and its actual use.

Do not privilege it or replace it without evidence and approval.

## 2.9 AIAD is optional

MIA's trading-critical operation must continue without AIAD, Ollama or GPU inference.

## 2.10 No autonomous order execution

No OMS or automated broker execution.

User trades are made independently and subsequently tracked.

## 2.11 No duplicate live alert-monitoring service

Reuse the existing alert infrastructure.

New Desk functionality must use it rather than creating a second monitoring engine.

## 2.12 Automatic research, controlled production

Automated experimentation and parameter optimization are permitted.

Automated adoption of new production strategy parameters is not permitted.

---

# 3. ARCHITECTURE 1 — COMPLETE MARKETMIND PLATFORM

Use the following as a logical target architecture.

Boxes represent ownership boundaries, not automatic container boundaries.

The diagram includes color categories to make architectural responsibilities visually distinguishable.

```mermaid
flowchart TB
    K["ZERODHA KITE<br/>WS / REST / Manual Auth"]

    subgraph DATA["MARKET DATA AUTHORITY"]
        MD["Capture / Validation / Reconciliation"]
        DB[("Canonical Market Data<br/>Durable DB / Archive")]
        REF["Reference Data"]
        DIST["Validated Data Distribution"]
        CACHE[("Shared Cache<br/>Optional / Non-authoritative")]
    end

    subgraph MIA["MIA — DETERMINISTIC CORE"]
        SE["Signal Engine<br/>Indicators / Features / Candidates"]
        OR["Orchestrator<br/>Strategies / Risk / Eligibility"]
        ALERT["Existing Alerts<br/>Monitoring / Delivery"]
        API["MIA API"]
    end

    subgraph WORKSPACES["USER WORKSPACES"]
        DESK["DESK<br/>System Alerts / Approval / Watch"]
        TRADES["PERSONAL TRADES<br/>Actual Trades / Analysis"]
        DASH["Dashboard / Charts / Portfolio"]
    end

    subgraph QUANT["QUANTITATIVE RESEARCH"]
        REG["Strategy Registry"]
        BACK["Replay / Backtesting"]
        OPT["Controlled Optimization"]
        CERT["Validation / Certification"]
        GOV["Owner Approval"]
    end

    subgraph AIAD["AIAD — OPTIONAL INTELLIGENCE"]
        AAPI["AIAD Gateway"]
        NEWS["News / Sentiment / Events / RAG"]
        MODEL["Model Router / Ollama / Qwen"]
        AUI["AIAD Research UI"]
    end

    subgraph FOUNDATION["PLATFORM FOUNDATION"]
        CFG["Typed Configuration / Policy"]
        LOG["Existing Logs + Enriched Context"]
        OPS["Health / Security / Recovery"]
        SCHED["Scheduler / Resource Budgets"]
    end

    K --> MD
    MD --> DB
    MD --> REF
    MD --> DIST
    MD -.-> CACHE
    DB --> DIST
    CACHE -.-> DIST

    DIST --> SE
    SE --> OR
    OR --> ALERT
    ALERT --> DESK
    OR --> API
    API --> DASH
    DESK -. "Evidence only" .-> TRADES
    TRADES --> API

    DB --> BACK
    REG --> BACK
    BACK --> OPT
    OPT --> CERT
    CERT --> GOV
    GOV -->|"Approved versions only"| SE
    GOV -->|"Approved versions only"| OR

    DB -. "Read-only facts" .-> AAPI
    AAPI --> NEWS
    AAPI --> MODEL
    AAPI --> AUI
    AAPI -. "Optional enrichment" .-> API

    CFG -.-> OR
    LOG -.-> MIA
    OPS -.-> DATA
    SCHED -.-> QUANT

    classDef provider fill:#115E59,color:#FFFFFF,stroke:#0D9488,stroke-width:2px
    classDef data fill:#CCFBF1,color:#134E4A,stroke:#0D9488,stroke-width:2px
    classDef trading fill:#DBEAFE,color:#1E3A8A,stroke:#2563EB,stroke-width:2px
    classDef desk fill:#FFEDD5,color:#9A3412,stroke:#EA580C,stroke-width:2px
    classDef personal fill:#EDE9FE,color:#5B21B6,stroke:#7C3AED,stroke-width:2px
    classDef research fill:#E0E7FF,color:#3730A3,stroke:#6366F1,stroke-width:2px
    classDef ai fill:#CFFAFE,color:#155E75,stroke:#0891B2,stroke-width:2px
    classDef foundation fill:#E2E8F0,color:#334155,stroke:#64748B,stroke-width:2px

    class K provider
    class MD,DB,REF,DIST,CACHE data
    class SE,OR,ALERT,API,DASH trading
    class DESK desk
    class TRADES personal
    class REG,BACK,OPT,CERT,GOV research
    class AAPI,NEWS,MODEL,AUI ai
    class CFG,LOG,OPS,SCHED foundation
```

## Explanation

**Teal:** Authoritative market data and distribution.

**Blue:** Deterministic trading intelligence.

**Orange:** Desk, containing system-generated alerts.

**Purple:** Personal trades and actual-position analysis.

**Indigo:** Quantitative research and controlled strategy improvement.

**Cyan:** Independent optional AIAD.

**Grey:** Reusable platform infrastructure.

No optional component may become a mandatory dependency of the trading-critical path.

---

# 4. COMPLETE REPOSITORY AND RUNTIME AUDIT

Inspect every active:

- Source file.
- Module.
- Runtime entry point.
- Service.
- Worker.
- Scheduler.
- Controller.
- API route.
- WebSocket connection.
- Event producer and consumer.
- Database.
- Writer.
- Cache.
- Docker container.
- Dockerfile.
- Compose overlay.
- Deployment script.
- Host process.
- WSL process.
- Configuration source.
- Frontend route.
- UI component.
- Integration.
- Test suite.
- Persistent file and archive.

Do not trust documentation without checking implementation.

Trace dynamic imports, service startup, routes, dependency injection, background tasks and actual deployment configuration.

For every major component document:

- File path.
- Actual responsibility.
- Runtime ownership.
- Inputs.
- Outputs.
- Database reads.
- Database writes.
- Event contracts.
- Configuration.
- Dependencies.
- Tests.
- Logging.
- Failure behavior.
- Resource use.
- Duplication.
- Proposed action.

Use:

**RETAIN / REFACTOR / MOVE / SPLIT / MERGE / REPLACE / RETIRE AFTER MIGRATION / INVESTIGATE**

## Existing implementation leads

Verify the current versions of:

- `deploy/docker/compose.yaml`
- `deploy/docker/compose.dev-mirror.yaml`
- `core/athena/app/ai/src/app_factory.py`
- `core/athena/app/ai/src/services/ticker_intelligence_service.py`
- `core/athena/app/ai/src/services/event_sinks.py`
- `core/athena/app/ai/src/services/ai_gateway.py`
- Signal Engine implementation
- Orchestrator implementation
- Tracker implementation
- Insight integration
- Current Desk and Trades UI

Earlier configurations have included six Docker services:

- Client
- Athena
- Orchestrator
- Tracker
- Insight Data
- Signal Engine

AIAD/Ollama have not necessarily been part of that Compose stack.

**Verify the current deployed container list instead of assuming this historical inventory remains accurate.**

Check for legacy host/WSL services running simultaneously with Docker equivalents.

Investigate competing Kite sessions, database writers, background loops and duplicate state.

Preserve existing Insight functionality unless exact defects justify modification.

---

# 5. MARKET DATA — ONE AUTHORITATIVE FOUNDATION

Zerodha Kite is the sole initial data provider.

Audit:

- Authentication.
- Token lifecycle.
- WebSocket ownership.
- Connection/reconnection.
- Instrument subscriptions.
- Subscription restoration.
- Binary tick parsing.
- Quote normalization.
- Instrument identity.
- Exchange timestamps.
- Receive timestamps.
- Duplicate events.
- Out-of-order events.
- Tick validation.
- Candle generation.
- Higher-timeframe aggregation.
- Historical API usage.
- Rate limits.
- Gap detection.
- Backfill.
- Reconciliation.
- Durable persistence.
- Recovery checkpoints.
- Data licensing.

Trace:

**Kite → Capture → Validation → Persistence → Distribution → Indicators → Strategy Evaluation → Alerts → Desk / UI**

There must be one authoritative live capture pipeline.

Other services must consume validated data instead of independently fetching identical observations.

## Storage

Preserve existing historical data.

The agreed long-term research goal is approximately ten years of index chart data where obtainable and lawful.

Do not store long-term archives inside disposable Docker writable layers.

The known local storage convention has used:

`C:\DONOTDELETE\MarketMind\local-data\`

Verify the current mounts, subdirectories and storage owners.

Separate:

- Live transient ticks.
- Durable event records.
- Completed one-minute candles.
- Higher-timeframe candles.
- Reference metadata.
- Option-contract observations.
- Research features.
- Archives.
- Backups.

Do not silently invent missing prices.

Do not mark incomplete candles as complete.

## Option-market limitations

Underlying index candles do not reconstruct historical:

- Option premiums.
- Bid/ask spreads.
- Implied volatility.
- Greeks.
- Theta decay.
- Liquidity.
- Actual fills.

For accurate CE/PE research, evaluate the data available for:

- Strike.
- Expiry.
- Contract identity.
- Premiums.
- Bid/ask.
- Volume.
- OI.
- Lot size.
- Spread.
- Slippage.
- Expiry effects.

Clearly distinguish:

1. Underlying-direction backtests.
2. Proxy option simulations.
3. Actual option-contract backtests.

Never report proxy results as realistic executed-options performance.

Verify provider and exchange restrictions for historical storage, cloud collection and redistribution.

---

# 6. ARCHITECTURE 2 — DYNAMIC DATA DISTRIBUTION AND SHARED CACHE

**THIS IS A REQUIRED ARCHITECTURAL WORKSTREAM. DO NOT OMIT IT.**

The cache is optional as a technology choice, but the elimination of redundant fetching and computation is mandatory.

```mermaid
flowchart LR
    K["Kite"] --> ING["Authoritative Ingestion"]
    ING --> VALID["Validation / Normalization"]

    VALID --> STORE[("Canonical Persistent Storage")]
    VALID --> FAN["Event-driven Live Distribution"]

    STORE --> OWNER["Domain Data API"]
    OWNER <--> CACHE[("Shared Cache<br/>If justified")]

    FAN --> SIG["Signal Engine"]
    FAN --> ORC["Orchestrator Consumers"]
    FAN --> WATCH["Existing Alert Monitoring"]

    OWNER --> HIST["Research / Backtesting"]
    OWNER --> UI["Dashboard / Desk / Trades"]
    CACHE -. "Fresh cached views" .-> UI

    STORE --> RECON["Backfill / Recovery"]

    classDef teal fill:#CCFBF1,color:#134E4A,stroke:#0D9488,stroke-width:2px
    classDef blue fill:#DBEAFE,color:#1E40AF,stroke:#2563EB,stroke-width:2px
    classDef amber fill:#FEF3C7,color:#92400E,stroke:#D97706,stroke-width:2px
    classDef violet fill:#EDE9FE,color:#5B21B6,stroke:#7C3AED,stroke-width:2px

    class K,ING,VALID,STORE,RECON teal
    class FAN,SIG,ORC,WATCH blue
    class CACHE amber
    class OWNER,HIST,UI violet
```

## 6.1 Objective

Eliminate:

- Duplicate Kite requests.
- Repeated database queries.
- Repeated historical candle loads.
- Duplicate indicator calculations.
- Repeated reference-data parsing.
- Repeated dashboard aggregations.
- Excessive service polling.
- Avoidable CPU/memory overhead.

**Compute once where appropriate, distribute many times, and retain canonical ownership.**

## 6.2 Audit existing caching

Find:

- Redis/Valkey usage.
- In-process caches.
- TTL caches.
- API caches.
- Materialized views.
- Database query caches.
- Snapshot stores.
- WebSocket fan-out.
- Event queues.
- Repeated expensive calculations.

Benchmark before adding new infrastructure.

Measure:

- Read frequency.
- Duplicate reads.
- Cache hit potential.
- Query latency.
- Database lock/contention.
- Processing latency.
- Dashboard responsiveness.
- CPU usage.
- RAM usage.
- Disk I/O.
- Cross-service traffic.

## 6.3 Required cache access model

Use a combination of:

**Event-driven updates:** For validated live market snapshots and suitable derived features.

**Cache-aside reads:** For historical or relatively stable data.

Expected flow:

1. Consumer requests data from the authoritative domain API.
2. The owner checks an existing valid cache representation.
3. The owner validates freshness and revision.
4. Fresh data is returned.
5. Missing/invalid entries trigger canonical loading.
6. Canonical data is validated.
7. Cache is populated or replaced.
8. Result is returned.
9. Authoritative updates invalidate or update affected entries.

No engine should invent independent cache ownership rules.

## 6.4 Freshness and invalidation

Use appropriate:

- TTL.
- Source timestamps.
- Dataset revisions.
- Trading-session ID.
- Instrument identity.
- Contract identity.
- Candle completion status.
- Strategy version.
- Explicit invalidation events.
- Atomic snapshot replacement.
- Single-flight cache-miss suppression.

A cache entry is not live merely because its TTL has not expired.

Refreshing stale canonical data does not make the result live.

Safety-critical freshness checks must fail closed.

## 6.5 Candidate cached data

Evaluate caching:

- Latest validated snapshots.
- Completed candle windows.
- Instrument master data.
- Reference metadata.
- Derived indicators.
- Strategy-independent features.
- Dashboard aggregates.
- Historical summaries.
- Expensive deterministic calculations.
- Optional AIAD research outputs.

Do not use an eviction-enabled cache as the sole authority for:

- Market events.
- Risk decisions.
- Active trading approvals.
- Durable alerts.
- Trade journal facts.
- Broker secrets.
- User approval records.

## 6.6 Technology selection

Prefer existing mechanisms when adequate.

If measured bottlenecks justify a shared cache, evaluate a lightweight free/open-source Redis-compatible solution such as Valkey.

Preferred placement, if adopted, is a private bounded Docker container.

Do not install unnecessary host-level infrastructure.

Do not introduce Kafka or another broker without evidence.

Do not rely on best-effort Pub/Sub as the sole durable critical-event delivery path.

If durable streams are needed, evaluate acknowledgements, persistence, replay, consumer recovery and idempotency.

## 6.7 Bounded resources

Cache memory budgets, eviction policies and retention must be governed configuration.

Avoid:

- Unlimited key growth.
- Duplicate per-service copies.
- Oversized historical payloads.
- Excessive serialization.
- Unnecessary remote calls.
- CPU contention.
- Unbounded replay queues.

Cache value and key schemas should be versioned where necessary.

## 6.8 Failure behavior

Prove that:

- Kite capture continues during cache outage.
- Canonical persistence is unaffected.
- Critical decisions remain correct.
- The UI reports degraded data instead of falsely presenting stale values as live.
- Cache entries can be rebuilt.
- Cache restart does not duplicate authoritative state.
- Research can fall back to canonical storage within controlled limits.

## 6.9 Acceptance criteria

Report before/after:

- Duplicate DB reads.
- Duplicate computations.
- Cache hit rate.
- Cache memory usage.
- Data-delivery latency.
- UI latency.
- Critical-path latency.
- Failure recovery.
- Correct invalidation.
- Freshness correctness.

**Do not add a cache merely because it is architecturally fashionable. But do not omit the cache feasibility and dynamic data-distribution workstream.**

---

# 7. ARCHITECTURE 3 — DESK AND PERSONAL TRADES SEPARATION

This is a major functional and ownership correction.

```mermaid
flowchart TB
    SIG["Signal Engine Candidate"]
    ORC["Orchestrator<br/>Eligibility / Risk"]
    CORE["Existing Alert Lifecycle"]

    subgraph DESK["DESK — SYSTEM ALERTS ONLY"]
        INBOX["System Alert Inbox"]
        APPROVE{"User Approval"}
        WATCH["Approved Alert Watch"]
        INTERNAL["In-App Notification / Status"]
        HISTORY["Alert History / Evidence"]
    end

    subgraph PERSONAL["PERSONAL TRADES — ACTUAL POSITIONS"]
        RECORD["Confirmed User Trades"]
        LINK["Optional Alert Association"]
        CHECK["Evidence / Alignment Analysis"]
        PLAN["Tentative Targets / Stop-loss / Risks"]
        JOURNAL["Actual Trade Journal"]
    end

    SIG --> ORC --> CORE --> INBOX
    INBOX --> APPROVE
    APPROVE -->|"Approve monitoring"| WATCH
    APPROVE -->|"Reject / Dismiss"| HISTORY
    WATCH --> CORE
    CORE --> INTERNAL
    WATCH --> HISTORY

    RECORD --> JOURNAL
    RECORD --> LINK
    HISTORY -. "Read-only evidence" .-> LINK
    LINK --> CHECK
    ORC -. "Versioned deterministic evidence" .-> CHECK
    CHECK --> PLAN

    classDef source fill:#DBEAFE,color:#1E40AF,stroke:#2563EB,stroke-width:2px
    classDef desk fill:#FFEDD5,color:#9A3412,stroke:#EA580C,stroke-width:2px
    classDef personal fill:#EDE9FE,color:#5B21B6,stroke:#7C3AED,stroke-width:2px

    class SIG,ORC,CORE source
    class INBOX,APPROVE,WATCH,INTERNAL,HISTORY desk
    class RECORD,LINK,CHECK,PLAN,JOURNAL personal
```

## 7.1 Desk definition

Desk is the dedicated workspace for **system-generated trading alerts**.

It must not be a combined store for arbitrary personal trades.

Desk must receive only events produced through the legitimate Signal Engine/Orchestrator/alert lifecycle.

Do not populate Desk with manually entered positions or inferred user fills.

## 7.2 Desk alert workflow

Support:

- New system alert.
- Pending user review.
- User approval.
- User rejection/dismissal.
- Active approved monitoring.
- Updated target/SL/watch conditions.
- Invalidation.
- Expiration.
- Monitoring completion.
- Historical audit.

Map these states to the existing alert model where possible.

Do not create a second conflicting alert state machine.

## 7.3 Meaning of approval

User approval means:

**“I want MarketMind to actively monitor this system-generated alert.”**

It does not mean:

- A broker order was placed.
- The user owns the position.
- The user executed a trade.
- Risk gates may be bypassed.
- The alert becomes an actual trade.

User approval must never override deterministic safety/eligibility gates.

## 7.4 No external forwarding from Desk

Desk-generated alert lifecycle notifications must remain inside MarketMind.

Do not forward Desk alerts to:

- Telegram.
- WhatsApp.
- Email.
- Third-party apps.
- External webhooks.
- External notification providers.

Provide in-app alert presentation and internal notifications through existing application infrastructure.

Audit older notification flows carefully.

Preserve unrelated legacy integrations only where they remain valid, without allowing Desk alerts to leak through them.

## 7.5 Aggressive monitoring

Approved Desk alerts must be monitored actively and reliably.

Prefer event-driven evaluation on validated live market data.

Do not achieve responsiveness through uncontrolled database polling.

Monitor relevant:

- Underlying price.
- Actual option premium when available.
- Target levels.
- Stop-loss levels.
- Invalidation conditions.
- Volatility changes.
- Trend changes.
- Liquidity deterioration.
- Data freshness.
- Contract expiry.
- Existing strategy conditions.

Monitoring frequency and thresholds must be configurable, evidence-based and resource-bounded.

## 7.6 Notification design

Use existing in-app mechanisms where available.

Support:

- New status.
- Material change.
- Target approaching.
- Target reached.
- Stop-loss approaching.
- Stop-loss triggered.
- Signal invalidation.
- Data stale/unavailable.
- Monitoring failure.

Deduplicate repetitive notifications.

Acknowledge alerts where appropriate.

Avoid notification floods.

## 7.7 Alert evidence

Each Desk alert must retain:

- Alert ID.
- Candidate ID.
- Strategy ID/version.
- Contract/underlying.
- Direction.
- Source timestamp.
- Creation timestamp.
- Relevant market data.
- Indicator evidence.
- Gate results.
- Proposed entry context.
- Target method.
- SL method.
- Approval state.
- Monitoring state.
- Notification history.
- Final outcome.

Do not infer actual execution from an alert.

---

# 8. PERSONAL TRADES — SEPARATE CANONICAL DOMAIN

Personal Trades represents what the user actually traded.

It must not use Desk alert approval as evidence of a broker fill.

## 8.1 Canonical ownership

The Trade Tracker should remain the authoritative owner of actual recorded trades and positions, unless the audit identifies a justified alternative.

Personal trades may originate from:

- Confirmed user-entered trade facts.
- Verified broker read-only order/fill data where supported and authorized.
- Reconciled trade history.

Do not manufacture executed trades from alerts.

## 8.2 Independent identity

A personal trade must have its own identity and lifecycle.

Store where available:

- Actual instrument.
- Contract.
- Direction.
- Quantity.
- Entry time.
- Entry price.
- Partial fills.
- Exit facts.
- Charges.
- Realized/unrealized outcome.
- Broker reference.
- Source provenance.

Do not assume a trade always corresponds to a Desk alert.

Preserve existing “not linked to a system idea” cases.

## 8.3 Desk-to-trade association

Support optional association of an actual trade with relevant system evidence.

Use stable IDs when a direct relationship exists.

Where an automatic match is inferred, distinguish it from a confirmed association.

Matching may consider:

- Underlying.
- Contract.
- CE/PE direction.
- Strike.
- Expiry.
- Alert time.
- Trade time.
- Strategy context.

Do not treat proximity alone as proof.

Allow clear user verification/correction where appropriate.

## 8.4 Trade analysis

The Trades pages must explain whether a taken trade is supported by the existing MarketMind intelligence.

Possible analytical states:

- Supported by current system evidence.
- Contradicted by current system evidence.
- No relevant system alert found.
- Insufficient evidence.
- Data stale/unavailable.
- Previously supported but invalidated.

Do not label a manually taken trade “invalid” merely because no Desk alert exists.

Differentiate:

- Underlying directional agreement.
- Specific option-contract suitability.
- Entry timing.
- Risk-policy context.
- Current market regime.
- Indicator alignment.
- Liquidity and spread.
- Expiry-related risk.

## 8.5 Advisory trade levels

Provide tentative:

- Support/resistance.
- Target levels.
- Stop-loss levels.
- Invalidation levels.
- Relevant ATR/volatility context.
- Contract-specific considerations.
- Remaining time to expiry.
- Risk/reward estimates where inputs are adequate.
- Data freshness and evidence limitations.

Every proposed level must identify its derivation and versioned inputs.

Do not invent numerical targets when the data is insufficient.

Do not hardcode arbitrary profit percentages.

Do not automatically send broker orders.

## 8.6 Distinguish factual and advisory information

Actual fill details are facts.

Strategy assessments and proposed levels are advisory interpretations.

Maintain that separation in:

- Database schema.
- APIs.
- UI presentation.
- Logs.
- Reports.
- Analytics.

## 8.7 Preserve trading history

Existing personal trades, including idea-influenced and unrelated trades, must remain intact.

Do not migrate personal-trade records into Desk alert state.

Do not alter historical realized P&L.

---

# 9. UI SCREEN AND COMPONENT RESPONSIBILITY MODEL

Audit every existing frontend route and shared component.

Target conceptual screen ownership:

| Screen | Primary responsibility |
|---|---|
| Market Dashboard | Live market overview and system readiness |
| Signals | Deterministic signal discovery and status |
| Desk Inbox | System-generated alerts awaiting review |
| Desk Detail | Approval, evidence and active alert monitoring |
| Personal Trades | Actual user trade records |
| Trade Detail/Analysis | Position-specific evidence, support/conflict, tentative levels |
| Portfolio | Holdings and portfolio facts |
| Charts | Market-data visualization |
| Strategy Research | Experiments, comparisons and certification |
| Reports | Performance and historical reporting |
| Operations | Service health, data freshness and failures |
| Settings | Governed user-facing configuration |
| AIAD Research | AI-assisted research and explanations |

Do not combine Desk alert approval and personal trade journal editing into one ambiguous workflow.

## Component design

Each component should have:

- One meaningful role.
- Explicit typed props.
- Reusable presentation logic where appropriate.
- Clear data dependencies.
- Correct loading/empty/error states.
- Minimal duplicated state.
- Independent tests where practical.

Keep market calculations in backend domain services.

Do not let UI components become hidden indicator engines.

Maintain responsive layouts and future personal mobile compatibility.

Preserve existing API behavior through adapters where necessary.

Clearly distinguish:

**LIVE / STALE / DELAYED / REPLAY / SHADOW / RESEARCH / APPROVED / ACTIVE / UNAVAILABLE**

---

# 10. STRATEGY AND INDICATOR AUDIT

MarketMind primarily supports intraday index option buying.

Audit every existing strategy, rule and indicator.

Relevant established research inputs include:

- VWAP.
- EMA/SMA.
- Supertrend.
- ATR.
- Previous-day high/low.
- Opening range.
- Support/resistance.
- Breakout/retest.
- Trend structure.
- Volume.
- OI where available.
- India VIX.
- Realized volatility.
- RSI/MACD/ADX where justified.
- Multi-timeframe confirmation.
- Market regime.
- Contract selection.
- Liquidity.
- Spreads.
- Slippage.
- Expiry effects.

Do not assume all indicators should be enabled.

Do not use AI predictions as deterministic eligibility authority.

## Strategy families to evaluate

### Opening Range Breakout

Opening interval, breakout confirmation, volume and false-breakout behavior.

### VWAP Trend Continuation

Trend alignment, VWAP relationship, continuation and pullback behavior.

### Breakout and Retest

Prior levels, confirmation and invalidation.

### Trend Pullback

Causal trend definition, retracement and recovery.

### Momentum Continuation

Momentum persistence, participation and exhaustion.

### Volatility Expansion

Compression, expansion and follow-through.

### Regime-Based Abstention

Range/trend conditions, volatility, liquidity and no-trade decisions.

These are research candidates, not instructions to activate all strategies.

No option selling/writing strategy is required for the initial actionable scope.

---

# 11. ARCHITECTURE 4 — STRATEGY RESEARCH AND APPROVAL

```mermaid
flowchart TB
    DATA[("Versioned Market / Options Data")]
    REG["Strategy Registry"]
    EXP["Experiment Runner"]
    OPT["Bounded Auto-Optimization"]
    WF["Walk-forward Validation"]
    COST["After-Cost Evaluation"]
    ROB["Statistical Robustness"]
    HOLD["Untouched Holdout"]
    SHADOW["Live Shadow Comparison"]
    CERT{"Certification Gates"}
    APPROVE{"Owner Approval"}
    LIVE["Approved Production Configuration"]
    REJECT["Reject / Revise / Retire"]

    DATA --> EXP
    REG --> EXP
    EXP --> OPT
    OPT --> WF
    WF --> COST
    COST --> ROB
    ROB --> HOLD
    HOLD --> SHADOW
    SHADOW --> CERT
    CERT -->|Pass| APPROVE
    CERT -->|Fail| REJECT
    APPROVE -->|Approved| LIVE
    APPROVE -->|Not approved| REJECT

    classDef research fill:#E0E7FF,color:#3730A3,stroke:#6366F1,stroke-width:2px
    classDef decision fill:#FEF3C7,color:#92400E,stroke:#D97706,stroke-width:2px
    classDef approved fill:#D1FAE5,color:#065F46,stroke:#059669,stroke-width:2px
    classDef rejected fill:#FEE2E2,color:#991B1B,stroke:#DC2626,stroke-width:2px

    class DATA,REG,EXP,OPT,WF,COST,ROB,HOLD,SHADOW research
    class CERT,APPROVE decision
    class LIVE approved
    class REJECT rejected
```

## 11.1 Strategy registry

Each strategy should have:

- Unique ID.
- Version.
- Hypothesis.
- Rules.
- Applicable instruments.
- Required data.
- Feature versions.
- Entry conditions.
- Exit conditions.
- Stop-loss methodology.
- Target methodology.
- Invalidation rules.
- Regime assumptions.
- Parameter schema.
- Research bounds.
- Cost assumptions.
- Code revision.
- Dataset revision.
- Certification status.
- Approval history.

Reuse any existing registry rather than creating a competing authority.

## 11.2 Backtesting

Support:

- Deterministic replay.
- Historical datasets.
- Point-in-time correctness.
- Contract selection.
- Session calendars.
- Realistic entry/exit.
- Costs.
- Slippage.
- Position sizing.
- Missing-data handling.
- Full trade logs.
- Reproducible results.

## 11.3 Bias prevention

Explicitly test:

- Look-ahead bias.
- Repainting.
- Incomplete candles.
- Survivorship bias.
- Contract-selection hindsight.
- Indicator warm-up.
- Timezone errors.
- Overlapping data leakage.
- Same-bar execution assumptions.
- Holdout reuse.
- Unrealistic fills.

## 11.4 Transaction costs

Include applicable:

- Brokerage.
- Exchange charges.
- STT.
- GST.
- SEBI charges.
- Stamp duty.
- Spreads.
- Slippage.
- Market impact where relevant.
- Lot-size changes.
- Expiry behavior.

Model historical changes where applicable.

## 11.5 Optimization

Use the simplest justified method:

- Bounded grid search.
- Random search.
- Bayesian optimization where appropriate.
- Walk-forward optimization.
- Sensitivity analysis.
- Robustness analysis.

Do not introduce every possible optimization library.

## 11.6 Research objective

Optimize for:

**Stable positive out-of-sample expectancy after realistic costs, subject to drawdown, tail risk, liquidity, statistical uncertainty and operational reliability.**

Do not optimize win rate or gross profit alone.

Measure:

- Expectancy.
- Expectancy per unit risk.
- Profit factor.
- Win/loss distribution.
- Maximum drawdown.
- Tail losses.
- Trade frequency.
- Confidence intervals.
- Regime stability.
- Parameter sensitivity.
- Slippage sensitivity.
- Holdout degradation.

## 11.7 Statistical validation

Evaluate:

- Walk-forward analysis.
- Chronological train/validation splits.
- Purging/embargo when necessary.
- Final untouched holdout.
- Probability of Backtest Overfitting.
- Deflated Sharpe Ratio.
- Multiple-testing adjustments.
- Bootstrap uncertainty.
- Parameter stability.

Do not claim statistical significance without adequate assumptions and sample size.

Retain failed experiments in the experiment ledger.

## 11.8 Market regimes

Analyze:

- Uptrend.
- Downtrend.
- Range-bound.
- High volatility.
- Low volatility.
- Opening-session behavior.
- Midday behavior.
- Expiry-related conditions.
- Event-driven sessions.

Regime classification must be causal and reproducible.

A strategy may be valid only for certain regimes.

Abstention is an acceptable result.

## 11.9 Automatic research, not automatic deployment

The platform should automatically:

- Schedule experiments.
- Compare variants.
- Tune bounded parameters.
- Evaluate regimes.
- Detect deterioration.
- Produce recommendations.
- Run shadow comparisons.
- Prepare certification reports.

It must not automatically:

- Change the active risk policy.
- Promote strategy parameters.
- Change live trading rules.
- Override the Orchestrator.
- Place broker orders.

## 11.10 Strategy readiness

Audit existing ELIGIBLE/SHADOW readiness logic.

Preserve currently effective criteria.

Earlier discussions included clean-session gates and after-cost holdout evidence.

Do not assume historical numbers or thresholds remain current.

Distinguish operational readiness from statistical evidence.

Owner approval is required before production promotion.

---

# 12. CURRENT CONFIGURATION GOVERNANCE

Audit all configuration sources:

- Code constants.
- `.env`.
- Docker Compose.
- Environment variables.
- JSON/YAML/TOML.
- Database settings.
- UI settings.
- Feature flags.
- Strategy definitions.
- Risk policy.
- Deployment overrides.
- Runtime values.

For each important setting document:

- Name.
- Meaning.
- Type.
- Units.
- Owner.
- Source.
- Effective runtime value.
- Precedence.
- Validation.
- Version.
- Change history.
- Approval requirement.

Do not expose secrets.

Implement or propose:

- Typed schemas.
- Range validation.
- Cross-field validation.
- Explicit errors.
- Drift detection.
- Safe reload.
- Audit history.
- Version rollback.

Missing safety-critical values must not silently receive arbitrary fallbacks.

Research parameters and production risk policies must be governed separately.

---

# 13. ARCHITECTURE 5 — MIA TO AIAD SEPARATION

```mermaid
flowchart LR
    subgraph MIA["MIA — DETERMINISTIC"]
        DATA["Market Data"]
        SIG["Signal Engine"]
        OR["Orchestrator"]
        DESK["Desk"]
        TRADE["Personal Trades"]
        UI["Trading UI"]
    end

    subgraph AIAD["AIAD — OPTIONAL"]
        GW["AIAD Gateway"]
        NEWS["News / Events / Sentiment"]
        RAG["Knowledge / RAG"]
        REG["Model / Capability Registry"]
        MODEL["Ollama / Qwen / Other Models"]
        AUI["Research UI"]
    end

    DATA --> SIG --> OR --> DESK
    TRADE --> UI
    DESK --> UI

    DATA -. "Read-only facts" .-> GW
    GW --> NEWS
    GW --> RAG
    GW --> REG --> MODEL
    GW --> AUI
    GW -. "Optional response" .-> UI

    classDef trading fill:#DBEAFE,color:#1E40AF,stroke:#2563EB,stroke-width:2px
    classDef ai fill:#CFFAFE,color:#155E75,stroke:#0891B2,stroke-width:2px

    class DATA,SIG,OR,DESK,TRADE,UI trading
    class GW,NEWS,RAG,REG,MODEL,AUI ai
```

## MIA responsibilities

- Market data.
- Deterministic features.
- Technical indicators.
- Signal candidates.
- Market-regime calculations used by strategy logic.
- Orchestrator eligibility.
- Risk policy.
- Existing alerts.
- Desk.
- Actual trade tracking.
- Portfolio.
- Charts.
- Heatmaps.
- Reports.
- Trading APIs/UI.

## AIAD responsibilities

- AI inference.
- Model gateway.
- Model registry.
- Model routing.
- GPU admission.
- News ingestion.
- News deduplication.
- Sentiment.
- Company research.
- Sector research.
- Macroeconomic analysis.
- Event timelines.
- Research agents.
- Evidence provenance.
- RAG.
- Knowledge indexing.
- AI explanations.
- Research history.
- Capability registry.
- AIAD research interface.

## Migration audit

Identify AI-specific code inside Athena, MIA APIs, Signal Engine, Orchestrator and supporting services.

Classify:

- Trading-critical deterministic functionality.
- AI-only functionality.
- Shared infrastructure.
- Compatibility adapter.
- Duplicate implementation.
- Legacy unused code.

Move AI-specific responsibilities to AIAD where justified.

Do not move deterministic eligibility decisions.

Do not duplicate news ingestion.

Reuse existing AIAD model/capability registries.

Preserve API compatibility.

AIAD must consume read-only market facts and cannot mutate canonical MIA trading databases.

## Resource isolation

Current baseline:

- RTX 5070 Ti 12 GB VRAM.
- 32 GB system RAM.
- Ollama on host.
- Qwen3.5 9B Q8.
- Docker Desktop/WSL2.

Do not assume 64 GB RAM or a 2 TB SSD has been installed.

Bound GPU loading, model concurrency, queue depth, CPU, RAM and timeouts.

Support future local/free models and optional paid adapters.

MIA must remain operational if AIAD is unavailable.

---

# 14. WINDOWS / WSL2 MEMORY INVESTIGATION — PRIORITY

## Observed user problem

The Windows laptop remains at approximately **56% memory usage**, even after:

- Closing Docker Desktop.
- Closing Chrome.
- Closing VS Code.
- Running `wsl --shutdown`.

Memory usage does not gradually decrease as expected.

This problem affects the usability and operating efficiency of the primary development workstation.

Earlier observations also involved:

- Docker Desktop / `docker-desktop` WSL distribution.
- Host Ollama memory consumption.
- WSL-related background processes.
- Material Windows committed memory.
- Kernel paged and nonpaged pools.

These are investigation leads, not a confirmed root cause.

## Do not assume WSL is responsible

56% memory utilization alone does not prove a leak.

Distinguish:

- In-use physical RAM.
- Available memory.
- Standby/cache memory.
- Committed memory.
- Working sets.
- Private committed bytes.
- Kernel paged pool.
- Kernel nonpaged pool.
- Memory compression.
- WSL VM memory.
- Docker backend processes.
- Host Ollama/model processes.
- GPU shared system memory.
- Drivers.
- Antivirus/background services.
- Other Windows processes.

## Read-only diagnostics

Collect appropriate evidence using supported Windows tooling.

Potential commands include:

```powershell
wsl --status
wsl --list --running
wsl --version

Get-CimInstance Win32_OperatingSystem |
  Select-Object TotalVisibleMemorySize,FreePhysicalMemory

Get-CimInstance Win32_PerfFormattedData_PerfOS_Memory |
  Select-Object AvailableMBytes,CommittedBytes,CommitLimit,
    PoolPagedBytes,PoolNonpagedBytes,CacheBytes

Get-Process |
  Sort-Object WorkingSet64 -Descending |
  Select-Object -First 25 ProcessName,Id,WorkingSet64,
    PrivateMemorySize64

Get-CimInstance Win32_Process |
  Where-Object {
    $_.Name -match 'docker|wsl|vmmem|ollama'
  } |
  Select-Object Name,ProcessId,ParentProcessId,CommandLine
```

Validate command/property availability for the installed Windows version.

Use Resource Monitor, Task Manager, Performance Monitor or other appropriate diagnostic tools where beneficial.

Avoid claiming all memory can be attributed by simply summing process working sets.

## WSL configuration audit

Inspect:

- `%UserProfile%\.wslconfig`
- WSL version.
- Installed distributions.
- Active distributions.
- WSL memory cap.
- CPU allocation.
- Swap configuration.
- Auto-memory-reclaim setting.
- Docker Desktop WSL integration.
- Unexpected background relaunches.

Microsoft documents WSL memory-reclaim options including `gradual` and `dropCache`; validate support for the installed WSL version.

Do not assume a particular WSL memory limit is universally optimal.

## Required diagnostic sequence

1. Capture baseline Windows memory metrics.
2. Identify top active memory consumers.
3. Check whether WSL is actually running.
4. Check Docker backend processes.
5. Check Ollama processes and loaded models.
6. Distinguish standby cache from unreclaimable memory.
7. Investigate unexpectedly large kernel pools.
8. Examine startup/background processes.
9. Compare controlled idle and application-running states.
10. Identify the true source of persistent memory consumption.

Do not disable the page file, modify registry memory settings, clear caches indiscriminately, uninstall software or reset Windows without evidence and approval.

Do not interrupt live market-data capture for experimentation.

## Required output

Produce:

- Measured memory breakdown.
- Responsible processes/components where established.
- WSL/Docker/Ollama contribution.
- Explanation of whether the observed percentage is abnormal.
- Safe remediation candidates.
- Expected effect of each proposed change.
- Tests to verify improvement.
- Developer Board tickets.

Do not create an unfounded “WSL memory leak” defect ticket.

---

# 15. OCTOBER 21, 2026 — COMPLETE SESSION FORENSICS

Audit the **21 October 2026 Indian trading session**.

Use IST and exchange-session timestamps.

This must be a comprehensive forensic review of the actual system behavior during today's session.

## 15.1 Sources to investigate

- Kite connection logs.
- WebSocket feed records.
- Subscription events.
- Raw/validated data where retained.
- Candle records.
- Market-data freshness.
- Signal Engine logs.
- Orchestrator decision logs.
- Risk-gate outcomes.
- Candidate history.
- Alert history.
- Desk data if implemented.
- Trade Tracker data.
- Personal trade records.
- Notification attempts.
- Service health.
- Container restarts.
- Deployment version.
- Available replay recordings.

Do not assume historical session data is complete.

## 15.2 Timeline reconstruction

Reconstruct:

- Pre-market readiness.
- Kite login.
- Market opening.
- First valid ticks.
- Subscription status.
- Data continuity.
- Candidate generation.
- Signal evaluation.
- Risk decisions.
- Eligible/blocked signals.
- Alert generation.
- Alert delivery.
- User decisions.
- Trade associations.
- Session close.
- Post-market processing.

Clearly distinguish observed events from inferred reconstruction.

## 15.3 Signal correctness

Investigate:

- Missed signals.
- False signals.
- Repeated candidates.
- Conflicting candidates.
- Incorrect CE/PE selection.
- Wrong underlying levels.
- Stale previous-day levels.
- Incorrect indicators.
- Misclassified regimes.
- Contract mismatch.
- Incorrect expiry.
- Missing OI/volume context.
- Unexplained gate blocks.
- Alerts without enough evidence.
- Late alerts.
- Incorrect target/SL behavior.

Do not assume that no alerts implies a bug.

A zero-signal session may be legitimate.

Verify whether the market and strategy conditions justified abstention.

## 15.4 Personal trade analysis

Inspect actual trades recorded for today's session, if available.

Compare them against available system signals and Desk evidence.

Do not infer user trades from alerts.

Report:

- Supported.
- Contradicted.
- No corresponding alert.
- Insufficient evidence.
- Data unavailable.

Include decision timing and limitations.

## 15.5 Operational issues

Look for:

- Lost ticks.
- Gaps.
- Feed disconnections.
- Worker exceptions.
- Database locks.
- Slow queries.
- Container restarts.
- CPU saturation.
- Memory pressure.
- AIAD interference.
- Logging gaps.
- Scheduler duplication.
- Cache-related failures if a cache exists.
- Inconsistent deployment revisions.

## 15.6 Replay verification

Where data supports it, compare actual session behavior with deterministic replay.

Investigate mismatches.

Do not certify signal accuracy when required option-contract evidence is missing.

## 15.7 Session report

Produce:

- Session health timeline.
- Data-quality timeline.
- Signals generated.
- Signals blocked.
- Alert history.
- Delivery outcomes.
- Trade alignment.
- Missed/incorrect events.
- Confirmed defects.
- Unverified concerns.
- Required Developer Board tickets.

Prioritize issues affecting current signal reliability.

---

# 16. EXISTING DOCKER LOGGING — ENRICH, DO NOT REPLACE

The current formatter is the approved baseline.

Inspect existing:

- Logger implementation.
- Log configuration.
- Severity conventions.
- Event naming.
- Context propagation.
- Operations telemetry.
- Docker log driver.
- Rotation.
- Audit persistence.

## Add useful contextual detail

### Market Data

- Connection and subscription state.
- Feed freshness.
- Gaps.
- Backfill progress.
- Persistence errors.
- Recovery.

### Signal Engine

- Strategy evaluation.
- Candidate generation.
- Indicator evidence availability.
- Data-quality rejection.

### Orchestrator

- Gate PASS/BLOCK.
- Reason codes.
- Strategy version.
- Effective risk-policy version.
- Decision outcome.

### Desk

- System alert received.
- User approval.
- User rejection.
- Monitoring state.
- Target/SL event.
- Notification state.
- Expiration.

### Personal Trades

- Confirmed trade recorded.
- Alert association.
- Evidence assessment.
- Analysis refresh.
- Stale evidence.

### Research

- Experiment start/end.
- Dataset version.
- Strategy version.
- Validation outcome.
- Optimization result.
- Certification status.

### Infrastructure

- Degradation.
- Failure impact.
- Restart.
- Recovery.
- Disk pressure.
- Memory pressure.
- Configuration drift.

Use correlation IDs and stable event identities where useful.

Do not log every tick at INFO.

Do not block market-data callbacks on logging.

Maintain durable critical decisions separately from rotating console logs.

**Show example enhanced logs in the repository's actual current format, not a replacement format.**

---

# 17. DOCKER / WSL2 / PERFORMANCE ARCHITECTURE

Audit:

- Compose services.
- Dockerfiles.
- Image reuse.
- Startup ordering.
- Restart policies.
- Health checks.
- CPU limits.
- RAM limits.
- GPU usage.
- WSL memory behavior.
- Container writable-layer growth.
- Persistent mounts.
- Networks.
- Logging.
- Secrets.
- Deployment scripts.
- Production/dev overlays.
- Rollback.
- Host processes that duplicate container functions.

Preserve appropriate existing protections:

- Non-root containers.
- Minimal privileges.
- Read-only root filesystems.
- Private networks.
- Health checks.
- Bounded logs.
- Host-mounted durable data.
- Versioned builds.
- Safe rollback.
- Dev/prod isolation.
- Market-hours deployment safeguards.

## Market-hours priorities

1. Kite capture.
2. Canonical persistence.
3. Deterministic signal calculation.
4. Orchestrator risk/eligibility.
5. Existing alerts and Desk monitoring.
6. Personal trade analysis.
7. Trading UI.
8. Optional AI and research.

Heavy backtesting, model loading and indexing must not starve the trading-critical path.

## Lightweight runtime

Avoid shipping into always-on containers unnecessarily:

- Development tooling.
- Full historical archives.
- AI model weights.
- Heavy backtesting workers.
- Idle research processes.
- Redundant schedulers.
- Duplicate databases.

Use controlled off-market jobs and resource budgets.

---

# 18. ARCHITECTURE 6 — INDEPENDENT CLOUD AND LAPTOP

```mermaid
flowchart TB
    USER["Owner<br/>Secure Manual Kite Login"]
    K["Kite"]

    subgraph CLOUD["INDEPENDENT CLOUD VM — TARGET"]
        AUTH["Authentication"]
        COLLECT["Authoritative Market Capture"]
        BUFFER[("Seven-Day Cloud Buffer")]
        CORE["MIA Critical Services"]
        DESK["Desk / Alerts / User Access"]
    end

    subgraph LAPTOP["WINDOWS LAPTOP — OPTIONAL"]
        ARCHIVE[("Local Archive / Research Storage")]
        BACK["Research / Backtesting"]
        AIAD["AIAD / Ollama / GPU"]
        DEV["Development Tools"]
    end

    USER --> AUTH
    AUTH --> K
    K --> COLLECT
    COLLECT --> BUFFER
    BUFFER --> CORE
    CORE --> DESK

    BUFFER -. "Authorized reconciliation" .-> ARCHIVE
    ARCHIVE --> BACK
    AIAD -. "Optional intelligence" .-> CORE
    DEV -. "Controlled deployment" .-> CLOUD

    classDef provider fill:#115E59,color:#FFFFFF,stroke:#0D9488,stroke-width:2px
    classDef cloud fill:#DBEAFE,color:#1E40AF,stroke:#2563EB,stroke-width:2px
    classDef local fill:#EDE9FE,color:#5B21B6,stroke:#7C3AED,stroke-width:2px

    class USER,K provider
    class AUTH,COLLECT,BUFFER,CORE,DESK cloud
    class ARCHIVE,BACK,AIAD,DEV local
```

## Previously agreed cloud target

- Trading application runs independently of the laptop.
- Owner manually authenticates Kite through the cloud VM's secure interface.
- Cloud market data collection continues without the laptop.
- Cloud maintains an independent seven-day data buffer.
- Laptop AIAD remains optional.
- Local archives and research synchronize through controlled reconciliation.
- No competing cloud/laptop canonical writers.
- Secure remote access remains available.

Verify whether this architecture has been implemented or is still proposed.

Do not silently treat it as deployed.

Evaluate:

- VM resources.
- Storage.
- Cost.
- Latency.
- Network reliability.
- Security.
- Kite constraints.
- Recovery.
- Data ownership.

Do not assume a free-tier VM can support production workloads without verification.

---

# 19. TAILSCALE AND REMOTE ACCESS

Previous system usage has included Tailscale connectivity between the RTX 5070 Ti machine and an older GTX 2060 desktop.

Audit current:

- Device connectivity.
- Service reachability.
- HTTPS/Tailscale routing.
- Read-only access.
- Authentication.
- Session management.
- Data visibility.
- Production/dev separation.

Do not change networks merely because Tailscale connectivity already exists.

Verify actual application reachability and permissions end to end.

Initial use remains single-user.

Future personal mobile access should be possible.

Avoid unnecessary multi-user SaaS infrastructure.

---

# 20. DATA OWNERSHIP, RETENTION AND BACKUPS

Inventory:

- Kite session state.
- Raw ticks.
- Validated market data.
- Candles.
- Reference metadata.
- Option-contract data.
- Indicator features.
- Signal history.
- Desk alerts.
- Desk approvals.
- Monitoring history.
- Personal trades.
- Portfolio records.
- Strategy registry.
- Risk policies.
- Experiments.
- Backtest outputs.
- AIAD news.
- AIAD knowledge stores.
- Model metadata.
- Job checkpoints.
- Cache entries.
- Operational logs.

For each dataset identify:

- Canonical owner.
- Writer.
- Readers.
- Schema.
- Version.
- Retention.
- Archive location.
- Backup.
- Restore.
- Integrity checks.
- Migration plan.

Existing planning included separate internal/external archival and backup copies.

Audit current implementation and avoid duplicate uncontrolled writers.

Cache entries must be rebuildable.

Protect against:

- Partial writes.
- Database locks.
- Disk full.
- Corruption.
- Concurrent writers.
- Interrupted migrations.
- Duplicate replay.
- Host restart.
- Cloud/laptop reconnect.

Do not delete or move production data without a verified backup and recovery path.

---

# 21. SECURITY AND OPERATING SAFETY

Audit:

- Kite secrets.
- Authentication tokens.
- API authorization.
- AIAD credentials.
- Tailscale access.
- Docker network exposure.
- Production/dev isolation.
- SSRF.
- CORS/CSRF.
- Dependency vulnerabilities.
- Container privileges.
- Sensitive logs.
- Data-backup security.
- Approval authorization.
- Research job permissions.
- UI state mutations.

No Desk approval may become implicit authority to execute a broker order.

No research job may mutate active trading policies.

No AIAD request may directly write canonical trade/alert state.

Preserve least privilege.

---

# 22. TESTING AND FAULT INJECTION

Create a comprehensive test matrix.

## Market Data

- WS disconnection.
- Subscription loss.
- Token expiry.
- Duplicate tick.
- Out-of-order tick.
- Stale feed.
- Missing candle.
- Backfill.
- Reconciliation.
- Rate limits.

## Caching

- Cache hit.
- Cache miss.
- Wrong session.
- Wrong version.
- Stale entry.
- Invalidated entry.
- Concurrent cache miss.
- Cache restart.
- Cache unavailable.
- Canonical database stale.
- Cache-memory exhaustion.

## Strategies

- Indicator correctness.
- Point-in-time data.
- No repainting.
- No look-ahead.
- Correct warm-up.
- Cost modeling.
- Contract selection.
- Strategy versioning.
- Walk-forward.
- Holdout.
- Multiple-testing controls.
- Shadow isolation.
- Approval enforcement.

## Desk

- System alerts only.
- No arbitrary personal-trade ingestion.
- User approval.
- Rejection.
- Expiration.
- Existing monitor integration.
- Target/SL updates.
- In-app notification.
- Deduplication.
- No external forwarding.
- No implied broker fill.

## Personal Trades

- Actual trade ownership.
- Broker/user provenance.
- Unlinked trades.
- Optional Desk association.
- Supported/contradicted assessments.
- Insufficient evidence.
- Target/SL provenance.
- Correct realized P&L.
- No auto-execution.

## AIAD

- AIAD outage.
- Model timeout.
- Ollama outage.
- GPU exhaustion.
- Queue overload.
- MIA independence.
- No trading-state mutation.

## Infrastructure

- Database outage.
- Disk exhaustion.
- Container crash.
- Docker restart.
- Windows reboot.
- WSL shutdown.
- Cache outage.
- Scheduler duplication.
- Excessive RAM use.
- Production/dev isolation.
- Partial migration.
- Backup restore.
- Rollback.

Do not perform destructive testing against active production without approval.

For each test define expected behavior, observed behavior, evidence, recovery and pass/fail.

---

# 23. DEVELOPER BOARD — TICKET CREATION

Identify the existing Developer Board.

Inspect:

- Existing issues.
- Existing Project items.
- Workflow columns.
- Labels.
- Priorities.
- Epics.
- Dependencies.
- Open PRs.
- Current work in progress.

Do not create a replacement board.

Do not create duplicate issues.

Creating a GitHub Issue and adding it to a GitHub Project may be separate operations.

Verify board placement.

## Ticket rules

Every substantive ticket must include:

### Title

Concise, actionable, workstream-specific.

### Problem

What is wrong or missing.

### Current behavior

What the repository actually does.

### Expected behavior

What this specification requires.

### Evidence

Exact files, functions, line references where available, logs, test output or runtime observations.

### Root cause

Verified or explicitly marked hypothesis.

### Proposed approach

Prefer the smallest compatible change.

### Dependencies

Related services, APIs, schemas and other tickets.

### Acceptance criteria

Measurable and testable.

### Tests

Unit, integration, replay, UI, performance, security or regression as appropriate.

### Risk

Impact on data, trading correctness or deployment.

### Rollback

How to reverse the change safely.

### Priority

P0/P1/P2/P3 based on impact and evidence.

### Effort

Small enough for independent review, preferably approximately one-hour work packages where practical.

### Verification status

Confirmed / inferred / needs runtime verification.

Do not generate hundreds of trivial tickets.

Do not produce one vague “refactor whole project” ticket.

## Required workstreams

Cover all:

1. Current-session issues.
2. Windows memory diagnostics.
3. Kite market-data ownership.
4. Data persistence and backfill.
5. Dynamic distribution and shared caching.
6. Configuration governance.
7. Current risk-policy verification.
8. Signal Engine.
9. Orchestrator.
10. Existing alerts.
11. Desk.
12. Personal Trades.
13. UI screen/component responsibility.
14. Strategy registry.
15. Backtesting.
16. Controlled optimization.
17. Research certification.
18. MIA-to-AIAD migration.
19. AIAD enhancements.
20. Shared utilities/refactoring.
21. Docker/WSL performance.
22. Existing-log enrichment.
23. Cloud independence.
24. Security.
25. Data integrity/recovery.
26. Test automation.
27. UI/API compatibility.
28. Deployment/rollback.

---

# 24. IMPLEMENTATION EXECUTION MODEL

Unlike an audit-only instruction, this assignment permits controlled engineering progress after evidence and compatibility checks.

## Stage 1 — Compatibility and baseline

Before modifying code:

- Verify the current commit.
- Identify the running deployment revision.
- Inspect current APIs and schemas.
- Check shared data stores.
- Identify integration boundaries.
- Identify affected screens.
- Establish baseline tests.
- Identify risk to active trading.
- Confirm Developer Board destination.

## Stage 2 — Audit and ticket publication

Audit the repository.

Create or update evidence-backed tickets.

Organize dependencies.

Identify critical issues and safe quick wins.

## Stage 3 — Prioritized implementation

Begin the highest-priority **safe, non-destructive, backward-compatible** work packages once their dependencies and tests are understood.

Examples of eligible work may include:

- Adding missing unit tests.
- Improving logging context without changing format.
- Fixing proven duplicate UI fetching.
- Correcting isolated noncritical UI defects.
- Adding read-only diagnostics.
- Improving documentation/contracts.
- Introducing characterization tests.

These are examples, not automatic authorization to modify a specific module.

## Stage 4 — Changes requiring owner approval

Do not independently execute:

- Production deployments.
- Live trading-rule changes.
- Risk-policy changes.
- Strategy promotion.
- Destructive data migration.
- Removal of working features.
- Broker authentication redesign.
- Security-sensitive network exposure changes.
- Canonical ownership migration with production impact.
- Major service decomposition.
- New paid cloud resources.
- New critical infrastructure.

Prepare the implementation plan and request owner approval.

## Stage 5 — Engineering discipline

For every implemented ticket:

1. Confirm scope.
2. Check compatibility.
3. Establish or update tests.
4. Make the minimal change.
5. Run relevant verification.
6. Review security/performance impact.
7. Document results.
8. Update ticket status.
9. Commit the work.
10. Prepare a consolidated reviewable PR where appropriate.

Avoid conflicting parallel branches.

Prefer small reversible changes.

Do not leave partially migrated services claiming success.

## Token and context efficiency

Codex previously exhausted context without completing the audit.

Avoid repeating that failure.

Maintain a persistent, concise evidence ledger and workstream checklist in an appropriate existing project documentation location if approved for the current working branch.

Use bounded subagent assignments.

Do not repeatedly inspect unchanged files.

Track completed audit areas and unresolved questions.

Produce useful, verified ticket output incrementally.

Do not waste time regenerating the same high-level architecture discussion after its decisions are finalized.

---

# 25. PRIORITY ORDER

Initial priorities should reflect risk and immediate operational impact.

## Priority A — Immediate diagnostics and correctness

- October 21 session forensic audit.
- Confirm Kite data continuity.
- Confirm actual risk-policy configuration.
- Identify signal/alert correctness problems.
- Diagnose Windows memory usage.
- Identify Desk/personal-trade contamination.
- Verify deployment and data ownership.

## Priority B — User workflow correctness

- Desk system-alert-only model.
- Desk approval and monitoring integration.
- Internal notifications.
- Personal Trades separation.
- Trade-to-Desk evidence linking.
- Trade support/conflict analysis.
- UI ownership boundaries.

## Priority C — Foundational architecture

- Single-source-of-truth ownership.
- Duplicate service/worker cleanup.
- Shared data distribution.
- Cache feasibility.
- Central configuration.
- Existing-log enrichment.
- Data integrity.

## Priority D — Quantitative reliability

- Strategy inventory.
- Historical data limitations.
- Reproducible backtesting.
- Cost modeling.
- Walk-forward validation.
- Statistical testing.
- Controlled auto-tuning.
- Certification and shadow comparison.

## Priority E — Intelligence and infrastructure

- MIA-to-AIAD migration.
- AIAD enhancement.
- GPU/resource isolation.
- Cloud independence.
- Archive/recovery.
- Performance optimization.
- Security hardening.

This is a provisional ordering.

Verified P0 issues supersede the sequence.

---

# 26. REQUIRED DELIVERABLES

Produce:

**A. Verified current architecture**  
Actual services, processes, Docker containers, data stores, writers and integration paths.

**B. Colored target architecture**  
Mermaid diagrams, component ownership, runtime boundaries and explanation.

**C. Source-of-truth registry**  
One owner per dataset, responsibility, decision and configuration.

**D. Duplicate implementation register**  
Exact file-level evidence and proposed disposition.

**E. Current configuration audit**  
Effective risk policy, precedence, drift and hidden overrides.

**F. October 21 session forensic report**  
Timeline, signals, alerts, gates, failures, trade alignment and verified issues.

**G. Windows memory diagnostic report**  
Physical memory breakdown, WSL/Docker/Ollama contribution and evidence-based remediation.

**H. Market-data design**  
Kite lifecycle, validation, persistence, reconciliation, options-data limitations and licensing.

**I. Shared cache/distribution report**  
Existing mechanisms, measurable bottlenecks, cache model, invalidation, fallback and performance targets.

**J. Desk architecture and state model**  
System alerts only, user approval, existing monitoring, internal notifications and audit trail.

**K. Personal Trades architecture**  
Actual-position ownership, optional alert linking, deterministic evidence, advisory levels and reporting.

**L. UI responsibility map**  
One screen/primary purpose; component boundaries and regression protection.

**M. Strategy audit**  
Indicators, parameter rationale, existing rules, validation gaps and untrusted assumptions.

**N. Quantitative research architecture**  
Registry, backtests, optimization, walk-forward, robustness, regimes, shadow and approval.

**O. MIA-to-AIAD migration matrix**  
Exact functionality to retain, move, consolidate or replace.

**P. AIAD enhancement plan**  
News, RAG, model registry, capability registry, GPU and independent operation.

**Q. Docker/WSL performance review**  
RAM/CPU/GPU/disk resources, lifecycle and unnecessary background activity.

**R. Existing logging enhancement plan**  
Current formatter retained, missing context and traceability.

**S. Cloud operating architecture**  
Seven-day buffer, manual Kite authentication, authority and reconciliation.

**T. Data protection plan**  
Ownership, storage, retention, backups, restore and integrity.

**U. Security risk register**  
Prioritized, evidence-backed findings.

**V. Testing and failure matrix**  
Unit, integration, replay, quantitative, performance, security and recovery.

**W. Developer Board backlog**  
Actual ticket URLs, severity, owner, dependencies, tests and phases.

**X. Implementation progress report**  
Completed safe tasks, tests, changed files, commits, PRs and remaining blockers.

**Y. Open-decision register**  
Verified fact, proposed change, unverified assumption, owner decision and blocker.

---

# 27. FINAL ACCEPTANCE CHECKLIST

Before declaring the mandate complete, explicitly verify every item:

## Market-data foundation

- One authoritative Kite capture owner.
- One canonical writer per dataset.
- Correct subscription recovery.
- Tick/candle validation.
- Backfill and reconciliation.
- Freshness enforcement.
- Historical archive integrity.
- Options-data limitations documented.

## Shared data/cache

- Existing caches inventoried.
- Duplicate queries measured.
- Repeated calculations identified.
- Event-driven distribution evaluated.
- Cache-aside behavior designed.
- Freshness/version invalidation covered.
- Optional Valkey evaluated.
- Cache outage tested.
- No new unnecessary infrastructure.
- Performance improvement measurable.

## Desk

- Only system-generated alerts.
- User approval/rejection supported.
- Approval does not imply a trade.
- No external forwarding.
- Existing alert monitor reused.
- Responsive internal monitoring.
- In-app notification deduplication.
- Complete lifecycle history.

## Personal Trades

- Actual trade records separated.
- No Desk approval treated as fill.
- Unlinked trades supported.
- Optional Desk association.
- Supported/contradicted/insufficient-evidence evaluation.
- Tentative targets and SL.
- Provenance and freshness displayed.
- Actual P&L unchanged.

## Strategy research

- Current strategies inventoried.
- Arbitrary parameters reviewed.
- Reproducible testing.
- Realistic after-cost modeling.
- No look-ahead.
- Walk-forward validation.
- Holdout protection.
- Multiple-testing controls.
- Automated bounded optimization.
- Regime performance.
- Shadow comparison.
- No autonomous promotion.

## AIAD

- AI functionality inventoried across MIA.
- Migration opportunities identified.
- Existing registries reused.
- News and sentiment ownership clarified.
- GPU resources bounded.
- MIA operates independently.
- No AI override of risk/eligibility.

## Windows and infrastructure

- Persistent 56% memory usage investigated.
- Active versus reclaimable memory distinguished.
- Docker/WSL/Ollama contributions measured.
- No unsupported leak diagnosis.
- Existing Docker logs preserved.
- Logging detail improved.
- Resource contention tested.
- Persistent storage protected.
- Production/dev isolated.
- Cloud/laptop authority explicit.
- Seven-day independent cloud buffer addressed.
- Tailscale access evaluated.

## Today's session

- October 21 data inspected.
- Session timeline reconstructed.
- Signal and gate history evaluated.
- Alert lifecycle inspected.
- Actual trades distinguished.
- Data gaps identified.
- Replay comparisons performed where possible.
- Verified findings ticketed.

## Architecture and delivery

- One responsibility per service.
- One primary purpose per screen.
- Compatibility checked before migration.
- Existing functionality preserved.
- Source-of-truth registry produced.
- Duplicate issues avoided.
- Developer Board tickets created.
- Dependencies organized.
- Safe work started and tested.
- Risky changes held for approval.
- Owner remains final reviewer.

---

# 28. REFERENCE DOCUMENTATION

Use these references as technical starting points.

Verify applicability and current versions.

## Market data

Zerodha Kite Connect:

https://kite.trade/docs/connect/v3/

WebSocket:

https://kite.trade/docs/connect/v3/websocket/

Historical data:

https://kite.trade/docs/connect/v3/historical/

Instrument metadata:

https://kite.trade/docs/connect/v3/instruments/

## Windows and WSL

Microsoft WSL configuration:

https://learn.microsoft.com/windows/wsl/wsl-config

Windows Performance Toolkit:

https://learn.microsoft.com/windows-hardware/test/wpt/

Windows memory performance documentation:

https://learn.microsoft.com/windows-server/administration/performance-tuning/

## Cache and distribution

Valkey documentation:

https://valkey.io/docs/

Valkey Streams:

https://valkey.io/topics/streams-intro/

Valkey persistence:

https://valkey.io/topics/persistence/

Redis documentation:

https://redis.io/docs/latest/

## Docker and observability

Docker Compose:

https://docs.docker.com/compose/

Docker logging:

https://docs.docker.com/engine/logging/

OpenTelemetry:

https://opentelemetry.io/docs/

## Quantitative research

The Probability of Backtest Overfitting:

https://escholarship.org/uc/item/4w1110bb

The Deflated Sharpe Ratio:

https://doi.org/10.3905/jpm.2014.40.5.094

Advances in Financial Machine Learning, Marcos López de Prado — reference for point-in-time data, purged validation, embargo and quantitative research methodology.

Optional research implementation references:

https://vectorbt.dev/

https://www.backtrader.com/

https://optuna.org/

https://mlflow.org/

These are references, not mandates to introduce dependencies.

## Developer Board

GitHub Projects:

https://docs.github.com/en/issues/planning-and-tracking-with-projects/managing-items-in-your-project/adding-items-to-your-project

GitHub issues and sub-issues:

https://docs.github.com/en/issues/tracking-your-work-with-issues/using-issues/adding-sub-issues

---

# FINAL EXECUTION DIRECTIVE

You have the complete consolidated MarketMind requirements.

Do not shorten or silently reinterpret them.

Do not omit the dynamic shared-cache/distribution requirements.

Do not merge Desk with personal trade tracking.

Do not introduce a second live alert monitor.

Do not forward Desk alerts to external apps.

Do not replace the existing Docker logging format.

Do not reintroduce historical risk limits.

Do not hardcode arbitrary trading parameters.

Do not treat AIAD as part of the mandatory trading path.

Do not enable strategies without quantitative evidence.

Do not modify active trading policy through research automation.

Do not allow two systems to own the same canonical state.

Do not create new infrastructure without measurable justification.

Do not assume WSL is responsible for the Windows memory issue without evidence.

Do not ignore the October 21 trading-session audit.

Do not start refactoring until integration and compatibility have been checked.

## Required working sequence

**1. Discover** the actual repository, deployed runtime and existing Developer Board.

**2. Audit** services, data flows, risk configuration, UI boundaries, existing alerts and AIAD capabilities.

**3. Diagnose** today's session and persistent Windows memory usage.

**4. Measure** data duplication, cache opportunity, performance and operational deficiencies.

**5. Cross-check** every requirement in this document against actual implementation.

**6. Create tickets** for verified defects, justified capability gaps and necessary investigations.

**7. Prioritize** by real risk, dependencies and user-facing impact.

**8. Begin safe implementation** in small, compatible, reversible tasks after establishing baseline tests.

**9. Verify** every change with appropriate tests and evidence.

**10. Report** progress, tickets, architecture, commits, PRs, risks and owner decisions.

**11. Request approval** before any change affecting live trading policy, production deployment, canonical data migration, security-sensitive access or other high-impact behavior.

## Final objective

**Transform the existing MarketMind application into a professional, fast, reliable, modular and evidence-driven trading intelligence platform without rebuilding what already works.**

The intended result is:

- Reliable Kite market data.
- Efficient shared data distribution.
- Correct optional caching.
- Deterministic trading intelligence.
- A focused system-alert Desk.
- Separate personal trade tracking and analysis.
- Statistically rigorous strategy research.
- Controlled automatic tuning.
- Independent enhanced AIAD.
- Lightweight Docker/WSL operation.
- Diagnosed Windows memory behavior.
- Full session-level forensic traceability.
- Strong security and recovery.
- Clear ownership across services and UI.
- A maintained Developer Board.
- Tested, reviewable incremental improvements.

**AUDIT → VERIFY COMPATIBILITY → CREATE TICKETS → PRIORITIZE → IMPLEMENT SAFE CHANGES → TEST → REVIEW.**

The owner remains the final approval authority for production-affecting changes.

**Do not stop at analysis alone, and do not sacrifice correctness or existing functionality for architectural elegance.**
