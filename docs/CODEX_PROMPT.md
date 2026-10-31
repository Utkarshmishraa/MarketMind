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

## Current round: round 10 (31 Oct 2026)

**First, three minor fixes, one at a time, each in its own worktree branch.** Use the normal "How to work" steps above,
and hand back the `GUARDS PASSED <sha>` line for each.
1. **T-2533:** web strings that still say "Orchestrator" or "Signal engine" to a user.
   - Do not touch these folders: `components/system`, `components/backtesting`, `components/paper-ledger`,
     `components/ai`, `tests/e2e`. Another agent is working in them now.
   - Extend `core/web/tests/t2508-no-codenames.test.js` so it checks both words.
2. **T-2534:** the Holdings stock pop-up draws its own candle chart. Replace the chart with "Open <symbol> in Charts ›".
   Delete the chart files and their CSS/tests if nothing else imports them.
3. **T-2535:** the service tables in `core/AGENTS.md` and `ai/AGENTS.md` still use old names. Change them to broker,
   ideas, trades, market-data and collector. Docs only; every rule stays word for word.

4. **T-2537:** server-sent text that the web shows still says "Orchestrator" or "Signal engine". Use plain words.
   Never change stored values, field names, env names or log event names. Leave `core/ideas/header_facts.py` alone.
   Extend `tests/ops/architecture/test_t2508_no_codenames.py` to cover both words. Extending a guard is allowed;
   weakening one is not.

5. **T-2538 to T-2572,** one page area at a time (Dashboard, Desk, Trades, Options, Charts, News), in this order per
   area:
   - accessible names
   - honest empty states
   - loading states
   - plain error states with Retry
   - KPI help text (T-2567 to T-2572)
   - then T-2550 page help text, T-2551 glossary, T-2552 README, T-2553 MVC ledger, T-2554 Dev board release history

   `python scripts/tasks.py list --owner Codex` lists them. Never touch `components/system`, `backtesting`,
   `paper-ledger`, `ai` (except `ai/news`, which is yours) or `tests/e2e` while the lead says other agents work there.

`python scripts/tasks.py show T-xxxx` has each ticket's files, acceptance line and test command. T-2533 is done and
merged.

**Then, the board triage below, batch 2 onward, until every IN REVIEW ticket has a round-10 note.** Work in batches of 50.
Hand back after each batch. For UNCLEAR, say in one line what would settle it: a file, a page or a session check.

### Board triage

This round changes **no code**: it writes ticket notes only, through
`python scripts/tasks.py update T-xxxx --note "..."`. Never change a ticket's status or owner in this round. The lead
decides those from your notes.

**Why.** On 31 Oct the app was reorganised:
- one job per page (T-2507)
- services and folders renamed (T-2508: `core/`, `ai/`, `/api/<service>`)
- the Desk backend (T-2509)
- Health checks moved to the server (T-2514)

There are 461 tickets IN REVIEW, many from 9 to 29 Oct. A good share now describe screens, cards, files or addresses
that no longer exist. A DONE needs a live check, and the lead can only check what still exists.

**For each IN REVIEW ticket** (`python scripts/tasks.py list | grep "IN REVIEW"`), oldest first, work in batches of 50.
Add one note that starts with exactly one of these words:
- `SUPERSEDED:` the behaviour, card, page or file it changed was deleted or replaced on 31 Oct. Name the replacing
  ticket, file or commit (`git log --oneline -S "<name>"`, `rg -w <name> core ai`).
- `STILL-VALID:` the change is still in the code. Give where to see it live (page, card, drawer, or API address with
  the new `/api/<service>` form) and what to look for, in one line. The lead uses this line for the live check.
- `NEEDS-SESSION:` same as STILL-VALID, but it can only be seen in market hours (09:15-15:30 IST on a trading day).
- `UNCLEAR:` you could not tell. Say what you checked.

**Rules.**
- Read-only on code.
- Notes in plain words: one or two lines, no ticket-speak.
- Never weaken or delete tests. Never touch `docs/board.json` by hand.
- Commit `docs/board.json` and `docs/BOARD.md` after each batch of 50, by explicit path, with the message
  `board: Codex round 10 triage batch N`.
- Do not push.

**Hand back** after each batch, in two lines: counts per word and the commit SHA.
