# MarketMind process rules (T-255, R-078)

Who does what, branches, worktrees and the release flow are in the root `CLAUDE.md`; this file adds the process rules.

Binding for the user and every agent. Source: `543472879:docs/reviews/2026-10/07-product-pmo.md` sections 3.3 and 4 and the
user's mandate of 5 Oct 2026 ("stable first; every change has a recorded reason"). Where the PMO report says
"proposed", this file is the rule once the user has accepted decision D2 (change freeze); the tools already enforce
the freeze. If a rule here and a tool disagree, the tool is a bug: open a finding.

## 1. Definition of Ready (a ticket may enter Now only when all are true)

1. A requirement id (R-nnn) with one sentence of why. No R-id, no ticket.
2. Acceptance steps the user can check on the live machine, written as steps and expected result.
3. Sign-offs on the ticket: PMO go (scope, priority, release); Architect (design decision, or "no design needed");
   trading-domain researcher with sources if a trading behaviour is touched; the user if the item is on the
   "only the user decides" list (sections 8 and 9).
4. Named files/owner, test command, rollback note.
5. One evening's work or less; otherwise split.

## 2. Definition of Done

1. Tests added and the targeted tests of the changed area pass (section 5b); the one release gate is green on the
   exact commit before it is deployed.
2. Reviewed by an agent that did not write the change, in a fresh context, against the safety rules of `CLAUDE.md`
   and the service boundaries of `core/AGENTS.md`. The reviewer writes what it ran, not only "APPROVED".
3. Soak: one full replayed session with zero unhandled exceptions and the expected counts.
4. Deployed to the live machine in the release window (section 3); the post-deploy check (T-2123: every covered
   container healthy and its key HTTP reads answering, `scripts/post_deploy_check.py`, run by `mm deploy`) passes.
5. **User acceptance on the live machine.** Until then the status is AWAITING USER, not DONE.

## 3. Session hold and release window (T-3802, owner 17 Nov 2026: "Only collector deployment should be blocked in market hours")

**GPU and local AI during the freeze (AI resource panels, 8 Oct):** no manual `ollama run`, `ollama pull` or model
benchmarks, and no GPU-heavy apps (games, video editors, browser hardware acceleration experiments) between 08:15 and
15:45; keep at least 1 GiB of VRAM free so the warmed model stays fully on the GPU (the morning check warns when it does not).

| Window (IST) on an NSE trading day | Rule |
|---|---|
| 08:15 - 15:45 | **Session hold.** A gated `scripts/mm.ps1 deploy <sha> [service ...]` runs: it restarts only the app services the change reaches (web, broker, trades, ideas, jobs, ai) and says which restart and which keep running; market-data only with the owner's written reason (`-OwnerReason`: a restart drops the live quote stream); `mm gate` (change-impact) runs at low priority. **Held:** the collector (its own project `<stack>-feed`: `scripts/mm.ps1 deploy collector <sha>` is its only change path and is refused here with **no override**; nothing else ever touches it, T-2123), heavy jobs and rebuilds in the jobs container, the full suite / nightly, the compaction, any WSL shutdown, `mm rest`. |
| 15:45 - 08:15 next morning | **Release allowed** (user 8 Oct 2026: no night or early-morning restriction or warning). |
| Weekends, exchange holidays | Open. |

- The window and the holiday calendar are configured once: `deploy/ops.conf` (`FREEZE_START`, `FREEZE_END`) and `core/config/market_calendar.json` (the Docker runner reads the calendar through `deploy/docker/MarketHoursHold.ps1`).
- In session a deploy is the same command as any other (section 5a): the change-impact gate first, one deploy at a
  time (the deploy lock), the post-deploy check and the automatic rollback of the services it restarted, the deploy-log
  row. An ideas restart pauses the Desk and alerts for about a minute; say so before deploying it in session.
- Agents commit verified work by explicit file paths in their own worktree; the lead merges it into `develop` and
  deploys to the live machine through `mm deploy` only (any time; in session the rule above). What each push runs: section 5b (test tiers).
- Release PRs use `develop` as the head and `main` as the base. Merge with a merge commit, then fast-forward `develop`
  to `main`.
