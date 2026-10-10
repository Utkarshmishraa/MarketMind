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
- **UI changes:** check screenshots at 1920×1080, 1366×768 and 390×844 (read them). Verify against what Windows
  actually serves, and over the LAN URL for remote behaviour (plain-HTTP pages lack `crypto.randomUUID` and the
  clipboard API).
- **Status:** passing tests alone do not establish financial accuracy or permission for live alerts. Report
  failures honestly.

## Commands (WSL commands run from PowerShell; Git Bash mangles `/mnt` paths and `$`)
`<repo>` is `/mnt/c/DONOTDELETE/MarketMind` on the live laptop LAPTOP-33V4IGM1 (the WSL path of your checkout elsewhere);
the venv is `/opt/mia/.venv` (= `/opt/marketmind/mia/.venv`).
```powershell
# Python suites (the gate's venv)
wsl.exe -d Ubuntu-22.04 -- bash -c "cd <repo>/mia && /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider orchestrator/tests trade_tracker/tests insight_data/tests signal_engine/tests"
# Athena (run from its folder inside WSL)
wsl.exe -d Ubuntu-22.04 -- bash -c "cd <repo>/mia/athena/app/ai && /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider tests"
# Dashboard JS
node --test mia/tests/*.js
# Client vitest (WSL copy of vitest; Windows node_modules lacks next). One file or omit for all.
wsl.exe -d Ubuntu-22.04 -- bash -c "cd <repo>/mia/athena/app/client && /opt/mia/athena/app/client/node_modules/.bin/vitest run tests/web-access.test.js"
# Ops / PowerShell policy
wsl.exe -d Ubuntu-22.04 -- bash -c "cd <repo> && /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider tests/ops"
# Everything, on an exact commit (what the pre-push hook runs; ~10-20 min)
wsl -d Ubuntu-22.04 -- bash <repo>/scripts/release-gate.sh HEAD
# Board summary after board edits
py -3 scripts/board_summary.py
```
- **Client vitest** needs the WSL copy: `next` is missing from the Windows `node_modules`. The gate runs it.
- **WSL one-liners:** use script files in the session scratchpad or `scripts/.tmp_*.sh`, and delete them afterwards.

## Release flow
1. Commit by path.
2. `git push origin product-review-2026-10:develop`. The gate runs; pass is required.
3. Push `product-review-2026-10:main` and `product-review-2026-10:product-review-2026-10`.
4. The user clicks Update MarketMind on the live machine, outside 08:15–15:45 IST.

Optional dev deploy: `git branch -f develop <commit>`, then `wsl -d Ubuntu-22.04 -u root -- marketmind update develop`
(this deploys the LOCAL develop ref).

## Shared skills (from `mia/SKILL.md`)
- **peer-code-review:** before IN REVIEW or DONE.
- **mia-context-load:** at the start of a multi-service session.
- **safe-edit-preflight:** branch, status, lane and order-call grep before edits.
- **screenshot-intake:** evidence with SHA-256 under `evidence/daily_trades/`.
- **task-update:** keep the board current.

Native versions of these skills are in `mia/.claude/agents/`.
