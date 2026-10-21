# MarketMind collaboration instructions

Read `CLAUDE.md` for product invariants, `docs/COMMANDS.md` for every command (the one verified list: which shell, which path; edit it when a command changes) and `docs/COLLABORATION.md` for the current development workflow.

The owner approved two equal developers: Claude Code and Codex. Use native task
worktrees and the SQLite coordinator; do not edit another session's checkout.
Only these two provider CLIs may perform development. Do not spawn subagents or
local models for this collaboration system.

The durable task store is authoritative for new coordinated tasks. Historical
board rows are evidence and backlog until explicitly planned. Claim a task before
editing; preserve its lease, scope, contract reservations, heartbeat and evidence.
Scope changes require an explicit task revision. Commit only named paths.

Only the serialized coordinator integrates into `codex/release/<cycle>`. One
consolidated draft PR targets main. No individual implementation PRs, direct main
pushes, automatic merge, production deployment, or protected-setting changes.
The product owner is the sole mandatory reviewer and production authority.

Never read secrets, call broker mutation APIs, place/modify/cancel orders, test
against live services, or discard dirty work. Existing trading and data-integrity
requirements in nested instructions remain in force. Where old instructions
describe shared writable checkouts, Claude as mandatory reviewer, or autonomous
promotion, this owner-approved collaboration workflow takes precedence.

## Non-negotiable rules (architecture, owner 22 Oct 2026)

- Ownership is `docs/architecture/owners.yaml`: one owner per domain (one engine, one rule); `docs/ARCHITECTURE.md`
  section 2 is generated from it.
- Market rules need a primary-source citation (SEBI, NSE, BSE, Kite / Zerodha docs, RBI, DOI) with URL, title and
  retrieved date before they are VALIDATED; no assumptions.
- The guards in `tests/ops/architecture` must never be weakened to pass: move the code to its owner, or add a reasoned,
  ticketed exception that the owner reviews in the PR.
