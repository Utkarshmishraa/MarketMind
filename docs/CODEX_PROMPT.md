# Codex brief — MarketMind minor fixes (owner, 24 Oct 2026)

Paste this at the start of every Codex session. It replaces older Codex workflow guidance.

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
- Shared config and generators: `core/config/settings_registry.yaml`, `core/config/ui/*.json`, `scripts/ui_tokens.py`,
  generated files (e.g. `ui-tokens.css`, `ui-layout.js`; regenerate with the generator instead of editing),
  `docs/architecture/owners.yaml`, `docs/board.json` / `docs/BOARD.md` except through `scripts/tasks.py`.
- Trading logic, risk, alert gates, market rules, money maths, the data layer, security, secrets, Kite.
- The guards in `tests/ops/architecture`, `tests/ops/test_t1530_one_set_per_concept.py`,
  `core/ideas/tests/test_settings_registry.py`: never weaken them to make a change pass.

## Since 31 Oct 2026 (read before any change)
- Layout: `core/` (services `broker`, `ideas`, `trades`, `market_data`, `collector`, `jobs`, `backtest`, `shared`; web app
  `core/web`; config `core/config`) and `ai/` (the local AI app). Browser addresses are `/api/<service>/...`
  (`core/web/lib/front-door-routes.json`). The names MIA / AIAD are retired on screen.
- One job per page, one home per fact (`docs/designs/T-2507-one-job-per-page.md`): never add a fact to a page that is
  not its home; `core/web/tests/fact-homes.test.ts` fails if you do. Plain words on card faces (no PCR, OI, ATM, codes).
- Retire means delete: no dead code, no shims; `bash scripts/cleanup-check.sh` must pass.
- Hand back the line `GUARDS PASSED <sha>` from `scripts\mm.ps1 guards <your worktree>` (PowerShell).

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
3. Make the change. Run only the targeted tests from `docs/COMMANDS.md` (never the full gate, never precheck all) —
   but "targeted" means EVERY test that reaches the files you changed, not only your ticket's new test (owner 29 Oct:
   4 of 9 Codex fixes broke other tests that read the same files). Before you commit:
   - for each changed file, find its tests: `rg -l "<file name without extension>" core/tests core/web/tests tests core/*/tests`
     and run all of them (node, Vitest, pytest) on your archive copy;
   - if you delete or rename a name (function, constant, export), `rg -w <name>` across the repo and fix every caller;
   - shared rules have their own tests that always apply: times and dates only through the shared IST formatter
     (`core/tests/test_t960_ist_format.js`), session times only through `core/shared/session.py` (`test_t492*`), on-screen
     words checked by `t1762*` / `t1601*` style tests — if your change alters text a test checks, update that test in the
     same commit and say why in the ticket;
   - a check that removes a "fallback" must prove the fallback is no longer the only source of what it showed.
   Report the exact test files you ran and their counts in the ticket note.
   In WSL, never run git, precheck or the gate inside a Windows worktree (Known problem 19): test on a copy made with
   `git -c core.eol=lf archive HEAD`. Stop every process you start and delete your copies.
4. Run the guard set before you hand back:
   `wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/core && TMPDIR=/dev/shm /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider ../tests/ops/architecture ideas/tests/test_settings_registry.py ideas/tests/test_settings_enforcement.py ideas/tests/test_t400_no_test_limits.py ../tests/ops/test_t1530_one_set_per_concept.py'`
   (on your archive copy, not on a worktree path). It must pass.
5. Commit by explicit path with a message naming the ticket. Do not push, do not merge, do not open pull requests.
6. `python scripts/tasks.py update T-xxxx --status "IN REVIEW" --sha <sha> --note "Root cause: ...; test: ..."` and
   report to the owner in two lines: what changed, which test proves it, your branch name. Claude merges it.
7. `bash scripts/cleanup-check.sh` must pass; delete scratch files.

## Current round: none (round 10 closed 1 Nov 2026)

Round 10 is closed. Every Codex branch and worktree was merged or deleted on 1 Nov (the list of deleted branch heads is
in `local-data/codex-branches-deleted-2026-11-01.tsv`). The tickets Codex handed back (page loading, error and empty
states that need the shared card grid, the glossary, the Dev board release history) are Claude's now. Board triage
batches 1-4 are recorded in the ticket notes; the lead decides statuses from them.

**Next job:** wait for the lead's next round here. Start from a clean `develop` (`git pull`, `git status` clean, no
leftover worktrees: `git worktree list` shows only `D:\MarketMind`), one worktree per ticket.
