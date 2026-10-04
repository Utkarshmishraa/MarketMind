# Instructions for all coding agents

These rules apply to Codex, Claude Code, Copilot and any other agent working in this repository.

## Checkout and branch policy

- Work only in the existing checkout at `D:\Projects\Market Inteli Assist`.
- Do not create Git worktrees, alternate checkouts, clones or agent worktree directories unless the human user explicitly requests one.
- After the current development checkpoint, the working branch is `enable-notification`. Stay on that branch for ongoing development.
- Check the current branch before edits. Do not switch branches, create another branch or merge without explicit user instructions.
- Parallel agents, if used, must use this checkout and branch with non-overlapping file ownership. Do not create a worktree for an agent.
- Preserve pre-existing worktree directories; this policy is not permission to delete their uncommitted work.

## Runtime rule (user, 3 Oct 2026)

- MIA servers run only inside WSL under systemd and are installed/operated through the MarketMind bundle
  (github.com/Utkarshmishraa/MarketMind: MIA + AIAD submodules, desktop launcher, one VS Code workspace with
  two log terminals). Never start the Windows stack while the WSL stack is installed; never leave a
  Windows process listening on 3000/3100/4173/8000–8003/8766.
- AI responsibility (models, AI runtime, RAG/knowledge, chat, AI/Data views) is moving to AIAD (user, 4 Oct
  2026). Do not add new AI features to MIA; see the migration plan in MarketMind `docs/AI_MIGRATION_PLAN.md`.
- Verify UI changes against what Windows `localhost` actually serves, not only from inside WSL.

## Ownership and verification

- Project Insight stays independent and is consumed through its existing APIs. Preserve Athena AI/research behaviour.
- Orchestrator alone approves F&O setups; Tracker monitors approved trades; Notifier delivers events without trading decisions.
- No automatic broker order execution. Demo, replay and manual charts cannot silently approve live trades.
- Keep live alerts blocked when required evidence, risk checks or strategy validation is missing.
- Update the implementation ledger with verified work and pending requirements. Run affected tests and report failures honestly.
- Route operational logging through `market_observability` and Orchestrator's central Operations collector. Do not introduce another logging backend or per-service file logger.
- Never log or commit credentials, tokens, raw account/portfolio bodies, runtime databases or caches. Operational logs are separate from immutable trading evidence.

## Skills

All agents must read and apply `SKILL.md`. It defines five shared skills:
- **peer-code-review** — cross-agent review before any task is marked done
- **mia-context-load** — load service boundaries at session start
- **safe-edit-preflight** — pre-edit safety check
- **screenshot-intake** — structured intake of trade screenshots shared by the user
- **task-update** — keep `docs/PROJECT_TRACKER.md` current after every change

Claude Code agents may also invoke these as `/skill peer-code-review` etc. via `.claude/agents/`.

## Shared task ownership and collaboration

- Before each batch, read `docs/PROJECT_TRACKER.md`, `docs/COLLABORATION.md`, `docs/MIA_IMPLEMENTATION_PLAN.md` and the current code. `PROJECT_TRACKER.md` is the canonical requirements, ownership, task-state and review sheet; other ledgers hold supporting detail, not competing task assignments.
- Record new user requirements, changed decisions and outstanding questions in the shared tracker during the same session. Link requirements to tasks, acceptance criteria and evidence. Preserve earlier requirements as superseded rather than erasing their history.
- Claude leads architecture, Orchestrator/risk/contracts, AI/RAG/chat, replay/backtesting and Insight API integration. Codex leads Athena UI, batch jobs, heatmap/dashboard market data, news, portfolio, settings and launcher operations. Each reviews the other's changes. Insight itself remains untouched.
- Claim a task and its exact files before edits. Same-checkout subagents must have non-overlapping file ownership; prefer read-only context gathering and independent review. Check for concurrent edits before applying patches. Never attribute a subagent's review to the other product/agent.
- For an out-of-lane request, record it for the owning agent and supply a concrete handoff prompt. If the user explicitly asks this agent to take over, including when the other session has expired, record the reassignment and check for active overlapping edits before proceeding. Shared coordination documents may be updated by either agent.
- Completed implementation is `IN REVIEW` until a named independent reviewer checks the change and evidence. Tests passing alone do not establish financial accuracy or permission for live alerts. Log inconsistencies with severity, resolution and verification; do not silently tune trading rules to resolve them.
- Save shared screenshots and analysis with hashes in `evidence/`; preserve originals, capture-time uncertainty and duplicate identities. Reference screenshots are comparison evidence, not verified broker executions or a sufficient training/validation dataset.
- Use subagents, suitable local AI models and primary-source web research when useful. Record model/version, input scope, source links and limitations for material results. AI may explain evidence but cannot approve trades, fabricate measurements or automatically promote trained models.
- Follow the latest explicit user commit/push instruction; older no-commit entries must be marked superseded. Never guess a Git remote. Never commit screenshots containing personal information, credentials, runtime databases or caches.