- **When to release** (owner, 8 and 22 Oct 2026): after every major feature and whenever `develop` is 10 commits ahead of
  `main`, any time (evenings and nights included; in session only what the change reaches restarts); verified fixes ship
  the same day. Releases are not held for a fixed weekday.
- Sequence: the one release gate (change-impact, `scripts/mm.ps1 gate`) -> `scripts/mm.ps1 deploy <sha>` (post-deploy
  check, automatic rollback) -> live check
  in Chrome (`mm-live-check`) -> tag `known-good-<date>` only after the next session passes the morning go/no-go and
  ends without incident. The dev stack (`scripts/mm.ps1 dev up`) and a replay soak are for changes to trading logic.
- No release on the evening before a session the user cannot attend for acceptance.

## 4. Morning go / no-go (08:15 - 09:00, the user, one screen)

T-1204 (22 Oct 2026): the WSL launcher (**Morning Check**, `marketmind go-no-go`) is retired. The check itself,
`scripts/go_no_go.py`, is the only morning go/no-go; T-1211 ported it to Docker and it runs by itself Mon-Fri 08:30 IST
(`deploy/docker/Install-MorningCheck.ps1`; holidays skip). It reads Docker and the services through 127.0.0.1:4000
only, fails closed, prints GO or NO-GO with reasons and changes nothing: every tier-1 container running and healthy;
every service runs one commit (a commit other than origin/main is a warning); services healthy **and ready**; Kite
session connected; contract facts fresh; today's F&O ban list loaded; last night's batch chain succeeded; disk
space; clock sane; Orchestrator in live mode (not test/replay); this machine is the live
machine. The on-demand AI service never blocks.
**Any red: run the session on the deployed release; do not hot-fix.** The result is logged
(`local-data/docker/orchestrator-state/morning-check/go-no-go-*.md` and `go-no-go-latest.json`; Ideas pre-market
checklist shows the verdict).

## 5. Rollback first

