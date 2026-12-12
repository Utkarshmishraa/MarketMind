# MarketMind Owner Guide

**Owner:** User (project owner)

This file consolidates the complete contents of the repository guidance files below. The source text is retained in full under each heading.

---

## Source: CLAUDE.md

# MarketMind — instructions for all coding agents

MarketMind is one repository with two top folders. **core** (`core/`, once MIA, Market Inteli Assist) handles market
data, ideas decisions and risk, trade tracking and the dashboards. **ai** (`ai/`) is the news service (the one news writer and store).
Both run as one Docker stack on the owner's
Windows machine: the live app on http://127.0.0.1:4000, the local copy on http://localhost:3000.
MarketMind is decision support today and is being made ready for automated trading in stages (owner, 19 Nov 2026): **the running system places, modifies or cancels no broker order until the owner switches a stage on** (see Orders below).

New session? Read in this order: this file → `docs/COMMANDS.md` (the one verified command list, with its Known
problems) → `docs/CURRENT_STATE.md` → `docs/BOARD.md` (status block + your tickets). Deeper: `docs/ARCHITECTURE.md`,
`docs/DECISIONS.md`, `docs/OPERATIONS.md`, `docs/PROCESS.md`. Moving to a new machine: `docs/MIGRATION_CHECKLIST.md`.

## Who does what
- **Claude Code is the lead** and does the heavy lifting: services, data correctness, security, performance,
  architecture, the release gate, releases and deploys, and every large or cross-cutting change. Claude reviews and
  merges finished work, and moves tickets to DONE only after a live check.
- **Codex does minor fixes only**, so nothing major breaks: small tickets with named files, a clear acceptance line and
  a test command (copy, labels, small UI or test fixes, one-file bugs). Codex never changes the gate, deploy scripts,
  shared config generators, `docs/architecture/owners.yaml`, `core/config/settings_registry.yaml` or more than a few
  files in one ticket; if a fix needs that, it hands the ticket back to Claude. The Codex brief is
  `owner.md`.
- **The owner** decides WHAT is built, merges the develop -> main pull request and approves anything listed as an owner
  decision on the board.

## Codex ships its own work (owner, 12 Dec 2026)
"codex must be able to push and raise pr too and deploy and release". Codex may merge its **own** finished branches
into `develop`, push `develop`, raise or update the develop -> main pull request, deploy and release. This overrides
every older "do not push, merge or deploy" line in this file and in any Codex brief. Conditions:
- The branch sits on the latest `develop` and its head has `GUARDS PASSED` and `PRECHECK PASSED`.
- Release from `D:\MarketMind` on `develop` with `scripts\mm.ps1 release <sha>` (gate, app, collector, push, pull
  request). A failed gate or post-deploy check stops the release; never `--no-verify` or `-NoGate`.
- Outside 08:15-15:45 IST on trading days. One deploy at a time (the deploy lock refuses a second one).
- Then a read-only check on the live app, recorded on the board with the deployed SHA.
- Never push to `main`, never merge the pull request, never reset, stash or overwrite another agent's work.
- The "Never touch" files, the file limit and the order, secret and Kite rules are unchanged.

## Where to work
- **This repository only** (owner, 4 Oct 2026). The originals are frozen: `D:\Projects\Market Inteli Assist`,
  `D:\Projects\AIAD`, and the GitHub repositories `Utkarshmishraa/MIA` and `Utkarshmishraa/AIAD`.
- **Branches:** only `main` and `develop` exist on GitHub. Each agent works in its own git worktree on a temporary local
  branch; finished work is merged into `develop` (skill `mm-merge-agents`; Codex merges its own) and the worktree and
  branch are deleted.
  No other remote branches, no direct push to `main`, never `--no-verify`. Once per clone:
  `git config core.hooksPath .githooks`.
- **One board:** the task database is the single source of truth (owner, 17 Oct); `docs/board.json` is its committed
  copy and `docs/BOARD.md` is generated from it, never edited by hand. Change a ticket only with
  `python scripts/tasks.py add|update ...` and commit docs/board.json + docs/BOARD.md with the change.

