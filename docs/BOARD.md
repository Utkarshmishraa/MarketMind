# MarketMind board

**Statuses**: TODO → IN PROGRESS → IN REVIEW → DONE (or BLOCKED with the reason). Owners: Claude, Claude B, Codex, User.

Cleared on 11 Dec 2026 (owner): every earlier ticket was removed for one full review; they stay in git history. Ticket numbers continue after T-4384, D-43 and R-118.

<!-- status:start -->
**Status at a glance** — generated 11 Dec 2026 09:48 IST (after `2ae9874d9`) by `python scripts/tasks.py`; do not edit by hand.

| Owner | IN PROGRESS | IN REVIEW | BLOCKED | TODO | DONE |
|---|---|---|---|---|---|
| Claude | 3 |  | 2 | 12 | 2 |
| Codex |  |  |  |  | 2 |
| User |  |  |  | 2 |  |
| **All (23)** | **3** | **0** | **2** | **14** | **4** |

**In Progress:** T-4386 (Claude), T-4391 (Claude), T-4393 (Claude)

**In Review:** none

**Blocked:** T-4387 (Claude), T-4395 (Claude)
<!-- status:end -->

## Tickets
| ID | Task | Owner | Status | Scope / acceptance |
|---|---|---|---|---|
| T-4385 | P0 · Ideas page promises alerts that will not come | Claude | DONE; live 09:50 11 Dec on 2ae9874d: Ideas names the paper side and the NIFTY trend hold | 'What would change it' says a NIFTY level close 'starts an option alert', but the level-break setups are paper. core/ideas/desk_view_silence.py. Done when the line says alert only for a setup and symbol that can alert, otherwise 'recorded on paper'. Test: core/ideas/tests/test_t4086_silence_index_levels.py. |
| T-4386 | P0 · One scorecard for every call on real option prices | Claude | IN PROGRESS; 11 Dec first figures from the paper ledger (3,881 option ideas since 22 Oct: 29% won, -Rs 728 a trade a lot) and the channel study; no page yet, Arjun needs the export, market state is missing on 2,732 of 3,881 rows | Ours, Liquide and Arjun, winners and losers, rupees per lot after costs, by setup, symbol and market state (rising, falling, sideways). Reuse the paper ledger and the channel study; Arjun from a chat export file, no bot. Done when each source has one comparable line. |
| T-4387 | P0 · Decide live or paper from the option record (owner decision first) | Claude | BLOCKED: owner decision. 11 Dec replay: '30 trades, 10 days, last 30 positive' alerted 427 and lost Rs 3.4 lakh; 'also positive without its best 3 days' alerted 5 (+Rs 10,559) and leaves only the staged index call live (group chosen with hindsight) | Grades today measure the index move, so 'Small edge' setups can lose on the option. Proposed: alert after 30 closed trades over 10 days positive, back to paper when negative; Research shows why a setup is paper. Replay the proposal before changing core/ideas/family_standing.py. |
| T-4388 | P1 · Checklist on every idea card | Claude | TODO | Direction check, NIFTY trend, the setup's option record, spread, rupees lost at the stop for one lot. Done when all five show on each takeable idea, 'not known' where unmeasured. |
| T-4389 | P1 · Daily 'held back today and what happened' | Claude | TODO | Every idea held to paper with its reason and later result on the option, so a case like the 10 Dec NIFTY 25900 put is visible the same day. Information only, never an alert. |
| T-4390 | P1 · Research early momentum signs | Claude | TODO | 10 Dec review: an index breakdown alone does not predict a put day; only agreeing direction checks were slightly positive in both halves. Test breadth, VWAP, opening range, option OI change on held-out sessions; ship nothing that fails. |
| T-4391 | P1 · A position with no stop order at Kite must stand out | Claude | IN PROGRESS; 11 Dec: the Trades mark now stands out and says the app places no order; the Home act-now line is still to do | Trades shows 'No GTT at Kite' in small text while the position card says a stop. Done when it is an act-now line on Home and Trades. The app places no order. |
| T-4392 | P1 · Unplanned service restarts and capture gaps | Claude | TODO | 10 Dec: 30 unplanned service restarts, session recorded 52%, one 1-minute bar gap. Find the cause per restart (deploy, memory, watchdog, machine) from the incident records; done when a normal day has none unexplained. |
| T-4393 | P1 · Failed jobs and a broker permission error | Claude | IN PROGRESS; broker tickers folder now owned by its user (2ae9874d). The failed runs are old sessions retried for ever: session_options 2026-12-04 has no contracts to record; regime_live_check 2026-11-20 found 3 of 8 triggers with live state unknown where replay said uptrend | System shows 6 failed job runs in 24 h (regime_live_check, session_options among them) and broker logs 'Isin map update failed: PermissionError'. Done when each is fixed or removed and System shows no failed run. |
| T-4394 | P2 · Slow reads | Claude | TODO | news event classes 2.9 s, ideas event risk 2.1 s, chart 1.1 s, news 1.1 s, signal decision 0.9 s. Done when System shows none over budget. |
| T-4395 | P1 - 2027 market holiday list: alerts blocked from 1 January | Claude | BLOCKED: NSE has not published the 2027 holiday circular (searched 11 Dec 2026); check again each week, deadline 31 Dec. Third-party lists disagree: not used | System: 2027 session list missing. Add from the NSE circular with URL, title and date retrieved, before 31 Dec 2026. Priority raised from P2 to P1 at owner request, 11 Dec 2026: the app reports no new alerts from 1 January 2027 until the verified 2027 session list is added. Release deadline: before 1 January 2027 IST. Claude retains ownership. Acceptance: add the primary-source NSE calendar with URL, title and retrieval date; verify 2027 trading-day and holiday behavior with targeted session tests and confirm the missing-calendar alert cutoff is resolved after deployment. Preserve fail-closed behavior on unverified days; do not bypass the calendar guard. |
| T-4396 | P2 · Storage over its keep limits and low space on D: | Claude | TODO | 63 GB free (floor 60). Raw capture 13.6 GB (18 sessions, keep 3), option chain snapshots and live ticks over their limits; last restore test and archive copy skipped by market hours. |
| T-4397 | P2 · Compact the Docker disk after the close | User | TODO | About 79 GB only comes back with Docker stopped. |
| T-4398 | P2 · Ideas page is still noisy | Claude | TODO | 'Market mood: not measured yet' repeats on every card and 13 holding reviews crowd Info. Done when unmeasured lines are not repeated and holding reviews sit in one group. |
| T-4399 | P2 · News feeds rate-limited | Claude | TODO | Google News asks us to wait; News shows 'Partial, 8 failed'. Ask less often or drop searches that add nothing. |
| T-4400 | P1 · Send an export of Arjun's chat | User | TODO | Telegram Desktop export to a file on this PC; needed for the scorecard. |
| T-4401 | P3 · Cut code size | Claude | TODO | About 320k lines of Python and 278k of tests. Find what nothing uses after the AI and research removals and delete it with its tests. |
| T-4402 | P3 · Docs still describe the old market-hours deploy block | Claude | TODO | docs/COMMANDS.md and .claude/skills/mm-deploy/SKILL.md; deploy/ops.conf DEPLOY_SESSION_HOLD=0 is the current rule. |
| T-4403 | P3 · Quick pre-push check fails on a board-only commit | Claude | TODO | 11 Dec: 'guards - collection failed' blocked a docs push although mm.ps1 guards and the release gate passed on the same commit. Done when a board-only commit pushes without a full gate. |
| T-4404 | P3 - Retire orphaned channel-ideas presentation model | Codex | DONE; module removed, deployed in 2ae9874d | Follow-up caller audit corrected initial impact: channel-ideas-model.js has no imports/callers in tracked code; raw-time formatter and obsolete AI label are dead code, not live UI defects. Delete core/web/components/desk/channel-ideas-model.js rather than repair unused behavior. Acceptance: no caller references; module removed; existing screen source tests pass. Tests: t4299-ideas-phone-first-screen Vitest test; tracked caller search; mm guards and impact. Claude peer review and merge requested. Isolated checkout D:/workspace/MarketMind-codex-channel-time based on 154193e62 because original Git metadata is read-only. WSL currently denies access. Prepared one-file deletion on branch codex/channel-time-20261211 in D:/workspace/MarketMind-codex-channel-time, base 154193e62. Independent peer review: ced7a45a5 removed card/tests; no tracked direct or dynamic callers remain. Static checks PASS: diff whitespace, no remaining exported-name callers, Desk directory scan invariant. Commit attempt failed exit 1; no hook bypass. WSL guards explicitly failed E_ACCESSDENIED (and would inspect only base while uncommitted); Vitest, guards, impact and cleanup are NOT passed. Claude: review staged deletion, run required tests/guards/precheck, commit and merge through normal lead workflow. Nothing deployed. |
| T-4405 | P2 - Remove misleading AI attribution from channel evidence | Claude | SUPERSEDED | SUPERSEDED by T-4404. Caller audit confirmed the obsolete AI label is in an orphaned module, so no live UI defect is established. Remove the unused model with T-4404 instead of changing its labels. |
| T-4406 | P1 - S1 - Family eligibility cache misses committed WAL changes | Codex | DONE; deployed in 2ae9874d 11 Dec, external-writer test passes, ideas log clean; no live demotion seen yet | Independent review reproduced on isolated SQLite WAL database: after priming paper_families and committing an external demotion without checkpoint, main database mtime stays unchanged, states sees F, cached paper_families remains empty. core/ideas/family_standing.py caches paper_families and views on main-file mtime; refresh clears only its own process. Live option lane reads this eligibility. Scope: family_standing.py and tests/test_family_standing.py. Acceptance: external committed demotions AND promotions refresh eligibility and display without requiring checkpoint; keep connections open in regression. Trading/eligibility owner Claude; Codex peer review requested. Coordinate with T-4387, but cache correctness is independent of promotion-policy choice. Test: `WSL targeted core/ideas/tests/test_family_standing.py with external WAL writer regression; architecture guards and impact precheck`. Owner 11 Dec: Claude resting; Codex takes over fixes. Isolated worktree D:/workspace/MarketMind-t4406, base 154193e62; targeted correctness fix only, no promotion-policy change. Independent review required. |
| T-4407 | P2 · [perf] read news over budget | Claude | TODO | Auto-created by the host watchdog's dev perf capture: data read news 503 ms against its budget 500 ms (perf probe, over budget in 2 probes in a row, 11 Dec 09:20 IST; local-data/perf-probe/latest.json). Find the root cause; the lead closes this after a live check. |
<!-- dates:start -->
## When each ticket changed status

