# MarketMind — instructions for all coding agents

MarketMind is one repository with two top folders. **core** (`core/`, once MIA, Market Inteli Assist) handles market
data, ideas decisions and risk, trade tracking and the dashboards. **ai** (`ai/`, once AIAD) is the local AI backend.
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
  `docs/CODEX_PROMPT.md`.
- **The owner** decides WHAT is built, merges the develop -> main pull request and approves anything listed as an owner
  decision on the board.

## Where to work
- **This repository only** (owner, 4 Oct 2026). The originals are frozen: `D:\Projects\Market Inteli Assist`,
  `D:\Projects\AIAD`, and the GitHub repositories `Utkarshmishraa/MIA` and `Utkarshmishraa/AIAD`.
- **Branches:** only `main` and `develop` exist on GitHub. Each agent works in its own git worktree on a temporary local
  branch; the lead merges finished work into `develop` (skill `mm-merge-agents`) and deletes the worktree and branch.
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
- **AI.** AI never executes a trade or approves one through a gate. It may read a live position, predict, and suggest adding and how much (owner, 7 Nov 2026): every such read is labelled AI, shows its measured record and is scored; the decision stays with the owner. Local Qwen is first-class. Claude and Codex CLIs are allowed
  only on machines that opt in via `AIAD_ANALYSIS_PROVIDERS`; they receive evidence only, never credentials, and every
  answer is labelled with its provider. New AI features go to ai/, not core/ (`docs/AI_MIGRATION_PLAN.md`).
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
- **Session hold (owner, 17 Nov 2026).** A gated `scripts/mm.ps1 deploy <sha>` runs any time; inside 08:15–15:45 IST on
  trading days (one window: `deploy/ops.conf` FREEZE_START/END) it restarts only the app services the change reaches,
  market-data only with the owner's written reason (`-OwnerReason`), never the collector, and never a split of shared
  code across services without the owner's word. Held in that window: `deploy collector`, heavy jobs and rebuilds, the
  full suite and nightly, the compaction, any WSL shutdown, `mm rest`.
- **Data collection is never touched by a deploy (owner, 28-29 Oct 2026, T-2123).** The collector runs
  in its own compose project `<stack>-feed` with its own image; `scripts/mm.ps1 deploy collector <sha>` is the ONLY way
  to change it, refused 08:15–15:45 IST on trading days (shared.session) with no override. No app deploy, rollback,
  `--remove-orphans` or watchdog restart touches it; a capture problem is an alert, never an automatic restart. The
  night rest after the after-close chain stops everything (both projects, Ollama; never the PC) and the host watchdog
  starts it all again on a trading morning (MORNING_START) or after a PC restart; the owner's only step is the Kite
  login. The test clock MM_NOW counts only under tests (MM_TEST_CLOCK=1), never in a production change.
- **DONE needs live evidence.** A ticket moves to DONE only after a recorded live check on the live app (evidence in
  the board row or the day's check list). Code review or passing tests alone means IN REVIEW.

## Local read-only command allowlist (owner review draft)

For repository inspection, Codex may run read-only commands such as `git status`, `git diff`, `git log`, `rg`, and
`python scripts/tasks.py list|show`. Targeted test and guard commands may be run as documented in
`docs/COMMANDS.md`. Writes remain limited to the ticket's branch and named files; board changes go through
`python scripts/tasks.py` in `D:\MarketMind`. Never allow commands that read secrets, log in to Kite, call broker
mutation APIs, push or merge branches, deploy, or modify protected files. This text documents a proposed local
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
   Playwright specs of `core/web/playwright.config.ts` BROWSER_SET, T-2307; every Playwright run is off through 2 Dec 2026,
   owner 11 Nov, `deploy/ops.conf` PLAYWRIGHT_OFF_UNTIL: no agent runs it until then). The full suite runs nightly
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
