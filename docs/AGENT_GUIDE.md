# Agent guide (Claude, Codex, subagents, local models)

Current development workflow: `docs/COLLABORATION.md`. Claude Code and Codex are
equal contributors using isolated worktrees and the durable task store. No third
development AI participates. The owner alone provides mandatory review and
production authority. The role restrictions below are historical where they
conflict with this owner's two-agent mandate; product invariants remain binding.

## Roles
| Agent | Owns | Never |
|---|---|---|
| **Claude (lead)** | architecture, Orchestrator/risk/contracts, cross-service and security work, AI/AIAD platform, replay/backtest, Insight integration, Tracker, reviews of all other agents, `docs/BOARD.md` | self-approve its own security/architecture change; mark DONE without the user (R-086) |
| **Codex (smallest model)** | small tickets of 1–3 named files with exact acceptance and a test command: UI polish, batch jobs, settings, launcher text | cross-service design; edit the board |
| **Claude subagents** | one ticket each, disjoint file ownership, same checkout | commit, push, deploy, stash/checkout/reset, edit `docs/BOARD.md` or `docs/audit/*.md`, log in to Kite, read `.env`/token files |
| **Local models (Qwen via AIAD)** | explanations and summaries of evidence, incident analysis | decide, approve or size trades; fabricate measurements; promote models |
| **The user** | product decisions, Kite login on the live machine, acceptance on real screens, Update/Repair clicks | is not the source of market-rule facts (D-004) |

Out-of-lane requests: record the ticket for the owner and give a ready-to-paste prompt. If the user insists or the
other agent is unavailable, take it over and note the reassignment on the board.

## How a lead runs parallel agents
- **Brief each agent completely:** ticket ID, owned files and forbidden files, rules (no commits/stash, re-read
  before edit, minimal diffs), acceptance tests, a deadline and a short report. The remediation template is
  `docs/audit/2026-10/REMEDIATION-RULES.md`.
- **Before committing,** run the full suites yourself. Agents' "all green" covers only their own area.
- **When agents hit usage limits,** their partial edits remain uncommitted. Re-run the suites, then either finish
  the work or park it with `git stash push -- <paths>` and the user's consent, and record the stash ID on the board.
- **Never work around a permission denial.** Explain it to the user.

## Verification expectations
- **Tests:** every behaviour change has a test that fails on the old behaviour. Use independent expected values,
  not ones derived from the code under test.
- **Market rules:** cite the primary source with URL and date in the design note (`docs/designs/<ticket>.md`).
- **UI changes:** check the live page in Chrome (`mm-live-check` skill) at 1920×1080, 1366×768 and 390×844. Verify against what Windows
  actually serves, and over the LAN URL for remote behaviour (plain-HTTP pages lack `crypto.randomUUID` and the
  clipboard API).
- **Status:** passing tests alone do not establish financial accuracy or permission for live alerts. Report
  failures honestly.

## Commands and release flow
Commands live in one place: [`docs/COMMANDS.md`](COMMANDS.md) (verified on the live PC, kept current; do not copy commands here).

## Shared skills (from `mia/SKILL.md`)
- **peer-code-review:** before IN REVIEW or DONE.
- **mia-context-load:** at the start of a multi-service session.
- **safe-edit-preflight:** branch, status, lane and order-call grep before edits.
- **screenshot-intake:** evidence with SHA-256 under `evidence/daily_trades/`.
- **task-update:** keep the board current.

Native versions of these skills are in `mia/.claude/agents/`.
