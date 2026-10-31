# Claude architecture review and decisions

3 October 2026. Reviewer: Claude (AI-002/003/005 review, onboarding approval). User acceptance: given in chat on 3 October 2026 ("review and approve so it all can get started"). Scope reviewed: architecture report, core contracts, threat model, Athena audit, board, Qwen onboarding.

## Provenance (for gate verification)

- Author: Claude (Sonnet 5.5) in the Claude Code desktop session working in `D:\Projects\AIAD`, 3 October 2026. This file was written in that session, not copied from elsewhere.
- Human acceptance evidence: the project owner's chat message in that session ("codex has done some work review and approve so it all can get started"). It is chat evidence, not a GitHub review; the owner should confirm it when updating `docs/governance/GATES.json`.
- Reviewed revision: commit `188da59` (docs package). Later governance files (AGENTS.md, WORKFLOW.md) were not part of this review.
- Onboarding approval below covers only the conditions listed; it does not authorize paid credentials or Phase 4+ work.

## Verdict

**Architecture ACCEPTED for Phase 1 and Phase 2 start.** AI-002, AI-003, AI-005 move to DONE as *design approvals*. Contracts are a v1 baseline and may be amended by ticket; they are not frozen. Phase 4+ designs (AI-030, AI-035, AI-060) still require their own Claude design review before implementation; this acceptance does not pre-approve them.

## Decisions on the pending table

| Issue | Decision | Note |
| --- | --- | --- |
| Athena reuse | Agree: extract ideas only, rebuild. Never import Athena. | Audit approved (AI-004 DONE). Copy no code without recording provenance. |
| Phase 4 security placement | Agree: basic restrictions in Phase 1 (loopback, session token, env allowlist, redaction, sensitive-path policy). | Full isolation remains a hard gate before any paid credential. |
| GPU/RAM ratio | Agree: measure, never promise 70/30. | Report what `/api/ps` shows (size vs size_vram). |
| Paid adapter transport | Direction: Claude and Codex are reached through their official CLIs/APIs under the gateway; AIAD never reads or stores their auth files. Verify in AI-036/037 before building. | Not a Phase 1/2 concern. |
| Windows credential isolation | Agree: same-user workers are insufficient. Decide in AI-030; candidates are a separate low-privilege Windows account or WSL/container boundary. Keys stay disabled until chosen and tested. | |
| Qwen onboarding | **Approved with conditions** below. | |

## Simplifications (anti-overengineering, spec 107)

1. No `gateway/` directory, no `plugins/` directory, no `apps/` directory until their phases. Phase 1 creates only `src/aiad/{hardware,providers,models,storage,security,api,cli,core}` as needed.
2. One process in Phase 1 (API + CLI share the same service functions). The separate gateway process is a Phase 4 deliverable.
3. SQLite: a tiny migration runner and the tables needed by the current ticket only. No speculative tables.
4. Capability gate numbers (10 trials / 90%) stay provisional config values, not code constants.
5. Keep the Codex task state machine, but implement states only as tasks need them.

## Qwen onboarding approval (conditions)

Environment observed read-only on 3 October 2026: Ollama 0.35.1; installed `qwen3:8b` (Q4_K_M, 4.87 GB), `qwen3:14b` (Q4_K_M, 8.64 GB), `llama3.1:8b`, `nomic-embed-text:v1.5`; GPU RTX 2060 6 GB with ~5.8 GB in use because `qwen3:8b` is currently resident; 32 GB RAM. These are observations, not capability claims.

1. **First candidate: `qwen3:8b`.** `qwen3:14b` (8.64 GB weights) cannot fit this GPU and would run mostly on CPU; defer it until the planner can measure a hybrid plan and only for tasks where 8b has shown limits. Do not rank by parameter count; this just chooses the feasible first trial.
2. **Shared runtime caution.** The resident model may belong to another application (Athena). AIAD must not unload models it did not load. Admission treats already-resident VRAM as occupied. A trial may reuse the resident model if it is the same digest.
3. **Context** starts at a conservative 4096 tokens, raised only after measured memory headroom. Qwen3 emits thinking output by default; trials must disable or strip it and must never persist it as "reasoning" output.
4. **Trial order** as in the onboarding plan: health warmup, then AI-012 fixtures, then AI-019 documentation. Credential-free, synthetic context only, one ticket at a time, max 3 attempts.
5. **Supervision.** Codex or Claude reviews every early trial; results (including failures) are recorded as observations with failure type. Health is recorded separately from competence.
6. Any task touching security, credentials or architecture is excluded from Qwen.

## Threat-model amendments

- Add: Ollama `OLLAMA_HOST` or cloud-model tags can make "local" inference remote; discovery must flag models whose tags/details indicate cloud (e.g. `-cloud`) and never allow them in LOCAL_ONLY. (Already implied; now an explicit Phase 1 acceptance test.)
- Add: `doctor` output must be redacted and must not print environment variables.

## Disagreements

None material. Codex's deferrals (gateway timing, isolation, 70/30) match Claude's position, so no resolution record is needed.

## Sprint 1 scope

AI-001 (scaffold), AI-010 HardwareDetector, AI-013 Ollama Discovery, AI-015 Model Registry (minimal), Phase 1 slices of AI-032/033/034, `doctor`. Acceptance criteria are those in INITIAL_BOARD.md plus the amendments above.

## Sprint 1 draft handoff to Codex (unreviewed, uncommitted)

Claude wrote a working draft of the Sprint 1 scope in the working tree before the governance workflow was visible. It is **not** a recorded ticket, was written by a non-owner (these tickets are Codex-owned), and Claude cannot review its own implementation. Treat it as input for Codex to adopt, rework or discard under a proper CHANGE_RECORD entry and independent review.

- Files: `pyproject.toml`, `src/aiad/**`, `tests/test_foundation.py`.
- Validation actually run: `pytest` 24 passed (includes Codex's governance tests); `ai-router doctor` ran on this host (RTX 2060 6 GB, Ollama 0.35.1, four installed models, `qwen3:8b` resident). `ruff` with the host's global config still reports style findings (BLE001 broad excepts in detector, ISC004) that were not triaged.
- Findings worth keeping: (1) the env allowlist broke `nvidia-smi` on Windows until `PROGRAMFILES` was allowed; (2) newer drivers print `CUDA UMD Version:`; (3) doctor ran with no model load, pull or cloud call.
- Not done: no commit, push, branch change, PR, model load, or inference. No Qwen trial has run; the Qwen gate also depends on the pending verification in GATES.json.
