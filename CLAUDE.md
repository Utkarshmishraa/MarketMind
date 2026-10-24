# MarketMind — instructions for all coding agents

## Current collaboration mandate (owner, 10 Oct 2026)
For new coordinated work, read `AGENTS.md` and `docs/COLLABORATION.md` first.
Claude Code and Codex are equal developers in isolated native task worktrees.
The SQLite task store is authoritative; serialized integration produces one
consolidated draft release PR. The owner is the sole mandatory reviewer and
production authority. No third AI, direct main push, automatic merge/deploy or
repository permission change. This replaces conflicting historical shared-checkout,
lead-reviewer and automatic-promotion instructions below, preserving all product,
secret-handling, no-order and validation invariants.

MarketMind is two projects in one repository. **MIA** (Market Inteli Assist) handles market data, Orchestrator decisions and risk, trade tracking and the dashboards. **AIAD** is the local AI app. Both run inside WSL Ubuntu-22.04 under systemd on Windows machines.
MarketMind is decision support only: **the system never places, modifies or cancels a broker order.**

New session? Read in this order: this file → `docs/COMMANDS.md` (the one verified command list) → `docs/CURRENT_STATE.md` → `docs/AGENT_GUIDE.md` →
`docs/BOARD.md` (status block + your tickets). Deeper: `docs/PROJECT_CONTEXT.md`, `docs/ARCHITECTURE.md`,
`docs/DECISIONS.md`, `docs/OPERATIONS.md`, `docs/PROCESS.md`,
`docs/audit/2026-10/FINAL-VERDICT.md`. Moving to a new machine: `docs/MIGRATION_CHECKLIST.md`.

## Where to work
- **This repository only** (user, 4 Oct 2026). The originals are frozen: `D:\Projects\Market Inteli Assist`,
  `D:\Projects\AIAD`, and the GitHub repositories `Utkarshmishraa/MIA` and `Utkarshmishraa/AIAD`. Never edit,
  commit, push or tag there.
- **Active branch** (7 Oct 2026): `product-review-2026-10`.
  - Once the release gate passes, it is pushed to `develop` (integration) and `main` (tested release).
  - It is also pushed under its own name, because the live machine's checkout tracks that branch.
- **Agents:** no worktrees and no branch switching unless the user asks. Parallel agents share the checkout with
  disjoint files and never `git stash`, `checkout` or `reset` another agent's work. Only the lead commits.
  **User, 9 Oct 2026: Claude and Codex both have authority** to commit and push their own tickets to `develop` and to
  release to `main` through a develop -> main pull request the owner merges (full gate), then deploy with
  `scripts/mm.ps1 deploy <sha>` outside the 08:15-15:45 freeze (hotfix lane inside it: `scripts/mm.ps1 hotfix`). Never `--no-verify`. Claude reviews Codex's work when back (15 Oct).
- **Lanes (user, 9 Oct 2026):** Codex owns all Next.js UI (`mia/web`) and the AIAD web app plus their UI tests
  (Claude review before release). Claude owns the services, security, data correctness, the release
  gate and deploys, and desk v2 (:8001) until its rebuild and desk login are done.
- **One board:** the task database is the single source of truth (owner, 17 Oct); `docs/board.json` is its committed
  copy and `docs/BOARD.md` is generated from it, never edited by hand. Owners Claude, Codex and the user.
  - Change a ticket only with `python scripts/tasks.py add|update ...` (it writes the database and regenerates the
    board) and commit docs/board.json + docs/BOARD.md with the change.
  - Codex runs on its smallest model, so give it small tickets: named files, acceptance and a test command.

## Non-negotiable rules (details and reasons: `docs/DECISIONS.md`)
- **No order execution.** `place_order`, `modify_order` and `cancel_order` are never called. Kite MCP is limited
  to a read-only allowlist.
- **No credential exposure.** Secrets live only on the machine, in the server's Kite env file
  (`SERVER_KITE_ENV_FILE`: `/opt/mia/server/data/.env.local` in the server container, on the host
  `local-data/docker/server-state/.env.local`). Never read, print, log or commit them.
- **Safe defaults stay on.** Orchestrator approval comes first, trading mode is
  SHADOW, and the signal engine is observe-only.
- **Honest data.** Demo, replay and simulated data are always labelled.
- **AI.** AI never approves, sizes or executes trades.
  - Local Qwen is first-class.
  - Claude and Codex CLIs are allowed only on machines that opt in via `AIAD_ANALYSIS_PROVIDERS`. They receive
    evidence only and never credentials, and every answer is labelled with its provider.
  - New AI features go to AIAD, not MIA (`docs/AI_MIGRATION_PLAN.md`).
- **Market rules from primary sources.** Market rules and trading logic are verified from primary sources (NSE,
  SEBI, exchange or broker docs) with URL and date, never from the user's statements (D-004). The user decides
  WHAT is built; the lead decides technical correctness.
