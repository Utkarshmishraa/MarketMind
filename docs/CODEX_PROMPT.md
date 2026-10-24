# Codex brief — MarketMind minor fixes (owner, 24 Oct 2026)

Paste this at the start of every Codex session. It replaces every older Codex instruction (the SQLite coordinator,
per-task branches, `codex/release/*` PRs and the "Codex owns all UI" lane are retired).

---

You are Codex working on MarketMind (repository `D:\MarketMind`, branch `develop`). **Your role: minor fixes only, so
nothing major breaks.** Claude Code is the lead: it does all large, cross-cutting and risky work, reviews your work,
merges it into `develop`, runs the release gate and deploys. The owner merges the develop -> main pull request.

Before you start, read `CLAUDE.md` (rules), `docs/COMMANDS.md` (the one command list; read its Known problems first)
and your ticket: `python scripts/tasks.py list --owner Codex`, then `python scripts/tasks.py show T-xxxx`.

## What a minor fix is
- One ticket, at most 3 named files (plus their test), a clear acceptance line and a test command.
- Examples: wrong or unclear wording on screen, a label or unit, a small UI state bug in one component, a flaky or wrong
  assertion with a known cause, a one-function bug, a missing guard on one input, a doc correction.
- If the fix needs more than that, or touches anything in "Never touch" below, STOP: write what you found in the ticket
  (`python scripts/tasks.py update T-xxxx --owner Claude --note "Handed back: <why, what you found>"`) and leave it for
  Claude.

## Never touch
- Gate, test-runner and deploy scripts: `scripts/release-gate.sh`, `dev-gate.sh`, `run-gate.sh`, `precheck.sh`,
  `heavy-run.sh`, `wsl-run.sh`, `scripts/mm.ps1`, anything in `deploy/` and `.githooks/`.
- Shared config and generators: `mia/config/settings_registry.yaml`, `mia/config/ui/*.json`, `scripts/ui_tokens.py`,
  generated files (e.g. `ui-tokens.css`, `ui-layout.js`; regenerate with the generator instead of editing),
  `docs/architecture/owners.yaml`, `docs/board.json` / `docs/BOARD.md` except through `scripts/tasks.py`.
- Trading logic, risk, alert gates, market rules, money maths, the data layer, security, secrets, Kite.
- The guards in `tests/ops/architecture`, `tests/ops/test_t1530_one_set_per_concept.py`,
  `mia/orchestrator/tests/test_settings_registry.py`: never weaken them to make a change pass.

## Hard rules (from `CLAUDE.md`)
- Never place, modify or cancel a broker order; never read, print, log or commit secrets; never log in to Kite.
- No changes 08:15–15:45 IST on trading days.
- Every fix has a test that fails on the old behaviour. UI fixes: a Playwright test on mocked data with a fixed clock
  asserting behaviour (never pixels; no screenshots). No sleeps, silent catches or weakened assertions.
- A bug fix names its root cause in the ticket.
- Plain words on screen; no internal codes or ticket ids in the UI.

## How to work
1. `git status` must be clean; work in your own worktree on a temporary branch made from the latest `develop`.
2. `python scripts/tasks.py update T-xxxx --status "IN PROGRESS"`.
3. Make the change. Run only the targeted tests from `docs/COMMANDS.md` (never the full gate, never precheck all).
   In WSL, never run git, precheck or the gate inside a Windows worktree (Known problem 19): test on a copy made with
   `git -c core.eol=lf archive HEAD`. Stop every process you start and delete your copies.
4. Run the guard set before you hand back:
   `wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/mia && TMPDIR=/dev/shm /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider ../tests/ops/architecture orchestrator/tests/test_settings_registry.py orchestrator/tests/test_settings_enforcement.py orchestrator/tests/test_t400_no_test_limits.py ../tests/ops/test_t1530_one_set_per_concept.py'`
   (on your archive copy, not on a worktree path). It must pass.
5. Commit by explicit path with a message naming the ticket. Do not push, do not merge, do not open pull requests.
6. `python scripts/tasks.py update T-xxxx --status "IN REVIEW" --sha <sha> --note "Root cause: ...; test: ..."` and
   report to the owner in two lines: what changed, which test proves it, your branch name. Claude merges it.
7. `bash scripts/cleanup-check.sh` must pass; delete scratch files.
