# 07 — Product and PMO review (T-232, R-076 … R-082)

Role: Senior Product Manager / PMO. Date: 5 Oct 2026 (evening), branch `product-review-2026-10`.
Read-only review: no code, config, deploy, restart or Kite call was made. This file is the only output.

Inputs read: `docs/BOARD.md` (all 149 rows, R-061 … R-082), `docs/handoffs/*`, `README.md`, `docs/OPERATIONS.md`,
`docs/LIQUIDE_PLAN.md`, `docs/designs/T-225-*.md`, `docs/designs/T-229-*.md`, `docs/reviews/T-222-time-exits.md`,
`evidence/sessions/2026-10-05-laptop-33v4igm1/REPORT.md`, `evidence/feedback/2026-10-05/session-notes.md`,
`evidence/testing/2026-10-05/00-SUMMARY.md`, the git history (279 commits) and the code tree (sizes by `git ls-files`).
`docs/COLLABORATION.md` and `docs/MIA_IMPLEMENTATION_PLAN.md` do not exist in this repository (they are in the
frozen MIA copy); the root `CLAUDE.md` and `mia/AGENTS.md`, `mia/SKILL.md` were used instead.

How to read the verdicts: they are PMO recommendations. Technical "how" is the Lead Architect's call (final).
Anything on the safety list or touching a trading rule is the user's call. Nothing here is work until the user
signs section 7.

Not verified by me (stated so nobody relies on it): whether commit `e5ca6aa` actually fixed findings 2–6 of the
session study on the live machine; the content of the small client route folders marked "stub" in section 2; which
machine each recorded deploy time on the board refers to.

---

## 0. Summary for the user (one minute)

1. **The product has no proven edge yet, and the system already says so.** On 5 Oct the risk gate blocked every
   idea on reward:risk (T-217), the backtest gate held all 287 idea events (244 `UNPROVEN_FAMILY`, 43
   `VIX_UNAVAILABLE`), all 36 idea rows lapsed, and the 1 Jul–1 Oct backtest shows the staged families losing
   Rs 614–789 per trade after costs. Until evidence changes that, the honest product is: **a stable session
   monitor for the trades you take yourself, plus an evidence recorder**. It is not an alert service yet.
2. **The evidence loop — the only thing that cannot be rebuilt later — is broken.** After the first live session
   0 of 67 entered ideas could be labelled; the nightly batch is stuck on session 1 Oct with two jobs FAILED and
   one reporting SUCCESS with no output. The Kite subscription ends about 4 Nov: roughly 20 sessions remain and
   R3 needs at least 20 labelled ones. Every evening the batch fails is a session lost for good.
3. **Today's poor live experience was a process failure, not bad luck.** 279 commits in 45 hours; 74 of them
   between 04:00 and 10:00 on the session morning; the feature that flooded your approval queue (Personal trades,
   98 of 138 inbox rows) was committed about three hours before the open and you never saw it before 09:15. The
   test committee ran at 06:30 on session day and its fixes were deployed after it finished (last recorded deploy
   08:37). There was no user acceptance step and no change freeze that was enforced.
4. **Cut list (section 2):** freeze all AIAD work, the selection/timing/exit/regime research code, the data-source
   selector, portfolio/finance/research pages and Insight UI work; remove the second Insight copy and its compare
   timer once T-145 is answered, the Development page from the trading app, stub routes, stray patch files and
   one-time migration scripts; merge the manual journal into Personal trades and three session icons into one.
5. **One PR is acceptable only with a cut line (section 6.4):** robustness, evidence loop, log retention, the
   session-screen fixes you asked for and a read-only outcomes panel go in. Unified-UI rebuild, phone layout and
   every strategy/rule change stay out. It deploys in the evening, never on a session morning.
6. **Fourteen decisions only you can make** are in section 8. The three that cannot wait: Kite subscription after
   4 Nov (D1), the change-freeze and release rule (D2), and accepting that the approval queue may be empty until a
   strategy is proven (D4).

---

## 1. Product definition (one page)

### 1.1 User
One person: a retail F&O and cash trader in India (NSE), trading his own Zerodha account manually, sitting at one
Windows machine (the RTX 5070 Ti, R-075) with a phone on the same Wi-Fi. He is also the product owner and the only
operator. He is not a developer and must not need a terminal during market hours.

### 1.2 Jobs to be done

