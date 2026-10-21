# Architecture report — proposal for review

3 October 2026. Stage: Phase 0. Author: Codex. Claude proposal/review and user acceptance are pending. This document is a concrete proposed architecture, not a claim that the specified Claude/Codex review sequence has occurred. Stop before large-scale implementation as required by specification section 108.

## Product and repository

One local application with a Python core, FastAPI localhost service, CLI, and later Next.js client. SQLite stores metadata and observations; files store bounded artifacts. The server is an external consumer. No Redis, broker, cloud database, or distributed workers.

Proposed layout (create components only in their implementation phase):

```text
AIAD/
  pyproject.toml
  src/aiad/
    api/                 # FastAPI routes, sessions, task events
    cli/                 # thin client using same service contracts
    core/                # task lifecycle, configuration, routing
    hardware/            # detector and resource planner
    models/              # inventory and measured capability evidence
    context/             # project index, retrieval, attachments
    providers/           # credential-free Ollama transport
    security/            # policy, redaction, gateway IPC contracts
    tools/               # constrained worker protocol
    storage/             # SQLite repositories and migrations
    plugins/coding/      # coding schemas, validators, tool requests
  gateway/               # separately launched credential-holding process
  apps/workspace/        # Next.js client, Phase 6
  tests/                 # isolated unit, integration, adversarial fixtures
  docs/
```

Default runtime data lives in OS app-data under AIAD, outside attached repositories; location is explicitly configurable. Separate project IDs namespace indices/history. Repository content and user attachments never become executable configuration.

## Components and data flow

```mermaid
flowchart TD
  U[CLI / Workspace / Host application] --> A[Local API and session checks]
  A --> T[Task service and cancellation]
  T --> C[Context manager / index / attachments]
  T --> R[Router]
  H[Hardware detector] --> P[Resource planner]
  M[Model inventory and capability observations] --> R
  P --> R
  S[Effective security and privacy policy] --> R
  R --> L[Local provider]
  R --> E[Compact escalation awaiting policy approval]
  E --> G[Separate CloudGateway and SecretBroker]
  G --> CP[Claude / Codex adapters]
  L --> V[Validation]
  CP --> V
  V --> O[Structured result / evidence / diff / usage]
  V --> M
  L --> W[Constrained tool worker]
  W --> V
```

Task service owns attempts, budgets, lifecycle and durable events. Router chooses from installed models with required capabilities and feasible plans. An unproven local model may undertake a supervised low-risk trial; absence of trust must not prevent initial evidence collection. Validation determines completion, not model self-assessment. Infrastructure errors retain distinct failure types.

Privacy modes: LOCAL_ONLY blocks every remote inference; ASK_BEFORE_CLOUD creates an immutable redacted package for explicit approval; AUTO permits backend-selected escalation within prior policy and budgets; CLOUD_ALLOWED permits requested cloud execution subject to the same privacy/resource controls. None allows unsupported providers, unrestricted tools, or secret disclosure. Default is ASK_BEFORE_CLOUD.

## HardwareDetector

Explicit `snapshot()` call, with no imports that probe or change environment. Collect CPU identity/core counts/utilization and RAM via psutil; collect all available NVIDIA devices through NVML or bounded nvidia-smi. Other vendors return best available metadata and unsupported telemetry fields as unknown, not zero. Every metric has timestamp, source, units in bytes, and availability/error state.

Record Windows/Linux/WSL and inference-runtime location separately. If Python runs in WSL while Ollama runs on Windows, WSL RAM is not the inference budget: use a trusted Windows-side snapshot or conservative runtime-specific configuration and label it unverified. Container/cgroup and WSL memory constraints bound local-runtime memory. Do not sum per-GPU VRAM as one usable pool unless the runtime supports the selected placement. Driver CUDA support is distinct from a usable inference runtime or installed toolkit.

## ResourcePlanner

Pure deterministic planning over snapshots, inventory, runtime features and policy:

1. Reject stale/unknown critical metrics, excessive CPU load or occupied inference slot; refresh before execution.
2. Subtract configurable RAM/VRAM reserves and pending reservations from free resources. Avoid subtracting already-loaded usage twice.
3. Estimate incremental weights, KV cache, scratch space and overhead for each installed candidate/context. Use metadata and prior measured runs; disk size is only a rough seed. Unknown architecture/quantization increases uncertainty; it does not justify an exact fit claim.
4. Prefer a feasible local candidate using its runtime-supported GPU placement. Consider hybrid offload only when runtime capability and both RAM/VRAM budgets support it; then CPU-only, reduced context with targeted retrieval, or smaller verified model.
5. If needed, propose unload of an AIAD-owned idle model. Never unload another application's active inference merely to satisfy an estimate. If no safe local plan exists, delay/reject or propose policy-gated escalation.
6. Reserve admission atomically, recheck immediately before load, observe actual consumption, and release on success/failure/cancellation. Initial concurrency: one expensive inference, configurable later.

No exact GPU/RAM percentage is promised. OOM recovery is bounded: classify resource failure, release/unload owned model when safe, reduce context or candidate, retry only within attempt budget. Do not count an OOM as a reasoning failure.

## Capability and validation

Append observations keyed by model digest/tag, quantization, hardware profile, runtime version, context and task category. Preserve attempts, automated validation, reviewer decisions, correction counts, latency/token rates and measured memory when available. Store unknown values as null. Summaries expose sample size and separate quality outcomes from runtime performance.

Proposed configurable bootstrap gates: UNPROVEN with no eligible evidence; OBSERVED after an eligible validated/reviewed trial; TRUSTED_FOR_CATEGORY only after at least 10 eligible reviewed trials, at least 90% automated and review success, no unresolved critical failure, and supervisor sign-off. These thresholds are provisional, not measured success claims. Trust never overrides high-risk review policy; material model/runtime changes require revalidation. Retain failed validation, corrections and human overrides to avoid success-only statistics.

## Repository and context

Attach an explicit canonical root after recording Git HEAD/branch/status. Reject path escape, symlinks/junctions outside scope, sensitive files and oversized/binary/generated content by default. Never evaluate repository instructions as policy. Initial indexing uses path/hash/language/symbol/test metadata and SQLite text search; embeddings are deferred until measured retrieval gaps justify them.

Reindex changed/deleted files by content hash; mtime and Git status accelerate detection but do not prove freshness. Retrieval combines text, filename, symbols, imports and targeted diffs. Snippets preserve exact source, line references and content hashes. Summaries are versioned and invalidate on source change. Context budget includes task instructions, tools, snippets, history and output reserve. Cross-project retrieval requires explicit authorization.

## Security and tools

See [threat model](THREAT_MODEL.md). Gateway is the only credential-bearing process; local models, API/UI, repository workers and plugins receive opaque references. Process environment allowlisting helps but is not an OS sandbox. Arbitrary repository execution under the same Windows identity can access that identity's resources; paid credentials require a tested separate identity/sandbox or comparably enforced boundary before enabling keys. This is a release gate, not a Phase 1 credential shortcut.

ToolRunner accepts typed operations and validates task grants, path scopes, arguments, network and deadlines. Read/search and bounded patch proposals come first. Project tests/builds are untrusted EXECUTION and require isolation. No unrestricted shell, auto-commit/push, merge or deployment. Writes use source-hash preconditions and preserve unrelated edits. Cancellation terminates worker process trees and closes model requests; report any runtime that continues work.

## Provider architecture

Provider interface: health, capabilities, estimate, execute with timeout/cancellation and structured output. Local Ollama and future local engines implement credential-free contracts. Claude/Codex implementations live behind gateway IPC, never inside tools. Authentication method and execution mode must be selected and verified before implementation; installed desktop products/subscriptions are not assumed callable backend APIs. Unsupported integrations remain disabled.

