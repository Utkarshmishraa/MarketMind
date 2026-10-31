# Initial board — proposed work, not execution claims

> **Archived 4 Oct 2026.** The live board for MIA + AIAD is MarketMind `docs/BOARD.md`. This file is history only; do not add tickets here.


3 October 2026. P0 is prerequisite/safety work; P1 core delivery; P2 later product work; P3 future integration. All implementation tickets remain BACKLOG until architecture acceptance and dependencies are satisfied. AI-004 is REVIEW (Codex artifact prepared, Claude review pending). AI-002/003/005 are REVIEW REQUESTED with Codex drafts; no Claude completion is claimed. AI-001 awaits remote verification and independent checkout. There are no active parallel agents.

Each row has one proposed owner. Scope is relative to `src/aiad/` unless explicitly a root/docs/tests/apps/gateway scope. Every ticket forbids writes to Athena, Market Inteli Assist, parent Git metadata and unrelated user changes. Later adapters need separate authorization. Reviewer: Claude for architectural/security work and initial onboarding; Codex for low-risk Qwen implementation. Actual validation outputs and review artifacts are required before DONE.

| Phase | ID | Ticket | Owner | Dependencies | Priority | Acceptance criteria | Write scope |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 0 | AI-001 | Repository Bootstrap | Codex | — | P0 | Independent AIAD checkout, correct origin, preserve parent and sibling changes | root metadata |
| 0 | AI-002 | Core Architecture | Claude | AI-004 | P0 | Review proposal and resolve material trade-offs | docs |
| 0 | AI-003 | Core Contracts | Claude | AI-002 | P0 | Approve typed contracts, lifecycle and error semantics | docs |
| 0 | AI-004 | Athena Reuse Audit | Codex | — | P0 | Read-only candidates classified with source evidence; Claude review | docs/audits |
| 0 | AI-005 | Threat Model | Claude | AI-002 | P0 | Approve security boundaries and credential release gates | docs |
| 1 | AI-010 | HardwareDetector | Codex | AI-001,003 | P0 | Explicit snapshots, CPU/RAM/all GPUs, unknowns, runtime location | hardware |
| 2 | AI-011 | ResourcePlanner | Codex | AI-010,015 | P0 | Reserve-aware bounded admission; CPU/hybrid/unknown/OOM paths | hardware |
| 2 | AI-012 | Hardware Simulation Tests | Qwen | AI-003,018; onboarding approval | P1 | Fixtures for required VRAM/RAM matrix and WSL/CPU/busy cases | tests/fixtures/hardware |
| 1 | AI-013 | Ollama Discovery | Codex | AI-001,003 | P0 | Bounded tags/version/residency probes, no startup or pulls | providers |
| 2 | AI-014 | Ollama Provider | Codex | AI-011,013 | P0 | Normalized execution, schema validation, deadlines and safe errors | providers |
| 1 | AI-015 | Local Model Registry | Codex | AI-013 | P0 | Configurable capabilities and exact installed digest inventory | models |
| 2 | AI-016 | Qwen Health Validation | Codex | AI-014; onboarding approval | P0 | Observed bounded inference and usage recorded, health distinct from trust | providers/tests |
| 2 | AI-017 | Capability Registry | Codex | AI-003,016 | P0 | Append actual evidence by category/model/runtime/hardware; Claude design review | models/storage |
| 2 | AI-018 | Qwen Trial Task Framework | Codex | AI-014,003 | P0 | Credential-free bounded trial runner and synthetic validators; feeds AI-017 when available | core/tests |
| 2 | AI-019 | Doctor Failure Documentation Trial | Qwen | AI-018; onboarding approval | P1 | Validated documentation for actual CLI and failure cases | docs/guides |
| 3 | AI-020 | Repository Attachment | Codex | AI-003,032,034 | P0 | Canonical roots, project isolation, HEAD/status and exclusions | context |
| 3 | AI-021 | Repository Indexer | Codex | AI-020 | P1 | Bounded metadata, exact snippets and source hashes | context |
| 3 | AI-022 | Incremental Indexing | Codex | AI-021 | P1 | Changed/deleted files updated without stale summaries | context |
| 3 | AI-023 | Context Retriever | Codex | AI-021,038 | P1 | Targeted provenance-linked snippets within budgets | context |
| 3 | AI-024 | Context Compressor | Codex | AI-023,018 | P2 | Preserve evidence and sensitivity; Qwen trials/review as justified | context |
| 4 | AI-030 | SecretBroker Design | Claude | AI-005 | P0 | Choose storage and enforceable gateway/worker isolation | docs/security |
| 4 | AI-031 | SecretBroker Implementation | Codex | AI-030,032 | P0 | OS-backed storage and tested access isolation; no plaintext normal store | gateway |
| 1/4 | AI-032 | Process Environment Isolation | Codex | AI-005,001 | P0 | Allowlist initially; enforce OS worker boundary before keys | security/tools |
| 1/4 | AI-033 | Secret Redaction | Codex | AI-005,001 | P0 | Synthetic secret tests across logs/errors/context; extend for gateway | security |
| 1/4 | AI-034 | Tool Security | Codex | AI-005,032 | P0 | Typed grants, path/network limits and cancellation; Claude review | tools/security |
| 4 | AI-035 | CloudGateway | Codex | AI-030,031,033,034,038 | P0 | Separate credential process, manifest approvals and adversarial release gate; Claude design | gateway |
| 5 | AI-036 | Codex Provider | Codex | AI-035 | P1 | Verify supported transport/auth, usage, timeout and cancellation | gateway/providers |
| 5 | AI-037 | Claude Provider | Codex | AI-035 | P1 | Verify supported transport/auth and errors; Claude review | gateway/providers |
| 3/5 | AI-038 | Token Budget | Codex | AI-003 | P1 | Local context bounds first; atomic cloud quotas/usage before paid calls | core |
| 6 | AI-040 | Workspace Shell | Codex | AI-020,003 | P1 | Session-authorized Next.js backend client | apps/workspace |
| 6 | AI-041 | Chat UI | Codex | AI-040 | P1 | Task events, history and useful operational status | apps/workspace |
| 6 | AI-042 | Attachment UI | Codex | AI-040,023 | P1 | Bounded uploads, backend extraction and context manifest | apps/workspace/context |
| 6 | AI-043 | Screenshot/Vision Flow | Codex | AI-042,011,015 | P2 | Verified local vision or explicit cloud approval; safe switching | context/apps/workspace |
| 6 | AI-044 | Repository Explorer | Codex | AI-040,022 | P1 | Project map and selected source provenance | apps/workspace |
| 6 | AI-045 | Diff Viewer | Codex | AI-040,034 | P1 | Validated diff, accept/revert with stale-source protection | apps/workspace |
| 6 | AI-046 | Model/Hardware Status | Codex | AI-040,010,017 | P1 | Display actual metrics and unknowns; Qwen docs support | apps/workspace |
| 7 | AI-050 | Ticket Store | Codex | AI-003 | P2 | SQLite board with one owner and optimistic versions | storage |
| 7 | AI-051 | Kanban UI | Codex | AI-050,040 | P2 | Six states, dependencies and acceptance criteria | apps/workspace |
| 7 | AI-052 | Agent Assignment | Codex | AI-050,017 | P2 | Human assignment and evidence-guided bounded work | core |
| 7 | AI-053 | Agent Activity | Codex | AI-052 | P2 | Ticket/status/usage events without hidden reasoning | core/apps/workspace |
| 7 | AI-054 | File-Scope Locks | Codex | AI-052 | P2 | Leases and conflict rejection for concurrent writes | core/tools |
| 8 | AI-060 | Intelligence API Contract | Claude | AI-003 | P2 | Domain-neutral versioned request/result boundary | docs/contracts |
| 8 | AI-061 | Basic Plugin Interface | Codex | AI-060,062 | P2 | Internal coding plugin, no provider/credential access | plugins |
| 8 | AI-062 | Structured Result Contract | Codex | AI-060 | P2 | Evidence, warnings, missing information and validation; Claude review | core/plugins |
| 9 | AI-063 | Market Plugin Architecture | Claude | AI-061 | P3 | Host-provided market context, reasoning only | docs/plugins |
| 9 | AI-064 | Athena Integration | Codex | AI-063 | P3 | Separately authorized adapter; retain host trading controls | future adapter |
| 9 | AI-065 | Market Intelli Assist Integration | Codex | AI-063 | P3 | Separately authorized adapter; no market collection duplication | future adapter |

