# MarketMind process rules (T-255, R-078)

Current owner mandate: keep only `main` and `develop` as shared branches. Codex and
Claude use one local working tree on `develop`, commit verified work there, and
prepare one PR from `develop` to `main`. The owner merges; MarketMind Update
fetches and deploys `origin/main`. See `docs/COLLABORATION.md` for the complete
branch flow. Do not create per-agent, ticket, release, backup, or testing branches.
The isolated-worktree coordinator is historical. Product safety and validation
remain required.

Binding for the user and every agent. Source: `docs/reviews/2026-10/07-product-pmo.md` sections 3.3 and 4 and the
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

1. Tests added; the release gate (`scripts/release-gate.sh`, includes the browser smoke) is green on the exact commit.
2. Reviewed by an agent that did not write the change, in a fresh context, with the checklist in `SKILL.md`. The
   reviewer writes what it ran, not only "APPROVED".
3. Soak: one full replayed session with zero unhandled exceptions and the expected counts.
4. Deployed to the live machine in the release window (section 3); the post-deploy smoke (`scripts/mm.ps1 smoke`) passes.
5. **User acceptance on the live machine.** Until then the status is AWAITING USER, not DONE.

## 3. Change freeze and release window

**GPU and local AI during the freeze (AI resource panels, 8 Oct):** no manual `ollama run`, `ollama pull` or model
benchmarks, and no GPU-heavy apps (games, video editors, browser hardware acceleration experiments) between 08:15 and
15:45; keep at least 1 GiB of VRAM free so the warmed model stays fully on the GPU (the morning check warns when it does not).

| Window (IST) on an NSE trading day | Rule |
|---|---|
| 08:15 - 15:45 | **Frozen.** No deploy, restart, repair or config change. `scripts/mm.ps1 gate` and `deploy` **refuse** (hotfix lane: `scripts/mm.ps1 hotfix`). |
| 15:45 - 08:15 next morning | **Release allowed** (user 8 Oct 2026: no night or early-morning restriction or warning; `OUTSIDE_FREEZE_WARN=false` in `deploy/ops.conf`). |
| Weekends, exchange holidays | Open. |

- The window and the holiday calendar are configured once: `deploy/ops.conf` (`FREEZE_START`, `FREEZE_END`,
  `EVE_WARN_START`) and `mia/config/market_calendar.json` (the Docker runner reads the calendar through `deploy/docker/MarketHoursHold.ps1`).
- **The only exception is a declared incident** (section 6): the hotfix lane, `scripts/mm.ps1 hotfix <service> <sha>`
  (changed-area checks, that one service only, smoke, automatic rollback; never the capture services).
- Codex and Claude commit verified work to the shared `develop` branch using explicit file paths; they never create temporary branches. They never deploy to the live machine outside the release window.
- A push to `develop` runs `scripts/dev-gate.sh` on the exact commit. The default mode performs syntax checks only;
  setting `DEV_GATE_TESTS=1` runs suites for changed areas. A push to `main` runs the full release gate. The develop
  gate is a fast development check and does not replace the main release gate.
- Release PRs use `develop` as the head and `main` as the base. Merge with a merge commit, then fast-forward `develop`
  to `main`. Delete a temporary remote branch only after its PR is merged and its commits are reachable from a kept branch.
- **One release per trading day at most.** While R1 is open: Tuesday and Thursday evenings.
- Sequence: release gate -> dev stack (`scripts/mm.ps1 dev up`) -> replay soak -> `scripts/mm.ps1 deploy <sha>` (post-deploy smoke) ->
  tag `known-good-<date>` only after the next session passes the morning go/no-go and ends without incident.
- No release on the evening before a session the user cannot attend for acceptance.

## 4. Morning go / no-go (08:15 - 09:00, the user, one screen)

