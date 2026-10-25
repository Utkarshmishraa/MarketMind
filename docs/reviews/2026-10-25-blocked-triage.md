# Blocked and owner-decision tickets: triage, 25 Oct 2026

Read-only review by the lead (Claude). Scope: every BLOCKED ticket plus every open ticket marked OWNER DECISION,
"[owner OK needed]" or "implementation requires owner approval" (51 tickets). Sources: the task database, git
history, the code, and `evidence/nse-raw/` (folders exist; all five are still empty on 25 Oct, so the NSE file
downloads have not landed yet). Nothing here changes a ticket; the board rows are updated only after the owner answers.

Recommendation key: **Build now** (no real blocker left) / **Build after X** / **Close** (obsolete or superseded, with
evidence) / **Owner** (waits for one yes/no below) / **Owner action** (a step only the owner can do on the PC) /
**Wait for data** (sessions must accrue; nothing to decide).

## Table

| Ticket | What it really needs now | Recommendation | Effort | Risk | Priority |
|---|---|---|---|---|---|
| T-903 Next.js 14 -> 15.5 | Owner said 25 Oct: hold. No upgrade started. | Owner (on hold by owner; revisit after the UI batches; no question now) | L | High (framework major) | P3 |
| T-1082 AI help on/off switch | Codex handed back: needs the AIAD Python route `/api/aiad/assist`; old commit 83c5cca4 only on a Codex branch. Not an owner block. | Build now (Claude: AIAD route, then the web switch) | M | Low | P2 |
| T-1281 Desk Review menu | Two Codex slices done but unmerged (`codex/t1281-chart-watch-s1`, `codex/t1281-chart-alerts-s2`). Rest needs a read-only Python API for NIFTY replay / decision-audit, and the owner's OK before any Desk view is removed. | Build now (merge the two slices + build the read API); Owner for the view removal | M | Medium (removes views) | P2 |
| T-1399 Shell header + right rail | Shell already in develop (2c178c16, e0bc45db). One real bug: alert box "Seen" does not persist (t1394-shell line 211). Crosses the safety-alert path, so lead owns it. | Build now (Claude fixes the acknowledgement) | S-M | Medium (safety alerts) | P2 |
| T-1403 UI pages P5-P8 | Codex finished and tested (58 Playwright, 16 Vitest). "One-chart composition" is already decided in the approved inventory (CHART-14: one chart + tabs). The "visual baselines to review" are against the 24 Oct no-screenshot rule. | Build now (lead applies CHART-14, deletes the baselines, deploys, live check) | S | Low | P2 |
| T-987 Dev page timeline | Needs task-linked activity + commit/merge/review events in GET /development/board. The Dev board was rebuilt in T-1403; dev tooling ends after the last batch (T-1662). | Build after T-1403 is live (backend events first); low value | M | Low | P3 |
| T-1044 Retire Tracker equity engine | Needs AT-3 (T-1037) live for a week. T-1037 is still IN REVIEW, no live check yet. | Build after T-1037 is DONE + 7 sessions | M | Medium (deletes an engine) | P3 |
| T-1184 Desk = system alerts, approval = Monitoring | Owner approved 24 Oct; part 1 shipped (a005f938). Part 2 waits for Personal Trades features (ticketed). Not an owner decision any more. | Build after the Personal Trades tickets; drop the "[owner decision]" tag | M | Medium | P3 |
| T-1176 One candle owner | Built (64c105fa), live check Mon 26 Oct (Kite calls <= 16/h, same bars). Title still says owner OK needed. | Owner (one yes), then close on the Mon live check | S | Medium | P3 |
| T-1191 Single Kite writer lease (cloud) | Cloud move paused to 15 Nov (owner 17 Oct). | Wait: mark DEFERRED to 15 Nov | M | High (Kite session) | P3 |
| T-1137 Two stacks on one PC | Dev web still joins the whole prod backend network (compose.dev-mirror.yaml). Fix is ready to design: market-data-only read access. | Owner (approve the isolation change), then build | M | Medium (network) | P3 |
| T-1083 Docker kept lean | Footprint record live. Only owner step left is disk compaction, same as T-1718. Duplicate owner step. | Close as superseded by T-1718 (compaction) once the morning clean-start part is confirmed done | S | Low | P3 |
| T-1718 Compact docker_data.vhdx | 66.5 GB file holding 22.7 GB. Off-market, Docker stopped, admin diskpart. | Owner action (this weekend is ideal) | S | Low | P2 |
| T-113 Rotate Kite API secret | Was waiting for T-083 (no longer on the board); only the owner's rotation is left. | Owner action (after T-1718, off-market) | S | Medium (Kite login) | P3 |
| T-1449 Encrypted backups | Code live; owner must create the backup key and keep a copy off the PC. Owner deferred 24 Oct. | Owner action (deferred by owner) | S | Low | P3 |
| T-1628 Tests that run git | Guard live. The test files it names were deleted with the coordinator (fcd976a9). Only the stray 1-byte `/.git` in the WSL root is left. | Owner (may the lead remove it with `wsl -u root`?), then close | S | Low | P3 |
| T-1500 AI container internet | Measured: internal network breaks local models; owner chose full internet in T-1258. | Owner (accept the lead recommendation), then close | S | Medium (egress) | P1 |
| T-298 Legal review | Owner arranges a professional review; personal use only until then. | Owner action | - | High (legal) | P3 |
| T-1257 Retire server news collector | Built (51770f1c); verify-only import on live Mon 26 Oct; then owner sign-off. | Build after Mon verify, then Owner | S | Medium (deletes news.db path) | P3 |
| T-1067 News as evidence, retention | Depends on T-1257 sign-off; owner approval restriction. | Owner (approve the 90-day / 7-day retention), build after T-1257 | M | Medium (data deletion) | P3 |
| T-1451 594 duplicate news.db on C: | Owner action listed separately (not in scope but same family). | Owner action | S | Low | P2 |
| T-1261 Alerts chip focuses the alerted card | Product logic, lead can decide: let action-tier alerts (new idea / activated) drive the chip and focus, not the sound. | Build now (lead decision; owner only told) | S | Low | P3 |
| T-1653 Duplicate terminal-event set | Main merge done (fa24c426/edda911d). Left: percentile basis per view and IST constant style. Engineering, not owner. | Build now (lead decides; one shared util) | S | Low | P3 |
| T-1662 End of dev performance capture | Owner approved 24 Oct: after the last batch. | Build after the last batch (lead sets the date; no question) | S | Low | P3 |
| T-1425 UI feature inventory, 110 missing items | Codex handed back for the owner. Lead can pre-sort the 110 into keep / merged / drop. | Build now (lead sorts); Owner only for the drop list | M | Medium (feature loss) | P3 |
| T-993 Keep the day's gains | Slice 1 merged (740a0e99). Owner priority is keep-profits; lead picks the order: checklist, then alert-vs-own scoreboard, then weekly review, then morning rules. | Build now (next card), no question | M | Low (advisory) | P2 |
| T-1456 Optimizer account value | Advisory only (D-006). Owner must review the account-value input. | Owner | S | Low | P3 |
| T-1458 Voice / NLP | Recommendation merged (3327c7c8): template text + Windows voice first, then local models in AIAD. | Owner (approve slice 1) | M | Low | P3 |
| T-1350 Cancel idea when premium closes below stop | Built, default off. Net +1,565 over 4 sessions but 4 cancelled ideas later hit T1. Too few sessions to switch on. | Wait for data (re-score on T-831 replay over 10+ sessions); keep off | S | Medium | P3 |
| T-1342 Staged breakdown wick | Every variant net negative on 22 Oct; A and D worth a paper test. | Owner (paper-only forward test of A and D) | S | Low (paper) | P3 |
| T-1839 Forward paper check T1 >= 1.0R / hold to 15:15 | Paper only, no live change. | Owner (run the paper check) | S | Low (paper) | P3 |
| T-857 Opening burst = one bet | Needs T-831 REPLAY runs; T-831 IN REVIEW, 23 Oct replay failed on the old image (fixed in image). | Build after T-831 is live | M | Low | P3 |
| T-294 Rule-change candidates | Needs 20 labelled sessions (T-211), then owner decisions D-18/D-19/D-22. | Wait for data | M | Medium | P3 |
| T-211 Validate strategy research | >= 20 labelled sessions; accrues nightly. | Wait for data | M | Low | P3 |
| T-496 Option liquidity calibration | Owner trial OI 500 -> 250 lots from 24 Oct; re-score after 5 near-month sessions from 28 Oct (~3 Nov); near-ban part needs the NSE files. | Wait for data, then build (re-score ~3 Nov) | M | Medium | P3 |
| T-1336 Hard-to-exit contracts study | PROVISIONAL THIN; needs more depth-tape sessions (T-1344 live Mon). | Wait for data | M | Low | P3 |
| T-824 Daily IV from F&O bhavcopy | Code merged; live check Mon 26 Oct; long history needs the owner's F&O bhavcopy files. | Build after files land (backfill), close on Mon check | S | Low | P3 |
| T-1226 Active OI strikes (research) | Owner OK for public NSE download is given by the owner's action; `evidence/nse-raw/fo-bhavcopy` is still empty. | Build after the F&O bhavcopy files land | M | Low (research) | P3 |
| T-1229 Sector-aligned option picks (research) | Same; needs `sector-indices` files (still empty). | Build after the sector files land | M | Low (research) | P3 |
| T-1591 Positional red-flag facts | Code live (cb8fdb5e). Needs results, pledges and ASM/GSM files (folders empty). | Build after the files land | M | Low | P3 |
| T-1263 Approval withdraw / suspend / rollback | Plan ready (manifest fingerprint, owner-only withdraw, mismatch -> HOLD). | Owner (approve), then build | M | Medium (approval path) | P2 |
| T-368 Reproducible replay evidence | Overlaps T-1263 / T-1153 (all are "one evidence manifest"). | Owner (one approval for the manifest family); build after T-1263 | L | Medium | P3 |
| T-1149 Bad tick packets | Still real: `tick_from_kite` (mia/signal_engine/collector.py:412) lets `inf` through and `int(volume)` can raise mid-batch. | Owner (audit batch yes), build first: S fix + test | S | Low | P2 |
| T-1151 Check deployed effective policy | Read-only evidence (running SHA, mounted config, mode override). No code risk. | Owner (audit batch yes), build now | S | Low | P2 |
| T-1153 Experiment manifests | Part of the manifest family (T-1263, T-368). | Owner (audit batch), build after T-1263 | M | Low | P3 |
| T-1154 Resumable bounded searches | New capability; needs T-1153 first. | Build after T-1153 | L | Medium | P3 |
| T-1156 EMA44 audit | Research: list every EMA44 use, pre-register a neutral comparison. | Owner (audit batch), build now | S | Low | P3 |
| T-1157 Fees by trade date | Still real: `mia/option_charges.py` takes no trade date. Needs the dated fee schedule from primary sources (D-004). | Owner (audit batch), build now | M | Medium (P&L numbers) | P2 |
| T-1160 Deterministic path survives AIAD failure | Tests only; one offline cross-service test. | Owner (audit batch), build now | S-M | Low | P3 |
| T-1161 Version regime thresholds | Still real: `mia/orchestrator/regime.py` constants. Touches the settings registry (lead only). | Owner (audit batch), build after T-1023 sorts the 71 settings | M | Low (values unchanged) | P3 |
| T-1163 Align native worktree records | Obsolete: the coordinator it audits was retired (fcd976a9, collaboration.py deleted); the task DB is the one board. | Close as obsolete | - | - | - |
| T-1164 Market-event lineage | Real but large (spool sequence through decisions and delivery). | Owner (audit batch), build after T-1520 (one market-data owner) | L | Medium | P3 |