## First sprint and gates

Architecture review and user acceptance precede implementation. Sprint 1 selects AI-001, AI-010, AI-013, AI-015 and Phase 1 slices of AI-032/033/034, plus API/CLI/SQLite scaffolding within AI-001. Acceptance: doctor reports runtime and resources safely on Windows/WSL and CPU-only, inventory distinguishes absent/offline/error states, no automatic model download/start/cloud use, and API binds loopback with session protection. Scaffolding does not implement the full coding loop.

Sprint 2 selects AI-011/014/018/016/017 and Qwen fixture/documentation trials after Claude onboarding approval. AI-018 initially emits observation artifacts; AI-017 persists them once available, avoiding a trial-framework/registry dependency cycle. Objective tests precede expensive review.

After acceptance, permitted parallel scopes are Claude docs/contracts/security design; Codex bootstrap/hardware/providers; Qwen tests/fixtures/docs after health and onboarding approval. Freeze shared contracts before simultaneous implementation, claim one ticket owner, and use separate branches/worktrees if edits overlap. This is a future workstream plan, not authorization to launch agents now.

## Ticket record at execution

Before READY add task description, exact scope, reviewer, validator commands, dependency state and artifact links. At IN_PROGRESS record owner/lease and baseline hashes; at REVIEW attach diff, test outputs, deviations and known issues. BLOCKED names the missing dependency; DONE requires acceptance evidence. Store activity/results in Markdown initially, migrate to SQLite in AI-050. Do not create a Jira clone.