T-1204 (22 Oct 2026): the WSL launcher (**Morning Check**, `marketmind go-no-go`) is retired. The check itself,
`scripts/go_no_go.py`, is kept as the only morning go/no-go, but it still probes the retired WSL loopback ports and has
no Docker launcher yet (follow-up ticket). It prints GO or NO-GO with reasons and changes nothing: deployed commit equals origin/main and every service runs it; services healthy **and ready**; Kite
session valid; contract facts fresh; today's F&O ban list loaded; last night's batch chain succeeded; yesterday's
session bundled; disk space (WSL and the Windows drive); clock sane; Orchestrator in live mode (not test/replay);
this machine is the live machine. AIAD and the local AI model are shown as warnings and never block.
**Any red: run the session on the deployed release; do not hot-fix.** The result is logged
(`/var/log/marketmind/verify/go-no-go-*.md`; a NO-GO also writes an incident).

## 5. Rollback first

Roll back first, diagnose after. Any breach of L1/L3 in session, a failed morning item caused by the release, or the
user saying "it is worse" -> `scripts/mm.ps1 deploy <last good sha>` (`local-data/deploy-smoke/last-good.txt`; after 15:45,
or the hotfix lane inside the freeze). A failed post-deploy smoke already rolls back by itself. No forward-fix during market hours.

## 5a. Hotfix lane during market hours — trial week 8-15 Oct 2026 (user decision 8 Oct)

For one week the freeze does not block a **fix** during market hours (the system is a local development install on
the owner's laptop). Feature work still releases after 15:45. A hotfix:
1. fixes a defect seen live (wrong data, a broken page, a failed service), nothing else;
2. passes the full release gate on the exact commit (`git push origin <sha>:refs/heads/develop ...`, never
   `--no-verify`);
3. deploys only that SHA after `git ls-remote` shows it on main:
   `scripts/mm.ps1 hotfix <service> <sha>` (the WSL `marketmind update --force-reason` is retired, T-1204);
4. is announced first: a deploy restarts the services for about a minute.
Claude watches the session (live, plus a 15-minute scheduled health check in market hours) and ships hotfixes this
way. Review the trial on 15 Oct: keep, change or end it.

## 6. Incident (the only freeze exception)

A required service down and not self-healed in 5 minutes, wrong or stale data shown as live, or a safety rule at risk.
The **user declares it**; the first action is rollback or stop; the fix is built after 15:45 and released in the
normal window. Self-healing (watchdog restart on failed readiness with back-off, then hand-over to a human) is not an
incident by itself; AIAD and the optional signal collector are advisory and never make the platform "degraded".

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
| Mode or switch change (SHADOW -> PAPER/ALERT, gate enforce, forwarding) | **A/R - only the user** | C | C | C | I | I |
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
3. Switch a mode: SHADOW -> PAPER/ALERT, risk or backtest gate `shadow` <-> `enforce`.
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
about the market is never evidence. Unverified rules are shown as UNVERIFIED and never silently relied on. The rules matrix lives in
docs/audit/2026-10/RULES-VERIFICATION.md.

## Design review (T-390)
- **Where:** every UI/UX design is approved on the web page **/ux-designs** (More menu, this PC only) before it is
  built (user, 7 Oct 2026). The first phase covers the main pages only.
- **Register:** `docs/designs/ux-register.json`, edited by the lead in git. One entry per design: id, page, title,
  ticket, canvas URL, spec path (`docs/designs/<ticket>-*.md`), version and `lead_status` DRAFT | IN_REVIEW |
  BUILDING | BUILT with `lead_status_at`. A changed design gets a new version and IN_REVIEW again.
- **Review log:** the user's APPROVE, REQUEST_CHANGES, REOPEN and COMMENT entries are appended on the PC to
  `mia/server/data/ux-reviews.jsonl` (override: `UX_REVIEWS_PATH`). It is runtime data, never committed, and moves with
  the Docker data folder (`local-data/`). Reviews use the authenticated private Tailscale app origin or localhost.
- **Status:** the page shows the later of the lead's status and the user's last decision. REOPEN is offered only for
  APPROVED or BUILT designs. Comments left on the canvas reach Claude only through the canvas's "Send to Claude".
- **The lead reads the log before building** and builds only a version the user APPROVED. Change requests and reopens
  are answered with a revised version (or a reply in the board ticket) before more building.
