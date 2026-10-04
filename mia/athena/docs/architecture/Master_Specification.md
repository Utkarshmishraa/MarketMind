# AI-Assisted Trading Application - Master Specification (v6.0)

Date: 2026-06-28
Target Hardware: NVIDIA RTX 5070 Ti (16 GB VRAM)
Scope: Phase 1 analysis and suggestions only (no trade execution)

## 1. Executive Summary

Athena is an offline-first, local AI-assisted trading analysis platform. It provides portfolio insights, buy/sell/hold suggestions, RAG-enhanced reasoning, and signed audit trails while keeping humans in the loop for all decisions.

Phase 1 excludes all order execution paths.

## 2. Product Scope

### In Scope (Phase 1)
- Local authentication
- Read-only broker integration (positions, quotes)
- Portfolio dashboard and AI suggestion workflows
- RAG for user notes/history context
- Signed audit logs for AI runs and settings changes
- Rules engine for suggestion safety checks

### Out of Scope (Phase 1)
- Order placement/cancel/modify
- Queue/reconciliation/trade fill management
- Derivatives/options workflows

## 3. AI-First Operating Model

Athena should evolve toward an AI-kernel orchestration model with strict deterministic boundaries:

- AI Kernel: intent parsing, planning, capability selection, explanation
- Deterministic Capabilities: finance math, portfolio analytics, tax/forecast/workbook computation
- Knowledge Layer: SQLite, DuckDB, vector store, local files

Hard boundary: AI must not directly mutate money state or run unverified financial math.

## 4. Safety and Trust Invariants

- Human approval is required before any state-mutating action.
- Rules and policies constrain final recommendations but do not replace deterministic validation.
- All AI runs are auditable and traceable.
- Deterministic engines own calculations; AI owns interaction and reasoning.

## 5. Architecture (Phase 1)

### Canonical Runtime for Current Repository
- Client: Next.js
- Backend: FastAPI (Python)
- Storage: local SQLite + vector store

### Compatibility Note
This repository currently runs Python backend only. Any legacy NestJS/gateway wording from earlier plans should be interpreted as orchestration responsibilities now implemented in FastAPI and Next API proxy routes.

## 6. Domain APIs (Phase 1)

The system should expose page/domain contracts instead of generic shared payloads:

- GET /ledger-maintenance
- GET /orders
- GET /portfolio
- GET /audit
- GET /settings
- POST /ai/run (analysis only)
- GET /portfolio (read-only broker-backed/cached portfolio view)
- Audit, rules, settings, RAG notes/search endpoints

## 7. Data Model

### Keep
- users
- connectors (read-only credentials)
- tickers
- quote_snapshots
- positions
- model_runs
- audit_events
- rag_documents
- rules
- settings

### Remove from Phase 1
- orders
- trades
- queue_entries

## 8. RAG and Model Runtime

- Local embeddings and vector retrieval for note/history augmentation
- Quantized local inference optimized for VRAM budget
- Prompt context built from deterministic evidence and retrieved memory

## 9. Policy Engine

Policies are explicit config constraints for deterministic evaluation (example: emergency fund, allocation caps, exposure limits). They are advisory constraints over recommendations and should be enforced before any actionable output is shown.

## 10. Decision Memory and Traceability

A decision graph should capture:
- goal
- evidence
- assumptions
- policy snapshot
- recommendation
- user action
- outcome

This is a staged objective and should be introduced with append-only event discipline.

## 11. Implementation Plan (Phase 1)

Priority implementation tracks:
1. Core platform setup and local encrypted storage
2. Read-only broker ingestion and portfolio caching
3. AI inference + RAG integration
4. Suggestion UX + audit + policy gates
5. Backup/restore, observability, and E2E tests

Estimated effort from v6 scope: approximately 420 hours.

## 12. Current Status in This Repository

Already implemented in this repo:
- Python-first backend with page-specific domain endpoints
- Next.js pages mapped 1:1 to domain contracts
- Suggestion-only user flow (no trade execution path)
- Signed audit-ready architecture direction and rules-oriented response design

Pending for full v6 parity:
- Read-only broker adapter production hardening
- Formal policy YAML execution engine
- Decision-graph persistence schema and lifecycle
- Expanded E2E and resilience test suites

## 13. Phase 2 Deferred Items

- Order execution and order lifecycle management
- Queue/reconciliation/fill workflows
- Order signing and broker write operations

Phase 2 must preserve the human-approval boundary as an explicit invariant.