Roll back first, diagnose after. Any breach of L1/L3 in session, a failed morning item caused by the release, or the
user saying "it is worse" -> `scripts/mm.ps1 deploy <last good sha>` (`local-data/deploy-smoke/last-good.txt`), or `scripts/mm.ps1 rollback`; in
session either restarts only the services whose code differs (market-data only with the owner's reason). A failed post-deploy check already rolls back by itself. No forward-fix during market hours.

## 5a. Lanes: release gate, develop gate, nightly full suite (T-3802, 17 Nov 2026: the hotfix lane is retired, every deploy carries the change-impact gate; T-2123, owner 28-29 Oct 2026: "only mandatory tests ... gates and release under minutes; industry standard")

| Lane | Command | Runs | When |
|---|---|---|---|
| Release gate | `scripts/mm.ps1 gate [sha]` (`scripts/run-gate.sh --impact` -> `scripts/impact-gate.sh`) | the change-impact gate (section 5b): guards, syntax, the tests the change reaches since what runs live; measured 26 s (web-only), 65 s (a decisions module), 40 s (a config file) on utkarsh-1 | any time (in the change freeze at low priority, few processes); before every deploy |
| Develop gate | pre-push hook (`scripts/dev-gate.sh`) | the architecture lane + syntax of the changed files (`DEV_GATE_TESTS=1`: the change-impact gate) | any push to `develop` |
| Nightly full suite | `scripts/mm.ps1 nightly` (started by the night rest, `deploy/docker/rest_cycle.py`) | every suite (`scripts/release-gate.sh`, Playwright included) on develop; a **report, never a release blocker**: each failed suite becomes or updates one `[nightly] <suite> failed` ticket (`scripts/nightly_report.py`) | off-market only |

A deploy inside the session hold (T-3802, `scripts/hotfix_plan.py session`, tests `tests/ops/test_t3802_session_deploy.py`,
`deploy/docker/tests/Test-SessionDeploy.ps1`):
1. carries the change-impact gate of its commit like every deploy (the gate decides which tests the change needs: every
   changed file reached by a test, the always-run safety lists; what the retired hotfix lane checked by its own rules);
2. restarts only the app services the change reaches, each against the commit it runs (the import graph: every Python
   image holds all of core/, so the image inputs alone would restart market-data for any core change); a named service
   the change does not reach keeps running;
3. never restarts market-data without the owner's written reason (`-OwnerReason`); its part waits until after the
   session; never the collector (its change waits for `mm deploy collector` after the session end);
4. jobs restarts like the other services: its session recorder re-reads the ideas inbox from its log after a restart, so
   nothing is lost (the lag of the gap's events reads late); a running batch job runs again at its next slot;
5. a backtest fingerprint change is allowed (the deploy queues the rebuild for the after-close chain; the Ideas cards
   label the previous build's figures as such until then);
6. prints one line with what restarts and what keeps running, takes the one deploy lock, runs the post-deploy check of
   the restarted services and rolls them back by itself when it fails.

## 5b. Test tiers (owner 24 Oct 2026: "avoid heavy gates while developing ... time is of essence")

Dated note (owner, 11 Nov 2026: Playwright tests slow development, "switch them off for 3 weeks"): through 2 Dec 2026
every Playwright run below is paused by one switch, `deploy/ops.conf` `PLAYWRIGHT_OFF_UNTIL`; the tiers come back
unchanged on 3 Dec with no code change (details: `docs/COMMANDS.md`).

| Tier | What runs | Never |
|---|---|---|
| While developing | only the targeted tests of the changed area: the test files you touched or that reach the change (one pytest file, one Vitest file), commands in `docs/COMMANDS.md` | the full suite, `precheck.sh all`, a whole client e2e run |
| Before an agent hands back | `scripts\mm.ps1 guards <worktree>`: the guard manifest `tests/guards.txt` (T-1704, every repo-wide check) on the committed branch; the hand-back carries `GUARDS PASSED <sha>` | handing back without it |
| Push to `develop` | `scripts/dev-gate.sh` (pre-push hook; T-2312: none when a release gate log passed for the pushed commit's tree, `scripts/tree-gate-passed.sh`): the always-run architecture lane = the guard manifest through `scripts/guards.sh` (T-1704: the architecture guards, the settings-registry tests, T-400, T-1530 and every repo-walking test; 60 s budget, enforced; ~20 s measured) + syntax checks only of the changed files by default (`DEV_GATE_TESTS=1`: the change-impact gate) | weakening or skipping the architecture lane; treating it as the release gate |
| Release (before every deploy) | the change-impact gate (T-2123, `scripts/mm.ps1 gate`; `scripts/impact-gate.sh`, selection in `scripts/hotfix_plan.py impact`) on a git archive of the exact commit, against what runs live (`last-good.txt`): (1) the guard manifest (T-2312: the first job of the queue, beside the tests; a failure fails the gate; a tree whose guards passed is not checked twice); (2) syntax of every changed file; (3) the Python tests that reach a changed file through the import graph or name it, the vitest files a web change reaches, Ideas node tests, the PowerShell stubbed tests; (4) always `tests/impact-always.txt`: **safety** (no order path, the read-only Kite allow-list, no secret in a reply, a file or git), plus **integrity** when a store schema changes and **collector continuity** when capture code changes; (5) T-2307: on a change to what the browser draws (core/web except Vitest files, core/config/ui) the Playwright browser set (`BROWSER_SET` of `core/web/playwright.config.ts`: only specs that need a real browser, one reason each) on a next build of its own copy. A changed file no test reaches runs its whole area suite (more tests, never fewer). Ends `RELEASE GATE PASSED for <sha8> (change-impact ...; not run: ...)`, the evidence `mm deploy` reads. T-1709: wall-clock tests carry `pytest.mark.timing` and run one per process after the parallel phase | Playwright beyond the browser set, or a browser test after a deploy (the deploy builds every image before it replaces anything); a text or number check in Playwright (it belongs in Vitest); weakening the guards or the always-run lists |
| Nightly (off-market) | the full suite (`scripts/mm.ps1 nightly`: `scripts/release-gate.sh` with every pytest suite, vitest, the production build, the client e2e on mocks with a fixed clock, node tests, tests/ops, the Windows deploy-script tests, the Docker context check; T-1708 PASS stamps apply) as a report; failures become tickets | blocking a release on it; running it in the change freeze |

No test skips (owner, 8 Nov 2026, T-3267; guard `tests/ops/architecture/test_t3267_no_skipped_tests.py`): no skip,
skipif, importorskip, xfail, `.skip` / `.todo` / `.fixme` or xit anywhere. A test that needs an environment runs on the
runner that has it (WSL pytest for core, ai and tests/ops; the Windows script lane `scripts/win-script-tests.sh` for
PowerShell; Vitest; Playwright), unconditionally; a parametrized case that does not apply is not generated; a test no
runner can run is deleted with the code it covered.

Writing tests (owner, 16 Nov 2026: "we keep writing test cases for old and new ... cleanup is required now"):
1. **One behaviour, one test, named by the behaviour** (`core/broker/tests/test_retired_reads_and_tables.py`),
   never by the ticket. The ticket goes in the docstring or a comment.
2. **Behaviour changed: change its existing test.** Find it first (`rg` the function, route or words), update or
   replace its assertions in place; never add a `test_t<new>_...` beside the old one. A deleted feature deletes its
   tests; a "stays gone" check only for a safety path or a store migration, and then in that behaviour's one file.
3. **Fixed clock always.** Pin `ideas.clock.now` / `MM_NOW` under `MM_TEST_CLOCK=1` in pytest, `vi.setSystemTime` or a
   fixed `now` prop in Vitest; no `datetime.now()`, `date.today()`, `time.time()` or `Date.now()` decides a result.
4. **No test of literals.** Do not re-assert a config value, a copy string the next ticket changes, a CSS size or a
   file's text; test what the code does with the value. Layout values live in one config (`core/config/ui`).
5. **Where each check lives:** pytest for service logic, routes, stores and the safety / integrity / collector guards;
   Vitest for components and view models on mocked data (words, order, states, clicks); the HTTP post-deploy check for
   "the live container answers"; Playwright only for what needs a real browser (real routing and hydration, scroll,
   focus and keys, touch and pointer, canvas gestures, layout shift and overflow measured on rendered boxes), one
   reason each in `BROWSER_SET`. A text or number check never goes in Playwright; a page-wide sweep beats one spec per card.

No gate takes screenshots or has visual baselines (the owner checks the UI live in Chrome with the `mm-live-check`
skill), and none builds the Docker images (the deploy builds them; the full suite checks every Dockerfile COPY source
against the deploy context). After a deploy the post-deploy check (T-2123, `scripts/post_deploy_check.py`) needs every
covered container healthy and its key reads (`services.json` `health_reads`) answering over HTTP, in seconds; a
failure rolls back by itself; the Playwright smoke (`mm smoke`) is on demand only. The full suite sizes itself to free memory (`deploy/ops.conf` GATE_*: at most 10 slots,
750 MB a slot after a 2 GB reserve, no new job below 1 GB free, a systemd memory scope of 5/6 GB where the cgroup allows
it); it drops the WSL page cache when it ends. `mm deploy` refuses a SHA without its PASSED gate log (T-1488).

## 6. Incident (the only freeze exception)

A required service down and not self-healed in 5 minutes, wrong or stale data shown as live, or a safety rule at risk.
The **user declares it**; the first action is rollback or stop; the fix is built after 15:45 and released in the
normal window. Self-healing (watchdog restart on failed readiness with back-off, then hand-over to a human) is not an
incident by itself; ai is advisory and never makes the platform "degraded"; the signal collector is a capture service (its own project, `mm deploy collector` off-market only) and a capture problem is an alert.

## 7. WIP limits

IN PROGRESS: 2 tickets total. AWAITING USER: 5; when that queue is full, building stops and agents prepare
acceptance scripts. One epic at a time per release theme (R1 -> R2 -> R3); nothing from a later release starts while
an exit criterion of the current one is red. Findings go to Intake as one line (evidence path, severity S1-S4,
proposed role), are triaged twice a week by the PMO, and become a ticket only through section 1.

## 8. Roles (RACI summary)

R = does the work, A = accountable and decides, C = consulted before, I = informed after.

| Activity | User | PMO | Architect | Tester | Dev | Reviewer |
|---|---|---|---|---|---|---|
| Requirement intake (R-id, reason) | **A** | R | C | I | I | I |
| Go / no-go to start work | C (signs the list) | **A/R** | C | C | I | I |
| Design decision | I (C if user-visible) | C | **A/R** | C | C | I |
| Build | I | I | C | I | **A/R** | I |
| Code review | I | I | C | I | C | **A/R** |
| Test, soak | I | C | C | **A/R** | C | I |
| Evening release go / no-go | **A** | R (prepares, recommends) | C (veto on design risk) | C (veto on S1/S2) | I | I |
| Morning go / no-go | **A/R** | I | I | I | I | I |
| Config, risk rule or threshold change | **A - only the user** | C | C | C | R (after approval) | C |
| Mode or switch change (gate enforce, forwarding) | **A/R - only the user** | C | C | C | I | I |
| Incident | **A** (declares, chooses rollback) | R (log, follow-up) | R (diagnosis) | C | R (rollback) | C |
| User acceptance | **A/R** | R (script) | I | C | I | I |

Precedence when roles disagree: safety list > user decision > PMO go/no-go (scope, timing) > Architect (design) >
everyone else. **The PMO go-ahead is mandatory before any build starts and before any release.** The Lead Architect's
decision is final among agents on design (not on scope, timing, trading rules or safety items). Every agent role is
the same model family: the only independent gates are the automated release gate and the user's acceptance.

## 9. What AI agents may never decide or do (any role, any urgency)

1. Place, modify or cancel an order, or add code that can.
2. Change a trading rule or threshold (`risk.yaml`, `ideas.yaml`, `strategies.yaml`, `costs.yaml`, `validation.yaml`,
   `selection.yaml`, lapse/expiry rules, stop/target/trail formulas, notification budgets). They propose with evidence
   (T-187); the user approves; the old version stays for rollback.
3. Switch a mode: risk or backtest gate `shadow` <-> `enforce`.
4. Use or reuse holdout sessions, or quote an accuracy/rupee figure the scoreboard did not produce.
5. Log in to Kite, read, move or print credentials or tokens; commit account figures or raw broker bodies.
6. Deploy, restart or change config on the live machine inside the freeze; declare an incident; skip the release gate
   (`--no-verify`); mark the user's acceptance on his behalf.
7. Delete or prune evidence, logs, archives or recorded sessions; shorten a retention period.
8. Call a paid or remote AI provider without the user's opt-in for that machine; let AI output approve, rank for
   approval or auto-promote a trade or a model.
9. Start work without PMO go and an R-id; change a design the architect decided; edit the Insight original.
10. Resolve a data inconsistency by tuning a rule, or mark a finding fixed without its evidence path.

## Verification of market rules and trading logic (user decision 6 Oct 2026, D-004)
The user decides WHAT is built and what it can do. He does not decide what the market rules or the correct trading logic are.
Every market rule, exchange constant and trading-logic assumption (lot sizes, expiry rules, session timings, charges, margin and product rules,
indicator definitions, option mechanics, OI interpretation) must be verified from reliable primary sources (NSE, SEBI, exchange and broker
documentation, original literature), recorded with the source URL and the date checked, and re-verified when it can change. A user statement
about the market is never evidence. Unverified rules are shown as UNVERIFIED and never silently relied on. The citations
live with the values: `core/config/settings_registry.yaml` and `strategies.yaml` (guard `tests/ops/architecture`); the
6 Oct rules matrix is history (`543472879:docs/audit/2026-10/RULES-VERIFICATION.md`, section 10).

## Design review (T-390)
- The current UI design is one document, `docs/designs/T-2507-one-job-per-page.md`; a design change edits it (or the
  ticket), never a new design file. The owner approves a design before it is built; the look is checked live in Chrome
  (skill `mm-live-check`). `docs/designs/ux-register.json` (the old design register) stays only because the deploy's
  build context requires it (`deploy/docker/Run-Docker.ps1`).

## 10. Documentation homes (owner, 31 Oct 2026, T-2529: "md files should be limited but must contain information about the project")
- Markdown lives only in the homes: `README.md`, `CLAUDE.md`, `AGENTS.md`, `core/` and `ai/` `AGENTS.md` / `CLAUDE.md`,
  and in `docs/`: `ARCHITECTURE.md` (with `architecture/routes-and-environments.md` and the owner's target
  `architecture/target-2026-10/`), `COMMANDS.md`, `OPERATIONS.md`, `DECISIONS.md`, `PROCESS.md`, `CURRENT_STATE.md`,
  `CODEX_PROMPT.md`, `MIGRATION_CHECKLIST.md`, `AI_MIGRATION_PLAN.md`, the current design, the generated `BOARD.md` and
  `BATCHES_AND_CALENDAR.md`, plus the few files a program reads (the board archive, the paper-replay
  pre-registration, the AI doctor guide, the skills). `tests/ops/test_t2529_md_homes.py` fails on any other `.md` file
  and on a relative link between md files that does not resolve.
- New facts go into the home they belong to, in short plain sentences: decisions with reasons into DECISIONS, run steps
  into OPERATIONS, commands into COMMANDS, the system's shape and contracts into ARCHITECTURE, session notes and open
  items into CURRENT_STATE. Reviews, studies and reports are not committed as md: their result goes into a home or the
  ticket, and report tools write to `local-data/reports/`.
- **History.** The 415 docs retired on 31 Oct 2026 (reviews, audits, research, old designs, handovers, release notes,
  runbooks, evidence notes) stay in git. A `docs/...md` path cited in code, config or a home that no longer exists
  names one of them: read it with `git show 543472879:<path>` (or `git log --all -- <path>`). Code and config keep those
  citations unchanged on purpose: rewriting a file in the backtest fingerprint (`core/backtest/core/gate_store.py`)
  would make the backtest stale.

## 11. Your first changes: where things live (from the KT tour, T-2303)
Run the one-file test templates of `docs/COMMANDS.md`, `mm guards <worktree>` before handing back and `mm gate <sha>`
before a deploy.
- **A Ideas wording:** the server decides it (`core/ideas/ideas/desk_action.py`); the web only draws it
  (`core/web/lib/desk-logic/desk-rows.js`, `core/web/components/desk/deskCards.jsx`). Plain words, no codes on screen,
  never a buy word on a WATCH row.
- **A chart toggle:** `core/web/components/chart/toolbar-model.js` and `catalogue.js`; toggles are viewer choices
  (`core/web/lib/ui-core/viewer-prefs.js`) and never reach a service. A web-only change restarts only web, any time.
- **A settings value:** the file under `core/config/` (or `deploy/ops.conf`) and its row in
  `core/config/settings_registry.yaml` (its `default` equals the committed value; VALIDATED needs a primary-source
  citation). Regenerate the client fixture when the web reads that file. `ideas.yaml`, `strategies.yaml`, `costs.yaml`,
  `validation.yaml`, `risk.yaml` `backtest_gate` and `backtest.yaml` are in the backtest fingerprint (the backtest is
  stale until the rebuild); in session a config change restarts the services whose code names the file (market-data only with the owner's reason).
- **A test:** next to the code (`core/<service>/tests/test_t<ticket>_<what>.py`, `core/web/tests/t<ticket>-<what>.test.js`,
  Ideas node tests in `core/tests/`); it fails on the old behaviour, uses mocked data and a fixed clock, never checks
  layout values or pixels, and is marked `timing` when it asserts on elapsed time.
- **A backtest report:** copy `core/backtest/core/regime_report.py` (read-only on the gate cache); run it in the jobs
  container off-market; a report changes no verdict.
- **Debugging:** the browser and Windows Python scripts can be stepped in VS Code; a Python service of the local copy
  after `mm dev up -Debug` (VS Code > Run and Debug > "Attach to ideas (local copy ...)", also broker, trades,
  market-data; never production); step a pytest through VS Code's Remote - WSL.
