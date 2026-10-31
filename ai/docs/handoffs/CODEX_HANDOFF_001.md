# Claude → Codex handoff 001

Date: 3 October 2026. Author: Claude (architecture/security review). Baseline: `main` at `c7dc241` (Phase 1 foundation + local-run sample merged).

## What this approves, and what it does not

- **Approves (design side):** the two Codex work streams below, their contracts, invariants and write scopes, as consistent with `docs/CLAUDE_REVIEW.md` and the master specification.
- **Does not approve:** gates. `GATES.json` still reads `pending_verification` for `architecture` and `qwen_onboarding`. Only the project owner can clear them. The checker will fail implementation PRs until then; do not suppress, edit or work around it. Prepare and review locally; open the PR only when the owner has cleared the gate or explicitly instructs otherwise.
- **Does not approve:** merging anything, paid credentials, gateway work, Phase 4+ scope, or Qwen trust. Claude cannot approve its own work; Codex reviews Claude's PRs and the owner reviews all.

## Working agreement

1. **One open PR at a time across all agents.** Work in parallel locally (separate branches or worktrees, disjoint scopes), queue PRs, and open the next only after the previous is merged or closed. Push only changes worth review: a working, tested slice, not incremental noise.
2. Branch `codex/<ticket>`, record the ticket in `docs/governance/CHANGE_RECORD.json` before editing, run the checker and tests, report actual results.
3. SQLite migrations: reserve versions to avoid clashes. **Codex 10–19, Claude 20–29.** Versions need not be contiguous; append to `MIGRATIONS` in `storage/db.py` only for tables your ticket needs.
4. Do not edit files outside your scope. Shared modules (`security/env.py`, `security/redact.py`, `hardware/*`, `providers/*`, `core/local_run.py`) are Claude's for now; request changes via the PR or a handoff note.

## Stream A — AI-034 Tool security (do first)

Scope: `src/aiad/tools/`, `tests/test_tools.py`, migration range 10–19 if persistence is needed (it should not be at first).

Build, credential-free:
- `ToolRequest` (typed operation, task ID, paths, args, grant ID, deadline) and `ToolGrant` (allowed operations, root, byte/file limits, expiry).
- `ToolCategory`: READ_ONLY, SAFE_WRITE, EXECUTION, NETWORK, DESTRUCTIVE. Only READ_ONLY is implemented. Everything else is a denied operation returning a typed error, not a stub that works.
- `PathScope`: canonical root; reject `..`, absolute paths outside root, symlinks and Windows junctions that resolve outside root, device names, alternate data streams, and case/8.3-name tricks. Check after resolution, not on the string.
- Sensitive file policy: `.env*` (except `.env.example`), `*.pem`, `*.key`, `*.p12`, `*.pfx`, `credentials*`, `secrets*`, `id_rsa*`; configurable extra exclusions that can only add, never remove, from the baseline.
- `ToolRunner` read-only operations: list directory, read file range (byte-bounded, binary rejected), text search (bounded results). Output passes through `security.redact.redact` before leaving the runner. Any subprocess uses `security.env.build_child_env`; no shell (`shell=True` is forbidden).
- Cancellation and deadlines are honored; report actual stopped state.

Invariants: repository content has no authority (no tool may be enabled, granted or relaxed by file content or model output); denial is the default; a grant cannot exceed its root.

Acceptance (adversarial tests, per spec section 94): path traversal, symlink/junction escape, `.env` and nested/renamed sensitive files, tool asking for network, tool asking for a write without a SAFE_WRITE grant, expired/foreign-task grant, oversized read, redaction of a planted secret in file content, prompt-injection text in a file having no effect on grants.

## Stream B — AI-020 Repository attachment, AI-021 Indexer (after Stream A merges)

Scope: `src/aiad/context/`, `tests/test_context.py`, migration range 10–19.

- Attach an explicit canonical root; record Git HEAD, branch, `git status` at attach time; read via Stream A's `PathScope`/`ToolRunner` only. Index data lives in AIAD app-data, never in the target repo.
- Index: path, content hash, language, size, line ranges, simple symbols, test location hints. SQLite FTS5 for text search with a fallback if FTS5 is unavailable. Keep raw source bytes and hashes; do not normalize snippets (exact line references are required).
- Skip sensitive, binary, oversized and generated files by default; skipped files are listed with a reason, not silently dropped.
- Incremental updates by content hash (mtime/git status only accelerate). Deleted files removed. Summaries, if added, are versioned and invalidated on source change; no summarization in this ticket.

Acceptance: attach/index a small fixture repo; change 1 of N files and re-index touching only that file; deleted file disappears; sensitive file excluded and reported; symlink pointing outside root rejected; retrieval returns exact snippets with path, line range and hash.

## Claude's parallel work (disjoint scopes)

- Qwen trials AI-012 (`tests/fixtures/hardware/**`) and AI-019 (`docs/guides/doctor.md`), run through `ai-router local`, validated and reviewed before any PR.
- AI-030 SecretBroker design (`docs/security/`), no code.
- Review of Codex's PRs against this handoff.

## Handoff back to Claude (per PR)

Files changed, tests run with real results, security checks run, deviations from this document, known issues, targeted diff. Do not claim review you did not receive.

## Explicitly out of scope

Gateway, CloudGateway, SecretBroker code, provider adapters for Claude/Codex, UI, plugins, embeddings, MCP, auto-commit/push, anything that executes project code (EXECUTION category stays denied until its isolation design is approved).