Generated from the task database by `python scripts/tasks.py`; do not edit by hand. The IST day each ticket was created, started (IN PROGRESS), built (IN REVIEW) and done (DONE or SUPERSEDED). A blank cell is a date not known: the record starts 17 Oct 2026 and nothing is guessed.

| Ticket | Created | Started | Built | Done |
|---|---|---|---|---|
| T-4385 | 2026-12-11 |  | 2026-12-11 | 2026-12-11 |
| T-4386 | 2026-12-11 | 2026-12-11 |  |  |
| T-4387 | 2026-12-11 |  |  |  |
| T-4388 | 2026-12-11 |  |  |  |
| T-4389 | 2026-12-11 |  |  |  |
| T-4390 | 2026-12-11 |  |  |  |
| T-4391 | 2026-12-11 | 2026-12-11 |  |  |
| T-4392 | 2026-12-11 |  |  |  |
| T-4393 | 2026-12-11 | 2026-12-11 |  |  |
| T-4394 | 2026-12-11 |  |  |  |
| T-4395 | 2026-12-11 |  |  |  |
| T-4396 | 2026-12-11 |  |  |  |
| T-4397 | 2026-12-11 |  |  |  |
| T-4398 | 2026-12-11 |  |  |  |
| T-4399 | 2026-12-11 |  |  |  |
| T-4400 | 2026-12-11 |  |  |  |
| T-4401 | 2026-12-11 |  |  |  |
| T-4402 | 2026-12-11 |  |  |  |
| T-4403 | 2026-12-11 |  |  |  |
| T-4404 | 2026-12-11 | 2026-12-11 | 2026-12-11 | 2026-12-11 |
| T-4405 | 2026-12-11 |  |  | 2026-12-11 |
| T-4406 | 2026-12-11 | 2026-12-11 | 2026-12-11 | 2026-12-11 |
| T-4407 | 2026-12-11 |  |  |  |
<!-- dates:end -->