| When | Job (in the user's words where recorded) | What the system must do | Must not do |
|---|---|---|---|
| Pre-open 08:30–09:15 | "Is everything ready? What should I watch today?" | One go/no-go screen: Kite logged in, services healthy, SHADOW, forwarding off, recorder armed, ban list loaded, last night's batch complete. The day's watch levels (index plan) as information | Ask for terminal commands; show yesterday's leftovers as actionable |
| In-session 09:15–15:30 | "Monitor what matters most": the trades I am in — stop, target, exit watch (R-074). Secondary: a short queue of ideas worth a look | One screen that does not move. Active trades on top (my positions + entered ideas) with level, distance to stop, verdict. Ideas only if they passed the gates. Record everything | Reshuffle, flood (98 personal events in the queue), show expired or non-existent contracts, place or suggest placing orders, notify without approval |
| Post-close 15:30–20:00 | "What went wrong, what to avoid, how to improve" (R-080, R-082) | Automatically: archive the session, label every idea outcome after costs, compare with Liquide references, publish one report. Keep all logs so any minute of the day can be reconstructed | Need a developer; lose data; quote accuracy that is not measured |

### 1.3 Success — measurable, from system data
Targets are proposals for the user to confirm (decision D14). "Session" = one NSE trading day on the live machine.

**Leading metrics (system health and usability; judged per session, from day one)**

| # | Metric | Target | Measured from | 5 Oct actual |
|---|---|---|---|---|
| L1 | Unplanned restarts of `mia-*` services 09:00–15:35 | 0 | journal, unit table in the session report | 0 crash restarts (10 starts on the day, all planned) |
| L2 | Deploys inside the freeze window | 0 | `/var/log/mia-deploy.log` | not in the report — add |
| L3 | Unhandled server errors (`Exception in ASGI application`) per session | 0 (alarm at > 5) | journal error first-lines | 220 Athena + 3 Orchestrator |
| L4 | Option-chain snapshot minutes recorded | ≥ 371 of 375 (99 %) | `snapshots.db` rows per minute | not reported per minute — add |
| L5 | After-close batch: jobs SUCCESS **for the same session** by 20:00, each with non-empty output | 8 of 8 | `batch_scheduler/state.json` + file counts | 0 of 8 for 5 Oct at export; 2 FAILED on 1 Oct |
| L6 | Entered ideas with an outcome label by 08:00 next day | ≥ 95 % | scoreboard | 0 of 67 |
| L7 | Evening study report published without manual steps | yes, by 17:00 | `evidence/sessions/<date>-<host>/` | manual on 5 Oct; automatic from 6 Oct (unproven) |
| L8 | Non-idea rows in the approval queue | 0 | inbox by category | 98 PERSONAL_TRADE |
| L9 | Ideas shown after their contract/validity ended; ideas expired before activation recorded | 0 / 0 | idea events | 1 seen by user / 35 |
| L10 | Alerts per open personal position per state | ≤ 1 per state change | Tracker events | 31 LIMIT_STOP_ADVISED for 20 positions |
| L11 | Recovery after a killed service / WSL reboot (drill) | ≤ 90 s / ≤ 5 min, no user action | fault drill (T-224) | drills not yet run on the live machine |
| L12 | User leaves the session screen during market hours | ≤ 3 times, none to find a trade | client route telemetry (to add) or user's note | constant switching (user feedback) |

**Lagging metrics (does it help trading; judged only on ≥ 20 labelled sessions, never before)**

| # | Metric | Target | Measured from |
|---|---|---|---|
| G1 | Net expectancy per notified idea, 1 lot, after costs | > Rs 0 out of sample, and better than the Liquide references on the same sessions | scoreboard (T-182), `costs.yaml` |
| G2 | T1-before-stop rate, always quoted with G1 | above Liquide's on the same sessions (Liquide self-reports ≈ 55 %; measured 33 % on 6 trades) | scoreboard |
| G3 | Timing vs Liquide: median (MIA time − Liquide time), with contract-match rate | ≤ 0 min, ≥ 80 % same contract | scoreboard pairs (7 of 16 within 15 min today) |
| G4 | Loss containment: worst idea / worst day at 1 lot | within Rs 1,500 / Rs 2,500 (user limits) | scoreboard, Tracker `risk_day` |
| G5 | Ideas shown that had no follow-through (noise) | falling week on week | scoreboard |
| G6 | Personal trades: share of positions where the advised stop/exit was reached before the user's exit, and what following the verdict would have changed | reported, no target yet (R-080, local only) | study folder on the live machine |

Rule: no accuracy or rupee figure is quoted anywhere (UI, docs, chat) unless L5 and L6 were met for the sessions it
covers.

### 1.4 Non-goals (explicit)
- No order placement, modification or cancellation — ever, by any component.
- No notification (Telegram or other) without Orchestrator approval by the user; forwarding stays off.
- Not an auto-trader, not investment advice; AI explains evidence and never approves.
- Not a multi-user or internet-facing product; home Wi-Fi at most (R-075).
- Not a portfolio/wealth manager, news terminal or AI workbench in this phase — those exist in the code and are
  frozen (section 2).
- Not option selling (T-119), not medium-term stock calls (T-016) until option buying is validated.
- No hardcoded thresholds; no parameter change without the T-187 promotion gate and user approval.

---

## 2. Feature inventory

Size = tracked lines (code + tests where they sit in the folder), rounded. Usage = evidence from the 5 Oct live
session report or user notes; "none recorded" means the data does not show use, not that it was unused.
Verdicts: KEEP (as is) · FIX (defect blocks its reason) · MERGE · FREEZE (keeps running, no new work, no tickets) ·
REMOVE.

### 2.1 Core session path

| # | Feature / capability | Where | Reason (R-id) | 5 Oct usage evidence | Size | Verdict — reason |
|---|---|---|---|---|---|---|
| 1 | Kite login, session, quotes, positions (read-only) | Athena `broker_*`, `zerodha_service`, Settings page | R-068, R-062 | Session ran on it; no token events | part of 27k Athena | **KEEP**; FIX the 209 `ResponseValidationError` + 11 `SettingsResponse` errors (L3) |
| 2 | Approval inbox | `orchestrator/inbox.py`, dashboard | R-062, R-074 | 138 rows today; 2 approvals (1 index plan, 1 personal), 0 idea approvals | ~1k | **FIX** — ideas only, stable order (T-229 batches 1–2 built, not user-accepted) |
| 3 | Personal trades: positions, levels, HOLD/TIGHTEN/BOOK/EXIT verdict, alerts, page, charts | Tracker `personal_trades.py`, `ideas/levels.py`, client page | R-072, R-073, R-074 (T-210 itself was built before a requirement id existed) | The most-used feature: 20 positions, 98 events | ~3k | **KEEP + FIX** — this is the product today; cut alert noise (L10), keep events out of the queue |
| 4 | Active-trades monitor (`/monitor`, Active panel, approved-waiting strip) | `ideas/monitor.py`, dashboard | R-074 | Built after the session; unseen by the user in a live session | ~1k | **KEEP** — acceptance in the next session is the gate |
| 5 | Idea engine: 6 families (BREAKOUT, PULLBACK, INTRADAY_×2, STAGED_×2) | `orchestrator/ideas/*` | R-061 (Liquide benchmark), LIQUIDE_PLAN | 133 ideas opened; 0 approved; all lapsed; 35 expired before activation; non-staged families show targets with no ACTIVATED | 5.7k | **FREEZE rules, FIX bookkeeping** — keep generating in SHADOW for evidence; no rule tuning; lifecycle events must be correct or outcomes are worthless |
| 6 | Stock (equity) ideas in the approval queue | same | R-061 | 229 STOCK_IDEA rows all time, all LAPSED, none ever approved | — | **MERGE into the paper record** — out of the queue until F&O loop is proven (decision D11) |
| 7 | Risk gate on every idea (enforce) | `ideas/risk_gate.py`, `risk.yaml` | R-062, T-217 decision | Blocks every idea on reward:risk; verdict not stored | ~0.6k | **KEEP + FIX** — store the verdict with the idea (study finding 8) |
| 8 | Backtest gate (shadow) + strategy library | `ideas/backtest_gate.py`, `strategies.yaml`, `replay_lab/backtest` | R-071 | 287 verdicts, all HOLD | 2.7k + gate | **KEEP in shadow; enforce = NO-GO** until ≥ 20 sessions and D1–D4 of the design |
| 9 | NIFTY 09:30 index plan card | `staged.index_levels` | R-061 | 1 row, approved by the user although it is "a watch, not an entry"; CE/PE "not named" | small | **FIX** (T-234) — information-only, no Approve/Reject |
| 10 | NIFTY decision pipeline (regime → forecast → RiskEngine → decision) | `pipeline.py`, `regime.py`, `forecast.py`, `engine.py`, `risk.py` | R-062 | Every evaluation NO_TRADE in SHADOW (T-220: no stop/T1 planner) | ~4k | **FREEZE** — runs, records; no work until R3. Architect to say whether it or the idea engine is the long-term path; two decision engines is one too many |
| 11 | Trade Tracker lifecycle, risk day, outbox | `trade_tracker/*` | R-062 | 5,284 Operations events; no crash | 2.7k | **KEEP**; time/session-end exit is a pending user decision (D7) |
| 12 | Orchestrator dashboard page (Triggered tab, charts, KPI cards, watchlist, alerts feed, alarm) | `orchestrator/dashboard/*` | R-074, R-081 | The page the user lived on; "too many issues" | 3.7k JS/CSS | **FIX** — T-233 chart size/scroll, stability; it becomes the single session screen (R2 step 1) |
| 13 | Session control page (pre-open checks, notes, Liquide screenshots) | client `/session` | R-064 | Used pre-open | small | **KEEP** — becomes the morning go/no-go checklist |
| 14 | Notifier / Telegram bot | `telegram_bot` | deferred by rule | off; DB absent on the live machine | 0.3k | **FREEZE (off)** |

### 2.2 Evidence and robustness

| # | Feature / capability | Where | Reason | 5 Oct usage evidence | Size | Verdict — reason |
|---|---|---|---|---|---|---|
| 15 | Option-chain minute snapshots + daily archive | `insight_data/snapshots.py`, `archive.py` | R-077, T-164, T-183 | 4 archive files for the day; per-minute completeness not reported | part of 2.8k | **KEEP + FIX reporting** — irreplaceable until 4 Nov; add L4 to the report |
| 16 | Live-session recorder | `replay_lab/tools/live_session_recorder.py` | R-062 | 227 rows | small | **KEEP** |
| 17 | After-close batch scheduler (8 jobs) | `batch_scheduler`, `batches.yaml` | R-061, T-024 | Stuck on session 1 Oct; `market_events` FAILED ×3, `backtest_fetch` FAILED ×2, `replay_universe` SUCCESS with 0 files; per-symbol `HTTPStatusError` | 0.5k + jobs | **FIX — top priority** (L5) |
| 18 | Outcome ledger + scoreboard vs Liquide | `replay_lab/outcomes.py`, `tools/scoreboard.py` | R-061, R-082 | 0 of 67 labelled | ~1k | **FIX** — depends on #17 |
| 19 | Market-event calendar + F&O ban list | `market_events` | T-012; ban gate is safety | Nightly NSE download timed out; list loaded by hand at 07:01 | 0.6k | **FIX** — ban list must load unattended or the day is BLOCKED visibly (D8) |
| 20 | Operations collector + page | `market_observability`, `orchestrator/operations.py` | R-077 | 42,882 events on the day | 0.4k + | **KEEP + FIX retention** — events and reports are deleted after 14 days (`operations.py:112`); that contradicts "keep all logs" unless archived first (D10) |
| 21 | systemd units, watchdog, incident files | `deploy/systemd`, `scripts/watchdog.sh` | R-061, R-077 | 978 watchdog runs, 5 incidents, 0 MIA crash restarts | ~1k | **KEEP**; drills (T-224) never run on the live machine — **FIX by proving** |
| 22 | Local-AI analysis of incidents | `scripts/ai-diagnose.sh` | R-061 | 5 runs | small | **FREEZE** — nice to have; must never delay a restart |
| 23 | `marketmind verify`, release gate, pre-push hook, update with rollback | `scripts/verify.py`, `release-gate.sh` | T-172, T-209 | 7 verify PASS on the day | ~2k | **KEEP** — add a freeze-window refusal (section 3.3) |
| 24 | Session export / import / study + evening auto-publish | `scripts/session_*.py`, `Study-*.cmd` | R-077, R-080, T-230 | Produced the report this review rests on | ~1.5k | **KEEP**; MERGE the three desktop icons (Export, Import, Study) into Study; auto-push from the live machine needs the architect's OK |
| 25 | Journal retention | `bootstrap-wsl.sh` §11 | — | 39,441 lines on the day | — | **FIX** — capped at 500 MB / 30 days; daily journal export into the session archive before it rolls off |
| 26 | Test committee (10 agents) | `docs/TESTING_COMMITTEE.md` | R-061 | Ran 06:30 on session day | doc | **KEEP, reschedule** — runs on the release candidate the evening before, never on session morning |
| 27 | Runtime permissions (`perms check/fix`) | `scripts/runtime-perms.sh` | T-215 | clean | small | **KEEP** |
| 28 | Launcher, Update, Repair, Terminal icons | root `.cmd`, `scripts/*.ps1` | R-061 | used daily | ~2k | **KEEP** |
| 29 | Phone / home-Wi-Fi access with login | `mia-lan-gateway`, `Set-PhoneAccess.ps1` | R-075 | Built 17:5x on 5 Oct; not accepted | new | **KEEP built, OFF until R1 exits** — new network surface is not for a week when the core is being stabilised |

### 2.3 Market data and Insight

| # | Feature / capability | Where | Reason | Usage evidence | Size | Verdict — reason |
|---|---|---|---|---|---|---|
| 30 | Kite-built Insight data API (:8004): chain, OI, instruments, contract facts | `insight_data` | R-065, R-068, T-143 | 344 Operations events; feeds option evidence | 2.8k | **KEEP** |
| 31 | Insight dashboard copy (:4173), embedded as "Market insights" | `mia/Project insight` | R-065 | none recorded | 37.7k (third-party copy) | **FREEZE** — not on the session screen; no UI work on it |
| 32 | Second Insight copy (:4174, remote original) + market-hours compare timer | `mia/insight-reference`, `insight_data/compare.py` | T-143, T-145, T-148 | 3 "insight_reference degraded" incidents; T-145 conclusion never written | 37.7k (duplicate copy) | **REMOVE after T-145 is answered once** — a permanent service and incident source for a one-off comparison. Architect to confirm the independent index-price check (T-148) does not depend on :4174 |
| 33 | Data-source selector (providers, Settings/F&O control) | `insight_data/providers.py`, client | R-067 | none; one real source exists | ~1k | **FREEZE** — a selector with one source is speculative; resume only after D1 says which second source |
| 34 | Stock contract facts (`/api/instruments/<stock>`) | `insight_data` | R-068, T-191 | in review | small | **KEEP** — accept or reject in one check |
| 35 | Sector / market-cap chips on stock cards | T-018 | none beyond the ticket | in review | small | **FREEZE** — cosmetic on cards that are leaving the queue (#6) |

### 2.4 Athena client pages (the "many pages" problem)

Sidebar today: Session control, Personal trades, Dashboard, Market insights, Orchestrator, News, Portfolio,
Research lab, Live chart, System links, Settings, Batch jobs, Development, AIAD link — 14 destinations.

| # | Page | Reason | Usage evidence | Size | Verdict — reason |
|---|---|---|---|---|---|
| 36 | Dashboard (Athena market dashboard, heatmap, index strip) | pre-board history; R-074 mentions it | user: "things kept jumping" | large (components) | **MERGE** — market strip into the session screen (R2); no separate redesign (T-229 batch 3 NO-GO as written) |
| 37 | Personal trades page | R-072 | used | small page + components | **MERGE** into the session screen's Active panel; page stays as history view |
| 38 | Orchestrator (embed) | R-074 | used | small | **KEEP** — becomes home |
| 39 | Live chart | T-174 | none recorded | 0.5k | **MERGE** — one chart component, opened from a trade row |
| 40 | News | pre-board; T-139/T-153/T-175 were all defects | none recorded in session | 0.2k page + ~3k services | **FREEZE** — works; out of the session screen |
| 41 | Portfolio, Finance, holdings analysis, optimizer, recommendation, signal calibration | NO RECORDED REASON on this board (pre-4 Oct history) | none recorded; `/settings` and portfolio models are a likely source of the validation errors | page 1.6k + ~8k services | **FREEZE, hide from the session nav** — not part of the stated aim |
| 42 | Research lab (`/backtesting`), "Publish MIA data to AIAD" | R-063 | none recorded | small | **FREEZE** |
| 43 | Settings (Kite connect, sources, retention) | R-068, R-064 | used (login) | 3.5k | **KEEP**; FIX the SettingsResponse errors; T-147/T-083 close on the next real login |
| 44 | Batch jobs page | T-024, T-216 | — | small | **KEEP** (ops view) |
| 45 | System links (23 links) | T-135 | — | small | **MERGE** into one health strip; the page itself is a symptom of too many systems |
| 46 | Development page (board viewer in the trading app) | T-135-era; NO RECORDED REASON as a user need | — | page + `development_workspace.py` | **REMOVE from the app** — replaced by the one-screen status (section 5.3) |
| 47 | Routes `analysis`, `audit`, `signals`, `fno`, `chat`, `finance`, `ledger-maintenance`, `login` | NO RECORDED REASON | none | 2–45 lines each (stubs/redirects — tester to confirm) | **REMOVE** dead routes after confirmation |
| 48 | Manual trade journal form (Session control) | T-166 | superseded by fills from Kite (`40c7015`) | small | **MERGE** into Personal trades |
| 49 | Athena AI-era services still in the tree (`ai_gateway`, `ai_orchestrator`, `grounded_research`, `fact_checker`, `mcp_sse_client`, `knowledge_*`, decision fusion, etc.) | R-063 said AI leaves MIA | unknown | part of 21k services | **Architect audit → REMOVE what is dead**; the 21k-line service folder is the largest maintenance cost in MIA |

### 2.5 AIAD and AI features

| # | Feature | Reason | Usage evidence | Size | Verdict — reason |
|---|---|---|---|---|---|
| 50 | AIAD API + web (chat, workspace, Requests, Knowledge, Repository, Overview, Market/Trade desk tabs) | R-063, R-064, R-069 | aiad-api: 13 failed, 11 auto-restarts, 41 starts; aiad-web: 19 failed; no in-session use recorded | 10.9k src + 3.4k web + 6.8k tests | **FREEZE all features; FIX only the crash loop** so it stops generating incidents. AIAD is advisory (R-069): it must not be in the required health set for a session |
| 51 | "Explain with local AI" per idea; AI validation of activated ideas (T-130) | R-069 | none recorded | small in MIA | **FREEZE** |
| 52 | Evidence intake timer (every 2 min, 490 runs/day), daily reference compare | R-063, T-028 | runs | — | **KEEP the Liquide reference ledger** (the benchmark needs it); intake cadence is the architect's call |
| 53 | Local-vs-cloud shadow comparison, paid escalation design, CLI providers | R-064, T-116, T-121, T-122 | no data (CLIs not logged in) | docs + code | **FREEZE** — no reason tied to the trading aim this quarter |
| 54 | Repository tab (index the code base), BM25 knowledge search, model auto-pick, warm/cool timers | R-063/R-064 | warm ran 08:55 | — | **FREEZE** |

### 2.6 Research code built ahead of data

| # | Feature | Reason | Evidence | Size | Verdict — reason |
|---|---|---|---|---|---|
| 55 | Selection model + feature store | T-184 | "does not beat the rule baseline" on a diagnostic sample | part of 7k replay_lab | **FREEZE until ≥ 20 labelled sessions** (T-211) |
| 56 | Timing variants, exit experiments, regime gate | T-185, T-186, T-188 | built, off | — | **FREEZE** (same) |
| 57 | Parameter governance / promotion gate | T-187 | built; no once-only holdout ledger in `promote.py` | — | **KEEP** — it is the only door for rule changes; fix the ledger gap before its first use |
| 58 | Replay view + replay lab | R-061 | replay universe has 0 files on the live machine | — | **KEEP as the soak tool** (section 3.3); FIX data bootstrap with #17 |

### 2.7 Housekeeping removals (no user-visible effect)

| Item | Verdict |
|---|---|
| `mia/athena/app/app_factory_current.patch`, `logging_config_current.patch` | REMOVE (stray patch files) |
| `scripts/migrate-legacy-mia.sh`, `rollback-legacy-mia.sh`, `migrate-to-monorepo.sh` | REMOVE once the architect confirms both machines are migrated (they are, per T-096/T-103) |
| `mia/docs/PROJECT_TRACKER.md` and other pre-4 Oct ledgers | Keep as archive, never edited |
| `docs/MONDAY_RUNBOOK.md` | MERGE into OPERATIONS §1 (it was for one day) |
| Board rows T-105/T-106 (daily routine) | Not tickets — move to the morning checklist |

**Scale:** the frozen and removed items are roughly 100k of the about 210k tracked lines (two Insight copies
75k, AIAD 21k, Athena portfolio/AI-era services about 10k — the last figure is an estimate pending the audit).

---

## 3. Process audit — 3 Oct 21:00 to 5 Oct 18:00

### 3.1 Facts

| Fact | Source |
|---|---|
| 279 commits in about 45 hours — the repository's whole history | `git log` |
| Commits in every hour from 4 Oct 19:00 to 5 Oct 09:59 (15 hours without a gap), 13–26 per hour | `git log` by hour |
| 74 commits between 04:00 and 09:59 on the morning of the first live session | same |
| Recorded deploys on session day before the open: 06:47, 07:23, 08:37 (38 minutes before 09:15) | board rows T-218, T-212, T-225 |
| Board: 149 rows, ticket ids to T-236; 115 DONE; 16 IN REVIEW, most "waiting for the user" or "waiting for today's session" | board status block |
| About 30 tickets were marked APPROVED by "a Claude review agent" with one timestamp, 5 Oct 03:50, after the user reassigned Codex's reviews at 03:20 | board rows |
| Test committee ran 06:30–07:30 on session day; 12 P1 findings; fixes were then written and deployed before the open; fault drills deferred and still TODO (T-224) | `00-SUMMARY.md`, board |
| The live machine was decided at about 08:45 on session day (T-207) | board |
| Personal trades (T-210) was committed that morning (`9b09fcb`), its verdict alerts (`39394d0`, `40c7015`) and chart tab (`3b53ac3`) shortly after | `git log` |
| R-071 (backtest every idea) was requested on 5 Oct; design plus three build batches landed the same day, two deployed at 08:37 | board T-225 |
| T-229 design lists five user decisions "to record before Batch 1"; batches 1 and 2 were built the same evening with no decision recorded on the board | design §7, board |
| R-075 (phone access) requested about 17:15; built and "security review APPROVED WITH NOTES" by about 17:55 | board T-231, `4d9fc90` |
| "Sprint 2" was planned at 05:30 on session day and was overtaken by a new programme by 17:35 | board |

### 3.2 What caused the poor live experience

1. **Features shipped the morning of the first live session.** The approval queue was flooded by a feature the
   user had never seen (98 of 138 rows). Nothing in the process asked "has the user accepted this on the live
   machine?" before it went live.
2. **No definition of ready.** A sentence from the user became a ticket and code within hours, without a recorded
   reason, acceptance criteria or a design decision by a named role. T-210 was built before its requirement id
   existed; T-229's own decision list was skipped.
3. **No soak.** Nothing ran through a full replayed session between "tests pass" and "live at 09:15". The defects
   the user hit (premature expiry on 35 ideas, events without ACTIVATED, 220 server exceptions, alert noise) are
   all visible in a replay or a journal count; none needs a live market to find.
4. **Testing on the wrong day, on a moving target.** The committee tested commit `2ffc434` at 06:30; what ran at
   09:15 was several deploys later. Its P1 fixes were themselves untested by it. The machine that ran the session
   was confirmed 30 minutes before the open.
5. **Review was not independent.** Builder, reviewer, tester and "lead" were the same model family, often in the
   same hour; thirty approvals share one timestamp. "IN REVIEW → DONE" measured that a second agent read the
   diff, not that the change did its job for the user. The only independent check available — the user on the
   live machine — had 16 items queued on him with no script.
6. **The freeze rule existed and did not bind.** "No deploys 09:00–15:35 unless broken" permits a deploy at 08:59
   and has an escape clause the builder judges. Update "asks first" during market hours; it does not refuse.
7. **WIP without limit.** Three tickets IN PROGRESS, 16 IN REVIEW, 4 BLOCKED, and new work started on top
   (backtest gate, phone access, session tools) while the evidence batch was failing.
8. **The board became noise.** Status cells of several hundred words, DONE rows inside P0/P1 sections, stale
   requirement statuses (R-061…R-063 still "IN PROGRESS"), routine chores as tickets. The user cannot see in a
   minute what is true.
9. **Building ahead of evidence.** Selection model, timing, exits, regime gate, promotion gate, backtest library
   and enforce path were all built in two days for a strategy whose measured expectancy is negative and whose
   labelling pipeline produced zero labels. This consumed the capacity that robustness needed.

### 3.3 Process rules going forward (proposed; binding once the user signs D2)

**Definition of Ready (a ticket may enter Now only when all are true)**
1. Linked requirement id with one sentence of *why* (R-078). No R-id, no ticket.
2. Acceptance criteria the user can check on the live machine, written as steps and expected result.
3. Role sign-offs recorded on the ticket: PMO go (scope, priority, release), Architect (design decision or "no
   design needed"), Trading-domain researcher with sources if a trading behaviour is touched (R-079), User if it is
   on the "only the user decides" list (section 4.2).
4. Named files/owner, test command, rollback note.
5. Size: one evening's work or less; otherwise split.

**Definition of Done**
1. Tests added and release gate green on the exact commit.
2. Review by an agent that did not write the change, in a fresh context, with the checklist in `mia/SKILL.md`;
   reviewer writes what it ran, not only "APPROVED".
3. Soak: one full replayed session (most recent recorded day) with zero unhandled exceptions and the expected
   counts (ideas, events, inbox rows) compared with the previous release.
4. Deployed to the live machine in the release window; `marketmind verify` PASS.
5. **User acceptance on the live machine** against the ticket's steps. Until then the status is "AWAITING USER",
   not DONE. Acceptance of anything visible in-session happens in a live session, with the previous behaviour
   one command away.

**Change freeze**
- Trading days: **no deploy, restart or config change from 20:00 the previous evening to 15:45**. The only
  exception is an incident (section 4.3), declared by the operator (the user), fixed by rollback first.
- `marketmind update` and Repair **refuse** inside 08:30–15:45 unless run with an explicit incident flag that is
  logged; outside the release window they warn.
- Agents may commit to a branch at any time; they may not deploy to the live machine outside the window.
- No release on the evening before a session if the user will not be present for acceptance the next day.

**Release cadence**
- One release per trading day at most, **16:30–20:00**, after the evening study is published. Recommended rhythm
  while R1 is open: Tuesday and Thursday evenings only.
- Sequence: release gate → deploy to the dev machine → replay soak → deploy to the live machine → verify → tag
  `known-good-<date>` only **after** the next session passes the morning checklist and ends without incident.
- Morning go/no-go (08:30–09:00, user, one screen): Kite logged in on the live machine · all required services
  PASS on one commit equal to the released tag · mode SHADOW, forwarding OFF · ban list loaded for today ·
  contract facts FRESH · recorder and snapshot timers armed · last night's batch 8/8 for the previous session ·
  disk free above threshold. Any red → run the session on the previous known-good tag, not a fix.

**Rollback rule**
- Roll back first, diagnose after. Any L1/L3 breach in session, a failed morning checklist item caused by the
  release, or the user saying "it is worse" → `marketmind update known-good-<date>` (outside the session, or as
  an incident inside it). No forward-fix during market hours.

**WIP limits**
- IN PROGRESS: 2 tickets total. AWAITING USER: 5. If the user queue is full, building stops and the agents
  prepare acceptance scripts instead.
- One epic at a time per release theme (R1 → R2 → R3). Nothing from a later release starts while an exit
  criterion of the current one is red.

**How findings become tickets**
1. Every finding (study report, review track, user note) goes to an **Intake** list as one line: evidence path,
   severity (S1 safety/data loss, S2 wrong information shown, S3 usability, S4 cosmetic), proposed role.
2. PMO triages twice a week (and after each session study): duplicate → merge; no reason → reject with a line;
   otherwise assign an R-id and write acceptance.
3. Architect adds the design decision. User signs anything on his list.
4. Only then it gets a T-id and enters Next. S1 may skip the queue but not the definition of ready.
5. Review-track files in `docs/reviews/2026-10/` are evidence, not a backlog; items not triaged in two weeks are
   closed with a note.

---

## 4. Roles and RACI

### 4.1 Roles

| Role | Held by | Mandate |
|---|---|---|
| User / Product owner / Live-machine operator | the user | Owns the aim, risk limits, every trading rule, mode switches, acceptance, Kite login, incident declaration |
| PMO | a designated agent session, recorded on the board per release | Go/no-go on *whether and when* work happens; intake, priority, WIP, release calendar, board. **PMO go-ahead is mandatory** before any build starts and before any release |
| Lead Architect | a designated agent session | **Final** on *how*: service boundaries, data flow, schemas, failure handling, what to delete. Not final on scope, timing, trading rules or safety items |
| Lead Tester | agent | Test plan, soak, committee, defect severity; can block a release on S1/S2 |
| Performance | agent | Budgets and measurements; advises |
| UI/UX | agent | Layout and interaction proposals; advises the architect |
| Trading-domain researcher | agent | Sources and evidence for any trading behaviour (R-079); proposes, never decides |
| Developer agents | agents | Build exactly the ticket; stop and ask on scope |
| Reviewer agents | agents that did not write the change | Independent check against the checklist and acceptance |

Precedence when roles disagree: Safety list > User decision > PMO go/no-go (scope, timing) > Architect (design) >
everyone else. The architect's decision is final among agents on design; PMO cannot change a design, the
architect cannot start or release work without PMO go, and neither can override the user or the safety list.
Independence caveat: every agent role is the same model family. The only independent gates are the automated
release gate and the user's acceptance; see decision D9.

### 4.2 RACI

R = does the work · A = accountable, decides · C = must be consulted before · I = informed after.

| Activity | User | PMO | Architect | Tester | Perf | UI/UX | Domain | Dev | Reviewer |
|---|---|---|---|---|---|---|---|---|---|
| Requirement intake (R-id, reason) | A | R | C | I | I | C | C | I | I |
| Prioritisation, go/no-go to start work | C (signs the list) | A/R | C | C | I | I | I | I | I |
| Design decision | I (C if user-visible flow) | C | A/R | C | C | C | C | C | I |
| Build | I | I | C | I | I | C | I | A/R | I |
| Code review | I | I | C | I | I | I | I | C | A/R |
| Test, soak, committee | I | C | C | A/R | R | I | I | C | I |
| Release go/no-go (evening) | A (says yes) | R (prepares, recommends) | C (veto on design risk) | C (veto on S1/S2) | C | I | I | I | I |
| Morning go/no-go | A/R | I | I | I | I | I | I | I | I |
| Live-session support | A/R (operator) | I | C (on incident) | I | I | I | I | none in session | none |
| Post-market study | A (reads, decides) | R (triage) | C | C | C | I | R (analysis) | I | I |
| Config / risk-rule / threshold change | **A — only the user** | C | C | C | I | I | R (proposes with evidence via T-187) | R (implements after approval) | C |
| Mode or switch change (SHADOW→PAPER/ALERT, gate enforce, forwarding, phone access) | **A/R — only the user** | C | C | C | I | I | C | I | I |
| Incident | A (declares, chooses rollback) | R (log, follow-up) | R (diagnosis) | C | C | I | I | R (rollback, fix after close) | C |
| User acceptance | A/R | R (script) | I | C | I | I | I | I | I |

### 4.3 What AI agents may never decide or do (any role, any urgency)

1. Place, modify or cancel an order; add code that can.
2. Change a trading rule or threshold: anything in `risk.yaml`, `ideas.yaml`, `strategies.yaml`, `costs.yaml`,
   `validation.yaml`, `selection.yaml`, lapse/expiry rules, stop/target/trail formulas, notification budgets.
   Agents propose through T-187 with evidence; the user approves; the old version stays for rollback.
3. Switch a mode: SHADOW → PAPER/ALERT, risk gate or backtest gate `shadow` ↔ `enforce`, Telegram forwarding,
   phone/LAN access, any listener beyond loopback.
4. Use or re-use the holdout sessions, or quote an accuracy/rupee figure that the scoreboard did not produce.
5. Log in to Kite, read, move or print credentials or tokens; commit account figures, positions or raw broker
   bodies.
6. Deploy, restart or change config on the live machine inside the freeze; declare an incident; skip the release
   gate (`--no-verify`) or mark the user's acceptance on his behalf.
7. Delete or prune evidence, logs, archives or recorded sessions; shorten a retention period.
8. Call a paid or remote AI provider without the user's opt-in for that machine; let any AI output approve,
   rank for approval or auto-promote a trade or a model.
9. Start work without PMO go and an R-id; change a design the architect has decided; edit the Insight original.
10. Resolve a data inconsistency by tuning a rule, or mark a finding fixed without the evidence path.

Incident (the only freeze exception): a required service down and not self-healed in 5 minutes, wrong or stale
data shown as live, or a safety rule at risk. The user declares it; first action is rollback or stop; the fix is
built after 15:45 and released in the normal window.

---

## 5. Board hygiene

### 5.1 Structure

| Section | Contents | Max size |
|---|---|---|
| Status (generated) | The one-screen block in 5.3 | 25 lines |
| Decisions waiting for the user | One line each: question, recommendation, what is blocked | 5 |
| Now | Signed, ready, being built or awaiting acceptance | 7 rows (2 IN PROGRESS, 5 AWAITING USER) |
| Next | Triaged, has R-id and acceptance, not started | 10 |
| Later | One line each, no detail, reviewed monthly | 20; beyond that the oldest are dropped |
| Intake | Untriaged findings | emptied twice a week |
| Requirements | R-id, reason, status ACTIVE / MET / SUPERSEDED, linked tickets | — |

Rules: one row = one line of at most 200 characters plus a link to evidence; history goes to
`docs/board-archive/2026-10.md` (all current DONE rows move there now); statuses are TODO, IN PROGRESS, AWAITING
USER, DONE, DROPPED; a ticket not touched for 14 days in Next falls to Later; routine chores are not tickets.

### 5.2 Disposition of the 34 open rows

| Ticket(s) | Now | Disposition |
|---|---|---|
| T-216, T-206, T-107, T-203 (batch visibility, machine data, post-market review, replay data) | — | **MERGE → one ticket "Evidence loop: batch 8/8 and labels for the same session"** (Now). T-107 closes as superseded by the evening study (T-230) |
| T-224 fault drills | — | **Now** — R1 exit criterion |
| T-229, T-233, T-234 | — | **MERGE → "Session screen"** (Now): accept batches 1–2 live, chart fix, index plan information-only. T-229 batch 3 (Athena dashboard) dropped as written; replaced by R2 |
| T-210, T-226, T-227 | — | **MERGE → "Personal trades acceptance"**: one user check in the next session, plus the alert-noise fix; then DONE |
| T-164, T-183 | — | **Close or reopen on one check**: per-minute snapshot rows and the verified archive for 5 Oct from the study folder |
| T-147, T-083, T-113 | — | **MERGE → "Kite secret hygiene"** (AWAITING USER: one real login, then rotate the secret). Security; do not drop |
| T-202 | — | **CLOSE** — the 5070 Ti took an Update on 5 Oct and verify passed (session report) |
| T-231 phone access | — | **Next**, switched off until R1 exits |
| T-236 outcomes panel | — | **Next** (in the PR, read-only), depends on the evidence-loop ticket |
| T-235 trade analysis (R-080) | — | **Now** — runs locally on the live machine; conclusions only |
| T-225 | — | Shadow part **DONE**; enforce path → **Later**, gated on ≥ 20 sessions and D4–D5 |
| T-211, T-016, T-119, T-199 | — | **Later** (strategy; data- or decision-gated). T-199 only matters when forwarding is considered |
| T-143, T-145, T-191, T-192 | — | **MERGE → "Data source after Kite"**, parked on D1. T-145: write the conclusion once, then remove :4174 (item 32) |
| T-104, T-130, T-121, T-122 | — | **MERGE → one frozen AIAD row** in Later; T-104 closes as done (MIA works with AIAD down — verified) |
| T-018, T-072 | — | **DROP** (cosmetic; superseded by the session-screen work) |
| T-228 operator group | — | Decision D12, then close |
| T-105, T-106 | — | **Not tickets** — morning checklist and session routine |
| T-232 | — | Stays until section 7 is signed |

Result: Now 6, Next 2–4, Later 4 merged rows, 2 dropped, 4 closed, decisions in their own list.

### 5.3 One-screen status (template, filled with 5 Oct values)

```
MARKETMIND STATUS            generated <date time>            release: <tag> on live machine <host>
MODE  SHADOW   forwarding OFF   orders: never   freeze: 20:00 prev day -> 15:45

LAST SESSION 05 Oct                                   target     actual
  service restarts in session                         0          0           OK
  server exceptions                                   0          223         RED
  snapshot minutes recorded                           >=371      not reported RED
  batch jobs done for this session                    8/8        0/8         RED
  ideas labelled by next morning                      >=95%      0/67        RED
  non-idea rows in approval queue                     0          98          RED
  ideas expired before activation                     0          35          RED
  evening report published                            yes        yes (manual)

EVIDENCE   labelled sessions: 0 of 20 needed      Kite subscription: ~20 sessions left
RELEASE    R1 Robust core: 1 of 8 exit criteria green

NOW (max 7)                          owner     state
  Evidence loop: batch + labels      Dev       IN PROGRESS
  Fault drills on live machine       Tester    TODO
  Session screen fixes               Dev       AWAITING USER (next session)
  ...
WAITING FOR YOU (max 5)
  D1 Kite after 4 Nov?  D2 freeze rule?  D4 empty queue acceptable?  ...
```

---

## 6. Roadmap — three releases

### R1 "Robust core" (target: this week and next)

**Scope**
1. Evidence loop: every batch job succeeds for the *same* session or fails loudly with a non-empty-output check;
   minute history, option archive, replay universe, backtest fetch, market events; scoreboard labels ≥ 95 %.
2. Log retention: daily session archive contains the Operations events, the service journal for the day, idea and
   inbox events, snapshots and the study report, with checksums; nothing is pruned before it is archived (D10).
3. Zero unhandled exceptions: Athena response-model errors; missing-file errors become named states.
4. Self-healing proven on the live machine: drills for kill, stop, freeze, WSL reboot, clean launch (T-224);
   AIAD failures isolated from MIA health.
5. Lifecycle correctness: no expiry before activation, every outcome has an entry event, every idea has a NEW
   event; risk-gate verdict stored with the idea.
6. Process tooling: freeze refusal in Update/Repair, morning go/no-go on Session control, deploy log and L1–L11 in
   the evening report, board restructure.
7. Session-screen defects the user named: T-233, T-234, personal-alert noise, expired contracts never shown;
   acceptance of T-229 batches 1–2.

**Exclusions:** any new page; AIAD; data-source selector; strategy, level, stop, target or exit changes; backtest
gate enforce; phone access switched on; Athena dashboard redesign.

**Exit criteria (five consecutive sessions):** L1–L11 at target; drills pass; restore test passes; no deploy in a
freeze window; one release tagged known-good after a clean session.

**Acceptance test the user performs:**
(a) Morning: opens one screen, reads go/no-go in under a minute, no terminal.
(b) After a session: clicks Study, gets the report; picks any minute of any of the five sessions and is shown what
the system saw and decided then (idea events, inbox state, service log) from the archive within ten minutes.
(c) After 15:45 once: stops one service from the terminal and watches it return within 90 seconds; reboots WSL and
everything is back in five minutes without touching anything.
(d) Reads the one-screen status and agrees it matches what he experienced.

### R2 "One application" (starts when R1 exits)

**Scope:** the Orchestrator session screen becomes the home of the app; fixed regions — health/go-no-go strip,
Active trades (personal + entered), Approved-waiting, Idea queue (gated ideas only), Alerts feed, Session outcomes
— with a market strip and one chart drawer opened from a row. Navigation reduced to Session, History (closed
trades, outcomes), Operations (batch, logs, settings). Phone layout of the same screen; phone access switched on.
Frozen pages stay reachable under "More" and get no work.

**Exclusions:** rebuilding Insight, News, Portfolio; AIAD inside the screen; new data sources; any trading-rule
change; a new front-end framework unless the architect decides one screen cannot be done without it.

**Exit criteria:** user completes three sessions without leaving the screen to find a trade (L12); zero layout
shift on updates (rows patched in place, measured by the UI test); readable at 1366×768 and on the phone; every
number shows source and age.

**Acceptance test:** the user trades a normal session with only this screen and the Kite terminal open, and at
15:30 answers three questions from memory of the screen alone: which positions were open, where each stop was,
which ideas were shown and why. A second session on the phone for monitoring only.

### R3 "Evidence-based signals" (cannot start before ≥ 20 labelled sessions)

**Scope:** walk-forward and once-only holdout per family and regime (T-211); backtest gate enforce decision via
T-187; time/session-end exits evaluated (T-222); selection model, timing and exit variants promoted only if they
beat the baseline out of sample after costs; outcomes loop on the screen (which ideas worked, which failed, why);
then — and only then — the question of PAPER mode and notification wording (T-199).

**Exclusions:** option selling; medium-term stock family; any forwarding to Telegram without a separate user
decision; ML beyond the interpretable models already built.

**Exit criteria:** G1–G5 reported on ≥ 20 labelled sessions with an untouched holdout; at least one family ×
regime with positive net expectancy out of sample, or a written conclusion that none exists (that is a valid,
valuable result); every promoted parameter has a promotion report signed by the user.

**Acceptance test:** the user reads one promotion report per family, checks three trades in it against his own
Kite charts, and signs "enforce" or "stay shadow" per family.

### 6.4 The single pull request — what is realistic and safe

The user asked for everything after this review in one PR on `product-review-2026-10`. That is workable **as a
delivery container**, not as "all three releases at once". R3 is impossible now by arithmetic (0 of 20 sessions),
and R2 in full on top of an unstable core repeats 5 Oct. Recommended content, in commit order, each commit
independently revertable:

| # | In the PR (above the cut line) | Why it is safe |
|---|---|---|
| 1 | Evidence loop repair (batch jobs, non-empty-output checks, same-session dating, scoreboard labels) | After-close code; cannot affect a live session |
| 2 | Log retention: archive-before-prune for Operations events and journal; L1–L11 in the evening report | Additive |
| 3 | Zero server exceptions (Athena response models, missing-file states) | Covered by route tests and `verify` |
| 4 | Lifecycle correctness + stored risk-gate verdict (verify what `e5ca6aa` already did, add replay regression on the 5 Oct recording) | Bookkeeping only; no rule values change |
| 5 | Fault-drill script and AIAD isolation from required health | Run after close |
| 6 | Freeze refusal in Update/Repair; morning go/no-go block on Session control | Tooling |
| 7 | Session-screen fixes: T-233 chart size/scroll, T-234 index plan information-only, personal-alert de-duplication (one alert per state change — presentation, thresholds untouched), expired contracts filtered | Small, user-named, testable in replay |
| 8 | Navigation trim: Orchestrator screen as home; frozen pages under "More"; Development page and dead routes removed | Configuration and deletion |
| 9 | T-236 Session outcomes panel, read-only, straight from the scoreboard; shows "not measured yet" when labels are missing | Read-only; depends on #1 |
| 10 | Board restructure and archive | Docs |
| — | **CUT LINE** | |
| 11 | Unified screen rebuild, Athena dashboard merge, phone layout (R2) | Needs R1 exit and a signed wireframe; design document may ship in the PR, code may not |
| 12 | Phone access switched on | New network surface during stabilisation |
| 13 | Time/session-end exits, alert thresholds, lapse-rule values, any `*.yaml` trading value | User decision + evidence (T-187) |
| 14 | Backtest gate enforce; selection/timing/regime promotion; new strategy families | Needs ≥ 20 labelled sessions |
| 15 | Data-source selector work, provider badges, removal of :4174 | Waits for D1 and the T-145 conclusion |
| 16 | Anything in AIAD beyond the crash-loop fix | Frozen |

Conditions on the PR: PMO go on this list signed by the user; architect decides the design of items 1–5 first;
merged and deployed in an evening window with the replay soak; not deployed the evening before a session the user
cannot attend; previous known-good tag kept; the user's acceptance happens item by item in the following
sessions. If items 1–6 are not green, items 7–9 are held back rather than the release slipping into a morning.

What must wait for data, stated plainly: any claim of accuracy, any "better than Liquide", gate enforcement, exit
rules, the selection model and PAPER mode need at least 20 labelled sessions. With about 20 sessions left on the
current Kite subscription and none labelled yet, R3 does not fit before 4 Nov unless the batch is fixed this week
**and** the subscription is extended (D1).

---

## 7. Go / no-go list (PMO recommendation — for the user's signature)

| # | Work item | Ticket(s) | PMO | Reason / condition |
|---|---|---|---|---|
| 1 | Evidence loop: batch 8/8 same session, labels ≥ 95 % | T-216, T-206, T-107 | **GO** — first | Irreplaceable data; about 20 sessions left |
| 2 | Log and evidence retention (archive before prune; journal export) | new, R-077 | **GO** | Direct user mandate; retention period = D10 |
| 3 | Zero unhandled server exceptions | from T-230 finding 5 | **GO** | 223 on the day |
| 4 | Idea lifecycle correctness, stored gate verdicts | T-230 findings 1, 2, 8 | **GO** | Without it outcomes are not trustworthy |
| 5 | Fault drills on the live machine | T-224 | **GO** — after 15:45 only | Self-healing is claimed, not proven |
| 6 | AIAD crash-loop fix and removal from required health | T-230 finding 6 | **GO-WITH-CONDITION** | Fix the loop only; no AIAD features (D13) |
| 7 | Freeze refusal, morning go/no-go, release calendar | new, R-078 | **GO** | Prevents a repeat of 5 Oct; needs D2 |
| 8 | Accept T-229 batches 1–2 in a live session | T-229 | **GO-WITH-CONDITION** | Already deployed without the five design decisions; user confirms D6 retroactively and accepts live, else roll back |
| 9 | Chart size and scroll capture | T-233 | **GO** | User-named, small |
| 10 | Index plan card information-only, contracts named or reason shown | T-234 | **GO-WITH-CONDITION** | Needs D5 (it removes an Approve button) |
| 11 | Personal-trade alert noise: one alert per state change | T-226 follow-up | **GO-WITH-CONDITION** | Presentation only; any threshold change is the user's (D7 family) |
| 12 | Trade analysis of 5 Oct, local, conclusions only | T-235, R-080 | **GO** | Feeds R3; account figures stay off the repo |
| 13 | Session outcomes panel (read-only) | T-236, R-082 | **GO-WITH-CONDITION** | After item 1; must show "not measured" rather than zeros |
| 14 | Navigation trim, remove Development page and dead routes | new, R-081 | **GO-WITH-CONDITION** | Tester confirms routes are dead; architect confirms nothing links to them |
| 15 | Board restructure and archive | T-232 | **GO** | |
| 16 | Kite secret hygiene: confirm on next login, rotate | T-147, T-083, T-113 | **GO** (user action) | Open security item since 4 Oct |
| 17 | Unified one-screen application (code) | R-081, T-229 batch 3 | **NO-GO now; GO for design only** | After R1 exit, on a signed wireframe |
| 18 | Phone access switched on | T-231 | **NO-GO until R1 exits** | Built; keep off |
| 19 | Backtest gate enforce | T-225 batch 3 | **NO-GO** | No labelled sessions; would also empty the queue (D4) |
| 20 | Time / session-end exits | T-222 | **NO-GO to build; GO to decide** | Trading rule: D7, then replay evidence, then T-187 |
| 21 | Selection model, timing, exit variants, regime gate validation | T-211 | **NO-GO** | Data-gated (≥ 20 sessions) |
| 22 | New strategy families (design batch 4) | T-225 | **NO-GO** | Same |
| 23 | Data-source selector phase 2, provider badges | T-192, T-143 | **NO-GO** | No second source decided (D1) |
| 24 | Remove :4174 Insight reference and compare timer | T-145 | **GO-WITH-CONDITION** | After the T-145 conclusion is written and the architect confirms T-148 does not depend on it |
| 25 | Stock contract facts | T-191 | **GO** (accept or reject in one check) | Already built |
| 26 | Sector/market-cap chips; CSS cleanup | T-018, T-072 | **NO-GO (drop)** | No reason tied to the aim |
| 27 | AIAD features: Trade desk, shadow compare, paid escalation, CLI logins | T-104, T-130, T-121, T-122, T-116 | **NO-GO (freeze)** | Advisory, unstable, unused in session |
| 28 | Medium-term stock family; option selling; activation wording | T-016, T-119, T-199 | **NO-GO (Later)** | Out of scope until option buying is validated |
| 29 | Evening study auto-publish from the live machine | T-230 | **GO-WITH-CONDITION** | Architect confirms it can only add `evidence/sessions/…` and cannot deploy; first three runs checked by hand |
| 30 | Stock ideas out of the approval queue (paper record only) | new | **GO-WITH-CONDITION** | Needs D11 |
| 31 | Audit and removal of dead Athena AI-era and portfolio services | new, R-063 | **GO for audit; removal after R1** | Deletion during stabilisation adds risk |

Signature block (to be copied to the board under T-232):
`PMO recommendation dated 5 Oct 2026 — User: accepted / accepted with changes: ______ — date ______`

---

## 8. Decisions only the user can make

| # | Decision | Options | Recommendation | If not decided |
|---|---|---|---|---|
| D1 | Kite Connect after about 4 Nov | (a) renew monthly while R3 is open; (b) let it lapse and switch source; (c) decide in late October | **(a)**, decided now | Evidence stops at about 20 sessions — the bare minimum, with none labelled yet; the live system loses its only data source; selector work stays speculative |
| D2 | Change freeze and release rule (section 3.3) | (a) as proposed: no deploy 20:00 → 15:45, one evening release, rollback first; (b) lighter: freeze 08:30–15:45 only; (c) keep today's rule | **(a)** | The next session can be changed under you again at 08:37 |
| D3 | Single-PR scope and cut line (section 6.4) | (a) accept; (b) move items across the line (say which); (c) insist on everything in one PR | **(a)** | Agents will build R2/R3 code on an unstable core, or stall waiting |
| D4 | The approval queue may be empty until a family is proven (T-225 D1) | (a) accept — monitor + evidence product for now; (b) keep showing unproven ideas labelled UNPROVEN in a separate list; (c) show everything as today | **(b)** in shadow now, **(a)** when enforce is decided | You keep seeing dozens of ideas the system itself believes lose money |
| D5 | Backtest-gate design choices (T-225 D2–D4) | Staged families must pass the gate as ORB-class strategies; no override on HELD ideas; index plan is information-only | Accept all three | T-234 cannot be built; enforce path stays undefined |
| D6 | T-229 rules already built without your decision (design §7 D1–D5): 30-minute actionable window, stock-idea lapse after one session, auto-link window, closed rows linger 60 s, old pending rows marked LAPSED, approved-waiting for F&O only | Confirm, change values, or roll back batch 1–2 | Confirm for one trial session, then adjust | Lapse behaviour in production rests on values nobody approved |
| D7 | Time / session-end exit for intraday setups (`docs/reviews/T-222-time-exits.md`) | A keep as is; B `exit_by` set by Orchestrator from config (e.g. 15:15 options); C horizon-derived in Tracker; D max holding time | **B in principle**, cut-off chosen from replay evidence via T-187 | Intraday outcomes include overnight gaps; daily loss under-counts open losers; accuracy numbers are not comparable with Liquide |
| D8 | F&O ban list download (NSE stalls on the scheduler's User-Agent, T-216) | (a) use NSE's published archive file if the researcher confirms it serves without the block; (b) browser-style User-Agent; (c) manual load each morning as a checklist item | **(a)**, else **(c)**; gate stays fail-closed either way | A missing list silently depends on someone noticing at 07:00 |
| D9 | Independence of review | (a) same-family fresh-context reviewer + release gate + your live acceptance; (b) add a different model family (Codex or other) for safety-list and risk-path changes; (c) you read every safety diff | **(b)** for safety/risk paths, **(a)** otherwise | "Reviewed" keeps meaning "a sibling agent agreed within the hour" |
| D10 | What "keep all the logs" means | (a) compressed session archive kept indefinitely on the live machine + monthly copy to a second disk; working databases keep 14–30 days; (b) keep everything in the live databases; (c) fixed period (e.g. 1 year) | **(a)**, with a disk budget shown on the status screen | Operations events vanish after 14 days and the journal after 30 days or 500 MB |
| D11 | Stock (cash) ideas | (a) paper record only, out of the queue, until F&O is proven; (b) keep in the queue; (c) stop generating | **(a)** | 229 stock rows so far, none approved — pure queue noise |
| D12 | Operator access to runtime data (T-228) | (a) keep `sudo -u mia` / root via the one-click tools; (b) add the operator to group `mia` | **(a)** | Minor; ticket stays open |
| D13 | AIAD freeze | (a) freeze all AIAD work, advisory only, not required for a session; (b) continue in parallel | **(a)** until R1 exits | Capacity keeps leaking into the part with 13 failures and no session use |
| D14 | Success metrics and targets (section 1.3) and who holds the PMO and Architect roles each release | Accept / change values; name the roles on the board | Accept; record role holders per release | No objective exit for R1; "robust" stays a feeling |

Parked, no decision needed now: T-016 medium-term stops, T-119 option selling, T-199 activation wording, T-116
paid-AI questions, T-118 knowledge question set.

---

## 9. Risks in this recommendation

- The freeze slows fixes. Accepted: rollback is the fix during a session.
- An honest queue may look empty and feel like less product. Accepted: it is the truth of the evidence; D4
  option (b) keeps the ideas visible as UNPROVEN.
- Freezing AIAD and portfolio features leaves half the code unmaintained. Mitigation: the architect's audit
  (item 31) decides deletion after R1.
- This review rests on one session and aggregate counts. Metrics L1–L12 will correct it session by session.
- All review roles are the same model family as the builders (D9). The user's acceptance on the live machine is
  the control that matters.