## Non-negotiable rules (details and reasons: `docs/DECISIONS.md`)
- **Orders are staged and owner-gated (owner, 19 Nov 2026: "this has to change, else how are we going to algo and automated trading: we need to work towards readiness").**
  Default and today: `place_order`, `modify_order` and `cancel_order` are never called by the running app and Kite MCP is limited to a
  read-only allowlist. Readiness work is wanted and allowed: stage 0 (now) the dry-run order path that builds the exact Kite request and
  logs it; stage 1 an order layer in its OWN service and package (never inside core services or ai/), switched OFF by default, unreachable
  from a dev machine, per-order owner approval; stage 2 supervised automation only after the readiness gate passes and the owner
  switches it on. Every stage keeps: kill switch, per-order and daily limits, idempotent order ids, reconciliation with the broker,
  an audit log, market-hours/session guard (core/shared/session.py), static-IP/algo-ID compliance (primary sources only). The safety
  tests move with the stage; they are never weakened to pass, and an order call outside the order service still fails the guards.
- **No credential exposure.** Secrets live only on the machine, in the server's Kite env file
  (`SERVER_KITE_ENV_FILE`: `/opt/mia/server/data/.env.local` in the broker container, on the host
  `local-data/docker/server-state/.env.local`). Never read, print, log or commit them.
- **Safe defaults stay on.** MarketMind has no order code and Kite is limited to a read-only allowlist; approval
  checks every alert's quality before it is shown as takeable; a strategy family goes live only when certified and
  approved by the owner.
- **Honest data.** Demo, replay and simulated data are always labelled.
- **No AI in the app (owner, 10 Dec 2026).** The app runs on rules and measured numbers only; no model, no Ollama. The
  copy with AI is on `E:\MarketMind-with-AI-2026-12-10` and tag `with-ai-2026-12-10`.
- **Market rules from primary sources.** Market rules and trading logic are verified from primary sources (NSE,
  SEBI, exchange or broker docs) with URL and date, never from the user's statements (D-004).
- **One owner, enforced (owner, 22 Oct 2026).** Ownership is `docs/architecture/owners.yaml`: one owner per domain,
  and `docs/ARCHITECTURE.md` section 2 is generated from it. A VALIDATED market rule or trading value needs a
  primary-source citation (URL, title, retrieved date) in the settings registry or `strategies.yaml`, otherwise it is
  UNVALIDATED / UNCALIBRATED. The guards in `tests/ops/architecture` (run on every develop push) must never be weakened
  to pass: move the code to its owner, or add a reasoned, ticketed exception for the owner to review.
- **Shared plumbing.** Logging goes only through `shared.observability`. SQLite connections go only through
  `connect_db()` or `Repository.connect()` (WAL + busy_timeout).
- **Gates.** Alert-quality gates fail CLOSED. Personal limits are advisory, never gates (D-006).
- **No Kite on the dev machine.** A dev machine never logs in to Kite: Kite allows one session per API key, so a login
  there would log the live machine out.
- **Every process is time-aware (owner, 24 Oct 2026).** Any decision that depends on the time of day reads the one
  session owner `core/shared/session.py` (session state, pre-open, close and bar finality, holidays, special sessions;
  IST via `ideas.clock`), never its own clock rule or a hard-coded time. Off-market a service serves its last
  good data labelled and never blocks a read on a source that cannot change; in session freshness rules apply; an
  unverified day fails closed.
- **No hold on deploys (owner, 11 Dec 2026).** `deploy/ops.conf` `DEPLOY_SESSION_HOLD=0`: a gated deploy, rollback or
  collector deploy runs at any time, market hours included (a collector restart then loses the ticks of the time it is
  down: say so first). `1` brings back the 17 Nov rules. Still held 08:15–15:45 IST on trading days: heavy jobs and
  rebuilds, the full suite and nightly, the compaction, any WSL shutdown, `mm rest`.
- **Data collection is never touched by a deploy (owner, 28-29 Oct 2026, T-2123).** The collector runs
  in its own compose project `<stack>-feed` with its own image; `scripts/mm.ps1 deploy collector <sha>` is the ONLY way
  to change it, refused 08:15–15:45 IST on trading days (shared.session) with no override. No app deploy, rollback,
  `--remove-orphans` or watchdog restart touches it; a capture problem is an alert, never an automatic restart. The
  night rest after the after-close chain stops everything (both projects; never the PC) and the host watchdog
  starts it all again on a trading morning (MORNING_START) or after a PC restart; the owner's only step is the Kite
  login. The test clock MM_NOW counts only under tests (MM_TEST_CLOCK=1), never in a production change.