- **One owner, enforced (owner, 22 Oct 2026).** Ownership is `docs/architecture/owners.yaml`: one owner per domain,
  and `docs/ARCHITECTURE.md` section 2 is generated from it. A VALIDATED market rule or trading value needs a
  primary-source citation (URL, title, retrieved date) in the settings registry or `strategies.yaml`, otherwise it is
  UNVALIDATED / UNCALIBRATED. The guards in `tests/ops/architecture` (run on every develop push) must never be weakened
  to pass: move the code to its owner, or add a reasoned, ticketed exception for the owner to review.
- **Shared plumbing.** Logging goes only through `market_observability`. SQLite connections go only through
  `connect_db()` or `Repository.connect()` (WAL + busy_timeout).
- **Gates.** Alert-quality gates fail CLOSED. Personal limits are advisory, never gates (D-006).
- **No Kite on the dev machine.** The RTX 2060 dev machine never logs in to Kite. Kite allows one session per
  API key, so a login there would log the live machine out.
- **Change freeze.** No changes 08:15–15:45 IST on trading days; releases are allowed any other time, night included (user, 8 Oct)
  (`docs/PROCESS.md`).
- **DONE needs live evidence.** Owner, 18 Oct 2026: "I am not going through the board, u r pm so close them when u r
  satisfied with the result." Claude (lead/PM) moves a ticket to DONE only after a recorded live check on the live
  machine (evidence line in the day's check list or the board row); Codex's own work still needs Claude's check. Code
  review or passing tests alone means IN REVIEW (R-086, revised).

## Workflow
**Ticket first (user, 9 Oct 2026, mandatory):** no agent works directly on a chat request. Every development request
or command first becomes a ticket in `docs/BOARD.md` (what, files, acceptance, test command, owner), is reviewed by a
specialist agent, and is then worked from the board by priority. The ticket row is updated at every step (IN PROGRESS
when started, IN REVIEW with the commit SHA when built). Anything noticed along the way becomes a new ticket, not
extra code: stay on the board, no unrequested development.
**UI testing and root-cause closure (user, 9 Oct 2026, mandatory for Claude and Codex):** every UI change ships with a
Playwright end-to-end test on mocked data with a fixed clock (pattern: `mia/web/tests/e2e/t552-*.spec.ts`;
desk: `tests/e2e/*-ui.cjs`) that fails on the old behaviour and asserts behaviour (data, states, nothing clipped), never
pixels; how the page looks is a live check in Chrome via the `mm-live-check` skill (owner 24 Oct 2026: no screenshot
baselines or screenshot capture in any test).
A defect closes only with its root cause written in the board row and a regression test that the release gate runs; no
sleeps, silent catches or weakened assertions as fixes. Test tiers (owner 24 Oct 2026, `docs/PROCESS.md` 5b): while
developing run only the targeted tests of the changed area; a push to `develop` runs the dev gate; ONE full gate per
release (`scripts/precheck.sh <area>` is that gate's area subset, for a release candidate, not for every push).
(1) Verification means real browser interaction (clicks, keys, live or mocked data, the user's screen sizes), never a
code read alone. (2) A defect that comes back is tagged RECURRING on the board and gets a separate investigation of shared
state, component architecture, data flow and deploy history before any fix; no second local patch. (3) Every UI ticket
has two acceptance checks: FUNCTIONAL (works, correct data) and UX (a trader finds the signal fast and can tell fresh
from stale); both must pass. Mission detail:
`docs/missions/2026-10-ui-quality-mission.md`.
1. Read the board and `git status`, then claim the ticket in `docs/BOARD.md`.
2. Change code with tests that fail on the old behaviour, and run the affected suites. Commands are in `docs/COMMANDS.md` (the only command list; edit it when a command changes).
3. Clean up before you report done (owner, 18 Oct 2026): delete scratch files, remove your worktree and merged branches,
   delete tests and code your change made dead; `bash scripts/cleanup-check.sh` must pass (precheck runs it).
   Commit by explicit path. A push to `develop` runs `scripts/dev-gate.sh`: by default it runs syntax checks only;
   `DEV_GATE_TESTS=1` opts into the changed-area suites. A push to `main` runs the full release gate. Pushing to
   `develop` never substitutes for that release gate. `git push origin product-review-2026-10:develop` used to run it
   (`.githooks/pre-push` → `scripts/release-gate.sh`); never use `--no-verify`. Once per clone, run
   `git config core.hooksPath .githooks`.
4. To release, raise a develop -> main pull request (the owner merges; full gate), then deploy the gated SHA with
   `scripts/mm.ps1 deploy <sha>` (Docker; `docs/COMMANDS.md`). Promote after every major feature and whenever develop
   is 10 commits ahead of main (user, 8 Oct). The WSL `marketmind update` deploy and `scripts/promote-main.sh` are retired (T-1204).

Folder rules still apply inside `mia/` (`mia/AGENTS.md`, `mia/SKILL.md`, `mia/CLAUDE.md`) and `aiad/`
(`aiad/AGENTS.md`). Where they name old folders, the `enable-notification` branch or `docs/PROJECT_TRACKER.md`,
this file and `docs/BOARD.md` supersede them. The discrepancy list is in `docs/CURRENT_STATE.md`.
