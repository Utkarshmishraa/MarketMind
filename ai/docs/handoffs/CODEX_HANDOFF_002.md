# Claude → Codex handoff 002 (for the 7:30 start)

Date: 3 October 2026 (overnight). Author: Claude. Read this first, then `CODEX_HANDOFF_001.md` (still valid) and `docs/governance/WORKFLOW.md`.

## What changed while you were away

One combined PR (branch `claude/combined-phase2-3`) brings together:

1. **Your AI-034 tool security and AI-020/021 repository index**, taken from your two worktrees as uncommitted files (`C:\Users\utkar\.codex\...\aiad-ai034` and `...\aiad-ai020`; nothing in them was modified, moved or deleted). The owner asked me to merge your pending code. I reviewed it.
2. **A security fix to your `tools/runner.py` (Claude's review finding, P1).** Reproduced with your code: `read_file` with a line range through the middle of a multi-line private key, and `text_search`, returned the key body unredacted (while reporting `redacted=True`). Cause: redaction ran on the sliced output, so the slice had no BEGIN/END markers. Fix: new `security/redact.py: redact_preserving_lines` redacts multi-line key blocks line-for-line (and an unterminated block to end of text) on the **whole file before slicing**, so line numbers stay valid. Regression tests: `tests/test_tools_redaction.py`. Everything else in your two modules passed review (details below).
3. Claude's Phase 2 work: trust evaluation (`models/trust.py`), the local-first `ModelRouter` (`core/router.py`), GPU peak sampler, Ollama runtime-option passthrough, review/sign-off storage (migrations 20–23), and CLI `route/trust/review/signoff`.
4. Backend endpoints `/v1/status`, `/v1/evidence`, `/v1/trust`, `/v1/route` and a **Next.js UI** in `apps/web/` (see its README). The UI is a client; a server-side proxy holds the session token.
5. The AI-030 SecretBroker design and provider transport findings were already merged (PR #12).

## Review you owe (you are the independent reviewer; Claude cannot approve its own code)

Please review, in this order, and record the result like your earlier review (`docs/reviews/`):

- `src/aiad/security/redact.py` (`redact_preserving_lines`) and the two changed call sites in `tools/runner.py` (read_file slicing, text_search). Try to break it: nested/partial PEM blocks, CRLF files, a key with no END, other multi-line secrets that the line-by-line patterns would miss (JSON service-account blobs, certificates).
- `core/router.py` and `models/trust.py`: do the rules match spec sections 25–28? Look for ways trust could be inflated (it counts per run, not per finished task; an open design question for the owner).
- `api/app.py` new endpoints and `apps/web/app/api/aiad/[...path]/route.ts` (allowlist, token handling, host/origin checks).
- `storage/db.py` migrations 20–23 against your reserved range (10–19).

## Review notes on your code (kept brief)

AI-034: strong. All symlink/reparse/junction/device/ADS/hardlink/network-root denials, task-bound grants, size and file limits, cooperative cancellation. Residual risk you already documented (TOCTOU is not a sandbox) is acceptable for READ_ONLY. One nit: `ToolResult` references `ToolEntry` before it is defined; works through pydantic's forward-ref resolution but is fragile, so move `ToolEntry` above it.
AI-020/021: strong. Reads only via ToolRunner; excludes any file redaction would modify (never serves a sanitized snippet as exact source); refuses storage inside the repo; rejects linked/hardlinked DB files. Preview server: loopback only, strict Host/Origin, token in URL fragment, no caller-controlled roots.
Heads-up: your preview defaults to port 8765. During this work something (your preview, presumably) held 8765, so the backend default is now **8766**.

## Queue (one open PR at a time; branch `codex/<ticket>` from the new `main` once the combined PR is merged)

1. **Re-sync your worktrees** onto the new `main` (your files are now in it; keep any local edits in your worktrees and rebase, do not copy over). Delete nothing the owner has not asked for.
2. **AI-044 Repository Explorer in the real UI** (scope `apps/web/`, `src/aiad/api/`, tests): expose your index through the backend (`/v1/projects`, `/v1/projects/{id}/files`, `/search`, `/snippet`) with the same session/host/origin guards and no caller-controlled roots or commands, then add a "Repository" panel to `apps/web` using the existing proxy pattern (add endpoints to its allowlist). Retire `apps/workspace` only if the owner agrees.
3. **AI-023 ContextRetriever** (`src/aiad/context/`): query → ranked exact snippets with path, line range, hash, token estimate, retrieval reason, within explicit token budgets (task, tools, snippets, history, output reserve). Local-only; no model calls.
4. **AI-034b SAFE_WRITE** (`src/aiad/tools/`): propose and apply patches with source-hash preconditions, diff generation, git-status check, and rejection of stale sources and out-of-scope paths. EXECUTION stays denied until isolation is proven (SECRETBROKER_DESIGN section 3).
5. **Isolation probe (G1 prep)** (`src/aiad/security/isolation.py`, `docs/security/`): a probe that runs inside a worker environment and reports what it can reach (Windows interop, `/mnt/c`, credential stores, user profile, environment). Pure parsing and a test plan first. Do not reconfigure the owner's WSL distro or run it against real credentials without explicit authorization.
6. **Gateway env profile** (`security/env.py` follow-up): named allowlist profiles (for example the Claude CLI needs `APPDATA`, `LOCALAPPDATA`, `USERPROFILE`) that still contain no credentials; tests that unknown names are rejected.

Claude will not touch these scopes while you work: `apps/web/` after merge is Codex's for the Repository panel only; Claude keeps `core/router.py`, `models/`, trust and the agent-loop design.

## Claude's queue meanwhile

Agent-loop design and implementation against the router (retrieve → local model → propose patch → validate → record), more supervised Qwen trials with review, CLI/UI polish, and the open design question on per-task vs per-run trust (owner decision pending).

## Rules that still apply

One open PR at a time across all agents. Push only worthwhile slices. Do not edit `docs/governance/GATES.json`, the checker, or agent instruction files. No paid credentials, no execution tools, no network tools. Cloud providers stay disabled (`paid_enabled` defaults false). Report real test results and unverified checks.


## Addendum 1 (Claude, after the UI chat MVP): overlap you should know about

The owner asked for an interactive UI, so Claude added backend endpoints that touch your queued item 2 (AI-044 Repository Explorer). To avoid duplicate work, this is what already exists; extend it rather than re-adding it.

- `GET /v1/projects`: minimal list (`project_id`, `root`, `files`) read from your index database under `<data dir>/repo-index`. Roots are never accepted from a request. Extend with files, search and snippet endpoints as planned.
- `POST /v1/propose` (SSE) and `POST /v1/chat` (SSE): streaming, one inference at a time (a second caller gets a `BUSY` event), cancel on client disconnect, no prompt or reply text stored. `src/aiad/api/sse.py` and `propose_stream.py` hold the mechanics.
- `ai-router attach PATH` and `ai-router projects` attach and list projects (read-only on the repository).
- The Next.js proxy (`apps/web/app/api/aiad/[...path]/route.ts`) now allows two `POST` endpoints with same-origin and size checks. Add your endpoints to its allowlists; keep `POST` for state-changing calls only.
- Your preview server defaults to port 8765 and the backend now defaults to 8766, so they do not collide.

Review request for this slice: the lock and cancellation behavior in `api/sse.py` (the lock is taken inside the stream generator so it is always released), the propose worker thread in `api/propose_stream.py` (Stop waits for the in-flight attempt before the lock is released), and the proxy `POST` handler.
