# Qwen onboarding — awaiting Claude approval

Specification section 108 requires Claude approval of the initial approach. No Claude approval, installed model, inference, hardware measurement or capability result has occurred in this review. Qwen remains an engineering worker whose trust must be earned by category.

1. After architecture acceptance, AI-001 establishes independent AIAD Git ownership; Phase 1 implements credential-free doctor, inventory and snapshots.
2. Doctor makes bounded read-only probes: runtime version, installed tags/digests/quantization, residency, actual hardware and inference location. It neither pulls models nor starts/loads Ollama implicitly. An unavailable runtime produces an actionable local error, without cloud fallback.
3. Select an installed Qwen-family candidate using verified metadata, resource estimates and reserves. Do not infer task skill from parameter count. If none exists, report absence and propose a model download separately with size/resource implications.
4. Claude reviews the proposed model/context/placement, allowed scopes, validators and trial risks. Persist review artifact and approval before trial execution. User architecture acceptance does not pretend to be Claude approval.
5. Explicit warmup/health trial under admission: bounded prompt, deadline and output; validate response shape and measure time/memory. Record health separately from engineering competence. Runtime/model mismatch or OOM stays an infrastructure/resource failure.
6. Give Qwen AI-012 fixture/test-case work and a small documentation ticket first. Context consists of approved contracts and synthetic fixtures; no credentials, market accounts, hidden files, or security-critical architecture. One ticket and write scope at a time.
7. Run objective validators in a credential-free isolated worker. Supervisor reviews correctness, useful coverage and scope adherence. Persist attempted and failed outcomes as well as success, with model digest/runtime/hardware/context and review artifact.
8. Assign a small helper implementation only after successful early trials. Promote trust only through evidence gates in the architecture report. Claude review diminishes for proven low-risk categories; the router later schedules those tickets.

| Trial | Write scope | Validation | Initial owner/reviewer |
| --- | --- | --- | --- |
| AI-012 hardware simulation fixtures | `tests/fixtures/hardware/**` | Schema, units and edge cases verified against contracts; planner tests consume fixtures once implemented | Qwen / Codex; Claude onboarding review |
| AI-019 document doctor failure remedies | `docs/guides/doctor.md` | Commands checked against implemented CLI, missing model/runtime cases reviewed | Qwen / Codex |
| AI-018 trial response-schema sample | `tests/fixtures/trials/**` | Valid/malformed structured responses, no real secrets, deterministic assertions | Codex framework; Qwen sample artifact after assignment |

No Qwen work is assigned to the hardware/security implementation itself during bootstrap. Max attempts defaults to a configurable 3; missing context can be repaired within that budget. Escalation creates a compact package and follows privacy mode. Cloud calls are unavailable until the gateway release gate; preserve trial findings while blocked.

Review handoff to Claude: MASTER_BUILD_SPECIFICATION, ARCHITECTURE_REPORT, CORE_CONTRACTS, THREAT_MODEL, ATHENA_REUSE_AUDIT, INITIAL_BOARD, this plan. Request architecture/security/resource critique and an explicit onboarding decision. Record actual review and disagreements rather than inferring approval from silence.