- **DONE needs live evidence.** A ticket moves to DONE only after a recorded live check on the live app (evidence in
  the board row or the day's check list). Code review or passing tests alone means IN REVIEW.

## Local read-only command allowlist (owner review draft)

For repository inspection, Codex may run read-only commands such as `git status`, `git diff`, `git log`, `rg`, and
`python scripts/tasks.py list|show`. Targeted test and guard commands may be run as documented in
`docs/COMMANDS.md`. Writes remain limited to the ticket's branch and named files; board changes go through
`python scripts/tasks.py` in `D:\MarketMind`. Never allow commands that read secrets, log in to Kite, call broker
mutation APIs, or modify protected files (push, merge and deploy: see "Codex ships its own work"). This text documents a proposed local
permission allowlist; it does not change Codex application permissions.

## Workflow
1. **Ticket first** (owner, 9 Oct 2026): every development request becomes a ticket (what, files, acceptance, test
   command, owner) before work starts; the row is updated at every step (IN PROGRESS, then IN REVIEW with the commit
   SHA). Anything noticed along the way becomes a new ticket, not extra code.
2. **Change code with tests that fail on the old behaviour** (a unit or component test of the changed behaviour, on
   mocked data with a fixed clock; never pixels). How a page looks is checked live in Chrome (skill `mm-live-check`).
   No screenshot baselines or screenshot capture in any test (owner 24 Oct 2026).
   A defect closes only with its root cause in the board row and a regression test the release gate runs; no sleeps,
   silent catches or weakened assertions as fixes. A defect that comes back is tagged RECURRING and gets an
   investigation of shared state, data flow and deploy history before any fix.
3. **Test tiers** (owner 28-29 Oct 2026, T-2123, `docs/PROCESS.md` 5b): while developing run only the targeted tests
   of the changed area (commands in `docs/COMMANDS.md`); a push to `develop` runs the dev gate (syntax + the
   architecture lane); every deploy is gated by the change-impact gate (`scripts/mm.ps1 gate`: the guards, the tests
   the change reaches, and always the safety tests: no order path, read-only Kite, no secrets; data-integrity tests on
   a schema change, collector continuity tests on capture code; on a web change also the browser set: the 40
   Playwright specs of `core/web/playwright.config.ts` BROWSER_SET, T-2307; every Playwright run is off through 5 Jan 2027,
   owner 5 Dec, `deploy/ops.conf` PLAYWRIGHT_OFF_UNTIL: no agent runs it until then). The full suite runs nightly
   off-market as a report, never a blocker; its failures become tickets. After a deploy: the HTTP post-deploy check
   (container health + key reads), no browser test. Never run heavy test suites in market hours.
   Before hand-back or merge (T-4049, owner 17 Nov 2026) the branch's head carries `GUARDS PASSED <sha>`
   (`scripts/mm.ps1 guards <worktree>`) and `PRECHECK PASSED <sha>` (`scripts/mm.ps1 impact <worktree>`: the release
   gate's own runner on that diff, so the gate fails on nothing the author could have seen).
4. **Clean up before you report done** (owner, 18 Oct 2026): delete scratch files, remove your worktree and merged
   branches, delete tests and code your change made dead; `bash scripts/cleanup-check.sh` must pass. Retiring something
   means deleting it (no shims or compatibility aliases). Commit by explicit path.
5. **Release:** run the gate on the exact develop SHA, deploy it with `scripts/mm.ps1 deploy <sha>`, check it live,
   push `develop` and raise (or update) the develop -> main pull request for the owner to merge. Release after every
   major feature and whenever develop is 10 commits ahead of main.

Folder notes: `core/AGENTS.md` (service boundaries) and `ai/AGENTS.md` add detail for their folders; where any older
document disagrees with this file, this file wins.

---

## Source: docs/CODEX_PROMPT.md

# Codex brief — MarketMind minor fixes (owner, 24 Oct 2026)

Paste this at the start of every Codex session. It replaces older Codex workflow guidance.

---

You are Codex working on MarketMind (repository `D:\MarketMind`, branch `develop`). **Your role: minor fixes only, so
nothing major breaks.** Claude Code is the lead: it does all large, cross-cutting and risky work. You merge, push,
deploy and release your own work as "Codex ships its own work" says. The owner merges the develop -> main pull request.

Before you start, read `owner.md` (rules), `docs/COMMANDS.md` (the one command list; read its Known problems first)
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
  `core/web`; config `core/config`) and `ai/` (the news service). Browser addresses are `/api/<service>/...`
  (`core/web/lib/front-door-routes.json`). The names core / ai are retired on screen.
- One job per page, one home per fact (`docs/designs/T-2507-one-job-per-page.md`): never add a fact to a page that is
  not its home; `core/web/tests/fact-homes.test.ts` fails if you do. Plain words on card faces (no PCR, OI, ATM, codes).
- Retire means delete: no dead code, no shims; `bash scripts/cleanup-check.sh` must pass.
- Hand back the line `GUARDS PASSED <sha>` from `scripts\mm.ps1 guards <your worktree>` (PowerShell), and the line
  `PRECHECK PASSED <sha>` from `scripts\mm.ps1 impact <your worktree>` (T-4049: what the release gate runs for your diff).

## Hard rules (from `owner.md`)
- Never place, modify or cancel a broker order; never read, print, log or commit secrets; never log in to Kite.
- No changes 08:15–15:45 IST on trading days.
- Every fix has a test that fails on the old behaviour. UI fixes: a Vitest component test on mocked data with a fixed
  clock asserting behaviour (never pixels; no screenshots); Playwright runs are off through 5 Jan 2027 (owner, 5 Dec,
  `deploy/ops.conf` PLAYWRIGHT_OFF_UNTIL), so do not run them. No sleeps, silent catches or weakened assertions.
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
5. Commit by explicit path with a message naming the ticket. Then ship it as "Codex ships its own work" says.
6. `python scripts/tasks.py update T-xxxx --status "IN REVIEW" --sha <sha> --note "Root cause: ...; test: ..."` and
   report to the owner in two lines: what changed, which test proves it, the released SHA.
7. `bash scripts/cleanup-check.sh` must pass; delete scratch files.

## Current round: Round 11 (2-4 Nov 2026)

Owner, 2 Nov night: Codex works this list until Claude is back (Wed 4 Nov night). Round 10 is closed (branches deleted
1 Nov, list in `local-data/codex-branches-deleted-2026-11-01.tsv`). Every task below was checked against today's
`develop` (be056cf4d) and kept to at most 3 source files plus its test. 38 tasks; work them in the order given.

### Round 11 rules (on top of everything above)
- **One branch per task**, made from the latest `develop`, in its own worktree (`git worktree add ..\MarketMind-r11-NN
  -b codex/r11-NN-<word> develop`). Never two tasks on one branch; rebase on `develop` before you hand back (several
  tasks add one line to the same guard test: keep both lines when you rebase).
- **Board: only through the lead this round.** Do NOT run `scripts/tasks.py update`. Your hand-back note (below) is what
  the lead writes into the ticket. Find your task's ticket id with `python -X utf8 scripts/tasks.py list --owner Codex`
  (new tickets start with `R11-NN` in the title); read it with `show`.
- **Time:** Tue 3 and Wed 4 Nov are trading days. Editing in your worktree is fine any time (nothing of yours reaches
  the live app), but run more than one test file or the guards only outside 09:15-15:30 IST. Never
  deploy, never push, never merge, never touch `main`; no Kite, no secrets, no live-app writes.
- **API addresses changed on 2 Nov (T-2681):** the service name appears once: `/api/ideas/status`,
  `/api/ideas/operations/slow`, `/api/trades/personal/positions`, `/api/broker/...`. The old doubled form
  (`/api/ideas/api/ideas/...`) answers 404. Any route mock or URL you write uses the new form
  (`core/web/lib/front-door-routes.json`).
- **Tests that fail on the old behaviour** (unit / component / node / pytest on mocked data with a fixed clock; no
  screenshots, no pixel checks). Run every test that reaches the files you change (step 3 above) on a Linux copy of
  your committed HEAD (`git -c core.eol=lf archive`, unpacked under `/dev/shm/r11-NN`, deleted afterwards), with the
  commands in `docs/COMMANDS.md` (section "Tests", bullet "One client unit-test file"; a WSL script file, run through
  `scripts/wsl-run.sh`). In the task list, **VT** `<files>` = Vitest files in `core/web` through
  `scripts/collaboration-targeted.sh`; **NODE** `<file>` = `node --test` from `core/`; **PY** `<dir>` `<files>` = the core
  venv's pytest from that folder of the copy.
- **Plain words** on screen: no service names (Tracker, Orchestrator, core, ai), no ticket or rule ids (T-123, R-083,
  D-006), no raw codes. "Your trade record" / "MarketMind" instead of a service name. One home per fact
  (`core/web/tests/fact-homes.test.ts`). Segment-generic: wording works for option buy and sell, equity and futures.
- **No duplicates:** where a task replaces a local copy (time, money, palette), delete the copy in the same commit and
  add the file to the guard that keeps it gone. Retire means delete (no shims, no aliases).

### Tasks (priority order)

**P2: plain words on screen (service names and ticket ids)**

2. **R11-02** Trades: "Trade Tracker" on the manual journal. Files: `core/web/components/ManualTradeJournal.jsx`. Acceptance:
   no "Tracker" in any visible string, title or error (lines ~40, 48, 83, 115, 136, 304); same meaning in plain words.
   Test: VT a new `tests/r11-trades-plain-names.test.js` that reads the file's string literals and fails on
   `/Tracker/` (the test grows with R11-03..05).
3. **R11-03** Trades list: "Trade Tracker" / "Tracker" words. Files: `components/personal/PersonalTrades.jsx`,
   `PnlContractFigures.jsx`, `plain.js`. Acceptance and test as R11-02 (add the 3 files to the same test);
   VT `tests/r11-trades-plain-names.test.js` + every test that imports these files.
4. **R11-04** Trade file: "Tracker" and the rule id "(R-083)" in titles. Files: `components/personal/TradeFile.jsx`,
   `components/personal/teaching.js`. Acceptance: no "Tracker" and no `R-\d+`/`T-\d+` in a visible string or title.
   Test: as R11-03.
5. **R11-05** Trades model words: "Tracker", "(R-16)", "(T-2113)". Files: `components/personal/model.js`,
   `components/personal/trades-kpis.jsx`, `lib/personal-trades.js`. Acceptance: as R11-04 (the `source:` lines a drawer
   shows count as visible). Test: as R11-03 + `tests/trades-history-kpis.test.jsx`, `tests/personal-trades-page.test.jsx`.
6. **R11-06** Charts: "Tracker" and ticket ids in notes and help. Files: `components/chart/model.js` (T-364, "Tracker
   data" notes), `components/chart/chart-kpis.js`, `components/chart/LiveChartView.jsx` (line ~408). Acceptance: no
   "Tracker", no `T-\d+` in visible text. Test: VT new `tests/r11-chart-plain-words.test.js` + the chart tests that
   import these files (`rg -l "chart/model|chart-kpis|LiveChartView" core/web/tests`).
7. **R11-07** Chart help text cites T-361 / T-364. Files: `components/chart/teaching.js`. Acceptance: no ticket ids;
   meaning kept. Test: add the file to `tests/r11-chart-plain-words.test.js`.
8. **R11-08** Market-strip help cites R-38 / R-39. Files: `components/shell/teaching.js`. Acceptance: no rule ids (the NSE
   circular number may stay: it is the primary source). Test: VT new `tests/r11-help-no-ids.test.js` (this test grows with
   R11-09..11).
9. **R11-09** Backtest help cites D-011. Files: `components/backtesting/teaching.js`, `backtest-screens.js`. Test: as R11-08.
10. **R11-10** Holdings and Settings cite D-31 / D-006. Files: `components/portfolio/holdings-template.jsx`,
    `components/settings/teaching.js`. Test: as R11-08.
11. **R11-11** Desk words cite T-400, T-882, D-006, D-05. Files: `lib/desk-logic/desk-model.js` (~105, 362, 431),
    `desk-day.js` (~185), `desk-format.js` (~289). Test: as R11-08 + NODE `tests/test_t960_ist_format.js` + `bash
    scripts/test-js.sh` (Desk node tests) off-market.
12. **R11-12** Guard: no ticket or rule id in any visible string. After R11-04..11 are merged: one VT test that scans
    string literals and JSX text in `core/web/{components,lib,app}` (comments and `lib/ui-layout.js` excluded) for
    `\b(T|R|D|AT|KT)-\d{2,4}\b`. Files: new `core/web/tests/r11-no-ids-on-screen.test.js` only; it replaces the
    per-task tests of R11-08 (delete those). Hand back if anything outside those files still fails.

**P2: one money format, no silent failures**

13. **R11-13** Rupees built by hand in shared words. Files: `lib/carry-words.js`, `lib/strategy-register.js`. Acceptance:
    use `exactMoney` / `kpiMoney` from `lib/ui-core/money.js`; no `` `₹${`` left; same text. Test: VT a new
    `tests/r11-one-money-format.test.js` (fails on `₹\$\{`) + `tests/strategy-register.test.jsx`.
14. **R11-14** Same for `components/dashboard/ResearchDrawer.jsx` and `components/backtesting/BacktestScreens.jsx`.
    Test: add both to `tests/r11-one-money-format.test.js`.
15. **R11-15** Same for `components/market-insight/Questions.jsx` (8 places). Test: as R11-14.
16. **R11-16** Same for `components/personal/model.js` (after R11-05). Test: as R11-14 + the personal tests.
17. **R11-17** Dead module: `lib/stock-decision.js` has no caller (only its own test). Delete it and
    `tests/stock-decision.test.js`. Acceptance: `rg -w stock-decision core` empty; Vitest suite still collects.
18. **R11-18** Dead module: `lib/decision-envelope.js` has no caller. Delete it and `tests/decision-envelope.test.js`.
    Acceptance and test as R11-17.
19. **R11-19** Silent catches in `core/broker/src/services/fact_checker.py` (lines ~71, 98: `except Exception: pass`).
    Acceptance: each logs one warning through the module logger with the error type (no secrets, no raw bodies) and keeps
    the same return; a missing value stays None (never a made-up 0). Test: PY core/broker new
    `tests/test_r11_fact_checker_failures.py` (caplog sees the warning; fails on old code).
20. **R11-20** Same for `services/company_research_service.py` (~848, 867, 895). Test: PY core/broker
    `tests/test_company_research_service.py` + a new failing-case test.
21. **R11-21** Retired (T-3610, 15 Nov 2026): the broker ticker scanner and its tests are deleted.
22. **R11-22** Same for `services/portfolio_service.py` (~62, 437, 449). Test: PY core/broker
    `tests/test_ft49_portfolio_view.py` + new test.
23. **R11-23** Same for `services/recommendation_service.py` (~43, 65).
    Test: PY core/broker `tests/test_recommendation_no_invented_stats.py` + new test.
24. **R11-24** Same for `services/holdings_sync_service.py` (~318) and `services/broker_config_service.py` (~90).
    Test: PY core/broker `tests/test_holdings_sync_kite_only.py tests/test_holdings_unknown_values.py` + new test.
25. **R11-25** Retired (T-3610, 15 Nov 2026): the stock line was the deleted broker ticker scanner's.

**P3: one time format (lib/ist-format.js; the Desk files use lib/desk-logic/desk-format.js)**

Each task: replace the file's own `toLocaleTimeString` / `toLocaleString(... timeZone)` / `Intl.DateTimeFormat` with the
shared helper (`istClock`, `istDate`, `istDateTime`, `istDateKey`, `istDateWeekday`), same visible text, and add the file
to `core/web/tests/ist-format-guard.test.js` TARGETS (the Desk ones to `core/tests/test_t960_ist_format.js`). Test: VT
`tests/ist-format-guard.test.js` (NODE `tests/test_t960_ist_format.js` for Desk files) + every test that imports the file.

26. **R11-26** `components/alerts-global/alert-box.js` (~111) and `AlertBox.jsx` (~31).
27. **R11-27** `components/backtesting/model.js` (~25) and `components/chart/display.js` (~130).
28. **R11-28** `components/personal/execution.js` (~15) and `components/settings/model.js` (~54); also the one "Tracker"
    word in `execution.js` (~54).
29. **R11-29** `components/system/storage-model.js` (~85) and `components/system/SystemStatus.jsx` (~30).
30. **R11-30** `lib/ask-marketmind.js` (~97-98), `lib/option-context.js` (~77), `lib/trading-window.js` (~41).
31. **R11-31** Desk: `lib/desk-logic/desk-ai.js` (~57) and `desk-watch.js` (~63) onto `desk-format.js`; add both to
    `core/tests/test_t960_ist_format.js` TARGETS.
32. **R11-32** `lib/desk-logic/alerts-fx.js` (~124) builds its own IST day with `toLocaleDateString`; use
    `desk-format.js`, and extend the t960 regex to `toLocaleDateString` (the guard grows, never weakens).

**P3: palette, tests, docs**

33. **R11-33** `components/personal/PersonalTrades.module.css` keeps its own copy of the whole light and dark palette
    (lines 5-18). Use the shared tokens (`app/ui-tokens.css`: `--bg`, `--panel`, `--text`, `--crit`, ...); delete the copy.
    Acceptance: no hex or rgb() in the file; light and dark both follow the tokens. Test: VT add the file to
    `tests/t1057-shared-palette.test.js` (path relative to components).
34. **R11-34** Same for `components/settings/Settings.module.css` (lines 5-16).
35. **R11-35** (T-2640) `core/shared/observability/tests/service_token_setup.py:19` makes an `mm-service-token-*` folder per
    test process in /dev/shm and never removes it. Files: that file. Acceptance: the folder is removed at process exit
    (or a pytest tmp path is used); no leftover after a run. Test: PY core `shared/observability/tests` then `ls
    /dev/shm | grep -c mm-service-token` is 0.
36. **R11-36** `core/ideas/tests/test_market_context.py` (~470-496) waits on wall time (`asyncio.sleep(0.35/0.5/1.1)`
    against a 0.3 s cache) and asserts `< 0.1 s`. Drive it with the service's clock or an event instead of sleeps; if a
    real elapsed bound must stay, mark it `pytest.mark.timing` (`tests/ops/test_t1709_timing_marker.py`). Test-only. Test:
    PY core `ideas/tests/test_market_context.py` 5 runs in a row green.
37. **R11-37** Same for `core/ideas/tests/test_premarket_plan.py` T-966 test (~160-190: `sleep(0.06)`, `sleep(0.5)` "the
    background build lands"): await the build task or an event. Test: PY core `ideas/tests/test_premarket_plan.py`.
38. **R11-38** Docs name files that no longer exist: `docs/COMMANDS.md` ~473 (`t1601-react-desk-context-review.spec.ts`),
    `docs/DECISIONS.md` (`order_margin_service.py`, now `core/broker/src/services/margins_service.py`),
    `docs/ARCHITECTURE.md` ~286 (`ai/api/knowledge_routes.py`; find where the routes live with `rg -l knowledge ai/src`).
    Name the current file or delete the sentence; never touch section 2 (generated). Test: PY . `tests/ops/test_commands_doc.py`
    + guards.

### Hand back (every task)
Two lines to the owner, and the same text as your final message for the lead:
`R11-NN T-xxxx | branch codex/r11-NN-<word> | <sha> | Root cause: ... | Tests: <files> <counts> | GUARDS PASSED <sha8> | PRECHECK PASSED <sha8> | CLEANUP PASSED`
(`scripts\mm.ps1 guards <your worktree>` in PowerShell gives the GUARDS line, `scripts\mm.ps1 impact <your worktree>` the
PRECHECK line; `bash scripts/cleanup-check.sh` the other).
Do not merge or push; the lead merges after 4 Nov. Keep the worktree until the lead says it is merged.

**When a task turns out bigger** (more than 3 source files, a protected file, trading logic, a server contract, or a
test you would have to weaken): stop, commit nothing of it, and hand back `R11-NN HANDED BACK: <what you found, files,
why>`. No partial merges: a task is either complete with its test or handed back untouched.