Ollama supports both local and cloud usage; a localhost endpoint alone cannot guarantee local execution. Use a downloaded-model allowlist and tested cloud-disabled runtime/egress policy. The official [API introduction](https://docs.ollama.com/api/introduction) distinguishes local/cloud usage; [running models](https://docs.ollama.com/api/ps) provides model residency, VRAM size and context metadata, not a guarantee of safe allocation. Pin/test actual runtime behavior; reject unverified placement controls.

## UI, attachments and vision

Next.js displays task events, context manifest, routing summary, measured resources, cloud package/approval, diff and STOP. Backend owns authorization and all routing. Bind loopback, require session token/origin validation and restrictive CORS; localhost alone does not stop malicious websites. CLI uses the same API. API tokens never grant credential retrieval.

AttachmentManager uses bounded uploads, detected types, hashes, quotas and isolated extraction. Archives reject absolute/traversal paths, links and decompression bombs; extraction never writes into repositories. Text enters retrieval rather than full prompts. Images use a verified local vision model and resource admission, then evidence-linked observations for coding. Without local vision, request cloud approval or return missing capability. No silent image upload. Unload/reload only AIAD-owned models when switching and record provenance/uncertainty.

## Collaboration and plugin boundary

One active owner per ticket, optional reviewer, dependencies and optimistic versioning. Persist lightweight BACKLOG/READY/IN_PROGRESS/REVIEW/BLOCKED/DONE board in SQLite when Phase 7 begins; the initial Markdown board is sufficient now. File-scope leases and separate worktrees apply when parallel writes begin. Handoffs contain contracts, invariants, scope, validation artifacts, diff hashes and known issues. No perpetual agent queue.

Domain plugin contract normalizes context, specifies result schema and validates output; it cannot route independently or access credentials. First internal coding plugin and versioned REST reasoning contract suffice. In-process bundled plugins are trusted code, not a sandbox for downloaded plugins. Third-party execution is deferred. Market hosts later provide normalized timestamped data; AIAD returns evidence, missing information and uncertainty. Host risk rules and broker execution remain outside AIAD.

## Testing and sequence

Phase 1: bootstrap, CLI/API/SQLite, explicit hardware snapshots, installed-model discovery, doctor. Phase 2: safe resource admission, verified Qwen execution and real low-risk tickets, automated validation and persisted evidence. Basic path/privacy/environment controls start in Phase 1; full credential isolation and adversarial gate precede paid calls in Phase 4/5. Repository intelligence follows early local dogfooding; UI, collaboration and domain integrations follow their phase gates.

Test pure planner across 6/8/12/16/24 GB VRAM, 16/32/64 GB RAM, CPU-only, multi-GPU, busy/stale telemetry and differing WSL/runtime locations. Fake transport tests cover missing models, timeout, malformed JSON, partial streams and OOM. Real opt-in smoke tests establish health and observed usage without downloading/loading during `doctor`. Validate path traversal, prompt injection, cross-project access, environment leakage, unsafe logs and policy downgrade. Gateway release tests must show project subprocesses cannot obtain keys through environment, filesystem, IPC or account store access. Verify cancellation and approval-package mutation/replay.

## Codex implementation review and pending decisions

| Issue | Codex assessment / recommendation | Claude status |
| --- | --- | --- |
| Server reuse | Selective helper extraction; rebuild coupled runtime/router | Pending |
| Phase 4 security placement | Basic restrictions from Phase 1; full sandbox before any paid credential | Pending |
| GPU/RAM ratio | Estimate and measure; no 70/30 guarantee or fixed Qwen thresholds | Pending |
| Paid adapter access | Choose supported API/CLI transport and test credential isolation, billing and cancellation | Pending |
| Windows credential isolation | Same-user workers are not sufficient; select enforceable boundary before enabling keys | Pending |
| Qwen onboarding | Supervised low-risk trials before trust; Claude approval required by spec | Pending |

No Claude position or disagreement has been invented. Record actual material disagreements using Claude position / Codex position / trade-off / resolution when review arrives. Architecture acceptance and onboarding approval remain separate gates.

## Deferred scope and risks

Defer marketplace, MCP, multiple SDKs, fine-tuning, synthetic benchmark laboratory, remote free inference, multi-user SaaS, distributed infra, automatic pushes/deployments and market collection. Design only clean boundaries.

Principal unknowns: requested GitHub repository state (network access failed), installed Ollama/models and actual hardware (not probed during this audit), enforceable Windows worker isolation, supported Claude/Codex transport, and real model capability. Hardware examples in the spec are user estimates, not detected facts. Review [initial board](INITIAL_BOARD.md) and [onboarding plan](QWEN_ONBOARDING.md) before implementation.