## Counts

- Build now (lead can start today): 11 - T-1082, T-1281 (merge + API part), T-1399, T-1403, T-1261, T-1653, T-1425 (sorting), T-993, plus T-1151, T-1149 and T-1156 once the audit batch yes comes back.
- Build after a named prerequisite: 15 - T-987, T-1044, T-1184, T-1257, T-1662, T-857, T-824, T-1226, T-1229, T-1591, T-1153, T-1154, T-1161, T-1164, T-368.
- Waits only for one owner yes/no: 12 - T-1176, T-1137, T-1628, T-1500, T-1067, T-1456, T-1458, T-1342, T-1839, T-1263, T-1157, T-1160 (T-1149, T-1151, T-1156 are in the same audit yes but listed under build now).
- Owner action on the PC: 5 - T-1718, T-113, T-1449, T-298, T-1451.
- Wait for data: 5 - T-1350, T-294, T-211, T-496, T-1336.
- Close: 2 - T-1163 (obsolete), T-1083 (superseded by T-1718).
- Held by the owner, no question: T-903 (Next.js), T-1191 (cloud, 15 Nov).

## Questions for the owner (one yes/no each)

**Safety and infrastructure**
1. T-1500: keep full internet for the AI container (your T-1258 choice) and close the ticket? 
2. T-1137: may the lead change the dev stack so it reads market data only, instead of joining the whole production network?
3. T-1628: may the lead delete the stray 1-byte `/.git` file in the WSL root (as root) and close the ticket?
4. T-1176: do you accept "one candle owner" (Orchestrator reads the engine's bars) if Monday's live check shows the same bars with fewer Kite calls?

**Audit backlog (T-1149..T-1164)**
5. May the lead build the audit fixes T-1149 (bad tick packets), T-1151 (check deployed policy), T-1156 (EMA44 audit), T-1157 (fees by trade date) and T-1160 (AIAD-down test) now? (T-1163 closes as obsolete; T-1153/T-1154/T-1161/T-1164 follow later.)
6. T-1263 + T-368 + T-1153: approve one "evidence manifest" build where a strategy approval is tied to its exact code, data and costs, and only you can withdraw, suspend or roll it back?

**Trading research (paper only, no live change)**
7. T-1342: run a forward paper test of staged-breakdown variants A and D (shadow, still off)?
8. T-1839: run the forward paper check of "T1 at 1.0R or more" and "hold to 15:15"?

**Data and features**
9. T-1257 / T-1067: after Monday's verify shows equal counts, may the lead retire the server news collector and news.db, keeping 90 days of headlines and company events as evidence?
10. T-1281: may the Desk drop the Review views that duplicate other pages, each moving to one home page (list shown before removal)?
11. T-1458: approve voice slice 1 (spoken alerts with plain template text and Windows voice; local models later in AIAD)?
12. T-1456: is it fine for the long-term portfolio optimizer to take your account value as an advisory input only?

**Owner steps on the PC (no question, just a reminder):** compact Docker's disk file (T-1718), then rotate the Kite
secret (T-113); create the backup key (T-1449, deferred by you); delete the 594 news.db copies (T-1451); legal review
(T-298); drop the NSE files into `evidence/nse-raw/` (unblocks T-1226, T-1229, T-1591, T-824 history, T-496 near-ban).
