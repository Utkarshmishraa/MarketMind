# MarketMind: current state (one document, read top to bottom)

<!-- status:start -->
## Status (generated at every commit by `scripts/current_state.py`; do not edit this block)

<!-- status:live:start -->
**Live now** (desired-stack record, `local-data/deploy-smoke/desired.json`):

| Service | Commit | Set | Why |
|---|---|---|---|
| ai | `c30f936d` | 1 Nov 14:38 IST | deploy/gate of c30f936d, check passed |
| broker | `c30f936d` | 1 Nov 14:38 IST | deploy/gate of c30f936d, check passed |
| collector | `c30f936d` | 1 Nov 14:39 IST | deploy collector c30f936d, check passed |
| ideas | `c30f936d` | 1 Nov 14:38 IST | deploy/gate of c30f936d, check passed |
| jobs | `c30f936d` | 1 Nov 14:38 IST | deploy/gate of c30f936d, check passed |
| market-data | `c30f936d` | 1 Nov 14:38 IST | deploy/gate of c30f936d, check passed |
| trades | `a362c9ad` | 2 Nov 10:41 IST | hotfix of a362c9ad, check passed |
| web | `c30f936d` | 1 Nov 14:38 IST | deploy/gate of c30f936d, check passed |

**Last 5 releases** (`deploy-log.tsv`, newest first):

- 2 Nov 10:41 IST · `a362c9ad` · hotfix: trades, check passed · trades at a362c9ad; no ticket names this commit
- 1 Nov 14:39 IST · `c30f936d` · collector deployed, check passed · collector at c30f936d; no ticket names this commit
- 1 Nov 14:38 IST · `c30f936d` · deployed, check passed · T-1067, T-1082, T-1161, T-1192, T-1250, T-1257, T-1832, T-2040, T-2345, T-2351, T-2384, T-2425, T-2434, T-2454, T-2457, T-2458, T-2543, T-2555, T-2558, T-2560, T-2561, T-2567, T-2568, T-2569, T-2570, T-2571, T-2572, T-2579, T-2585, T-2591, T-2592, T-2594, T-2595, T-2596, T-2601, T-2603, T-2604, T-2605, T-2606, T-2607, T-2609, T-2610, T-2611, T-2612, T-2613, T-2614, T-2615, T-2616, T-2617, T-2618, T-2619, T-2620, T-2621, T-2622, T-2623, T-2624, T-2625, T-2626, T-2628, T-2629, T-2631, T-2632, T-2635, T-2636, T-2637, T-2638, T-2663, T-2664, T-586, T-880
- 1 Nov 11:38 IST · `edd7df65` · deployed, check passed · T-1006, T-1035, T-1153, T-1160, T-1193, T-1245, T-1263, T-1392, T-1432, T-1449, T-1465, T-1525, T-1529, T-1532, T-1548, T-1558, T-1579, T-1583, T-1584, T-1589, T-1597, T-1615, T-1628, T-1629, T-1643, T-1668, T-1708, T-1720, T-1735, T-1743, T-1748, T-1763, T-1777, T-1780, T-1813, T-1816, T-1819, T-1828, T-1836, T-1839, T-1858, T-1898, T-1905, T-1916, T-1923, T-1930, T-1986, T-2071, T-2102, T-2103, T-2126, T-2135, T-2144, T-2150, T-2218, T-2221, T-2229, T-2234, T-2235, T-2244, T-2259, T-2262, T-2272, T-2290, T-2295, T-2310, T-2311, T-2312, T-2314, T-2327, T-2335, T-2339, T-2344, T-2346, T-2349, T-2354, T-2356, T-2360, T-2377, T-2387, T-2389, T-2415, T-2431, T-2432, T-2433, T-2441, T-2445, T-2452, T-2460, T-2472, T-2492, T-2495, T-2496, T-2523, T-2535, T-2546, T-2548, T-2550, T-2552, T-2588, T-2593, T-2598, T-2599, T-2602, T-2608, T-942
- 1 Nov 11:02 IST · `d560e6eb` · deployed, check passed · T-2315, T-2590
<!-- status:live:end -->

**Open P0/P1 tickets** (75):

- T-1514 P0 (in review): Code review 23 Oct: dead price feed never marked stale; old held tick can hide a stop (HIGH x2) + 10 more
- T-2031 P0 (in review): A re-entered leg of the same contract gets levels from a stale anchor entry (NIFTY 22700PE leg 4: bought 79.2…
- T-2494 P0 (in review): Market-data ingestion audit and fixes: data loss, duplicates, gaps, timestamps, races, blocking, retries, rec…
- T-2663 P0 (in review): False STOP_HIT the moment a personal trade opens: NTPC26NOV322.5CE 'Stop hit 09:17' while premium 7.20 > stop…
- T-1121 P1 (in review): a MarketMind page leaks memory in Chrome: one tab grew to 14.9 GB over a trading day (RAM 29.3/31.4 GB, the w…
- T-1429 P1 (in review): 5-minute option ideas fall behind through the day (slow pass can't reach all candidates)
- T-1581 P1 (blocked): Bug: stock ideas are backtested over 2 sessions though they hold up to 10 (Flash) and 63 (Short Term)
- T-1600 P1 (in review): A silently stalled contract tick stream delays stop alerts up to ~30 s
- T-1610 P1 (in review): Intraday option family: pick the contract by sessions to expiry and exit same day in expiry week (52 of 55 ca…
- T-1613 P1 (in review): Special-session reader: Muhurat Sun 8 Nov 2026 (cited in session_schedule.yaml) must open the app's session,…
- T-1642 P1 (in review): Muhurat MIS square-off times from a cited Zerodha source (broker_rules.yaml)
- T-1652 P1 (in review): Special sessions: watchdog in_freeze/ai_warm_decision, Insight expiry holiday shift and session-page MIS disp…
- T-1911 P1 (in review): Trailed stop hit gets no plan-exit-overdue alert and no PLAN_STOP close kind (monitor._PLAN_END_KIND lacks TR…
- T-1928 P1 (in review): Slow pages 25 Oct: Backtest 7.9 s, Dev board 6.1 s, System 5.3 s, Desk 5.1 s to finish (budget 3 s) while eac…
- T-1950 P1 (in review): Index option contract facts stay CONTRACT_FACTS_EARLY all session: market-data keeps the 06:50 Kite instrumen…
- T-1976 P1 (in review): Kite historical calls pinned at the limiter target all session (150/min, ~59 s waited per minute), driven by…
- T-2037 P1 (in review): Alerts: auto-clear on position close, snooze, dismiss and quiet-until-new
- T-2067 P1 (in review): Live signals: a mid-session restart replays the day's spool ON the event loop (26 Oct: 1.16 M ticks 8 s at 10…
- T-2086 P1 (in review): Page scroll: body overflow hidden; the Desk only scrolls inside Desk_lists (803 of 1677 px) - blocked page sc…
- T-2098 P1 (in review): After-close chain: backtest_tail DEFERRED every night (16:00 start < 16:05 day-bars-final) and never re-runs…
- T-2127 P1 (in review): Approve route still accepts a written-reason approval for a WATCH row when called directly; it must refuse an…
- T-2132 P1 (in review): Service alerts: tier stays INFO (Dashboard critical count and tab counter miss them); decisions cannot alert…
- T-2139 P1 (in review): After T-2050: the Tracker's STOP_HIT / TRAILING_STOP_HIT price alert still fires on MIA's trailed stop, not t…
- T-2158 P1 (in review): A Tracker read after midnight IST drops the last session's fills: every open leg's P&L unknown until the next…
- T-2178 P1 (in review): Owner's OnePlus Open (698 x 616 CSS px, dpr 3.25) gets the one-column phone layout and feels bloated: phone r…
- … and 50 more (Development page)

**Waits on the owner** (2; the Development page's Needs you rule):

- T-2075 (in review): Phone: Desk Watching keeps price and state readable
- T-1547 (in review): Verify by hand in a browser: market-rule sources the automated fetch could not read (BSE notices, SEBI PDF, C…

**In-session checks pending** (148; open tickets whose notes say Monday or in session):

- T-1002 (in review): A background loop that fails continuously raises one clear incident, and warnings show the error type
- T-1005 (in review): One alert per trade: merge idea and own-position alerts for the same instrument
- T-1039 (in review): AT-5: A lesson entry can be written
- T-1062 (in review): Option alerts open Insight Price vs OI at the alert's day, strike and minute (cursor on the alert time), from…
- T-1111 (in review): After a Kite WebSocket drop the signal engine refills the gap one symbol every ~6 s (219 symbols, ~20 min), s…
- T-1121 (in review): a MarketMind page leaks memory in Chrome: one tab grew to 14.9 GB over a trading day (RAM 29.3/31.4 GB, the w…
- T-1123 (in review): Charts: draw the session's main trend lines from bigger swings next to the short-term lines
- T-1174 (in review): Architecture: a dropped tick (queue overflow) raises a gap event and the existing refill
- T-1176 (in review): Architecture: one candle owner (Orchestrator reads engine bars + one Insight history endpoint)
- T-1261 (in review): Alerts button opens the Desk on the alerted card (scroll + flash; 'No active alerts' when none)
- T-1292 (in review): AI assistant on a Desk card contradicts the card: called a BUY PE 'a long-side idea' and said 'data is live,…
- T-1314 (in review): Live feed: core index/stock subscriptions pinned, watch cap from config (Kite 3000/connection), Desk contract…
- T-1317 (in review): live-signals /bars claims gap-free coverage for a series that stopped (NIFTY 50 after 11:21): bar_source trus…
- T-1344 (in review): Quote tape: record depth and keep quoting THIN contracts until each idea's exit
- T-1350 (in review): Pending idea whose premium closes at/below its stop before entry stays alive and can re-arm (DRREDDY, PNBHOUS…
- T-1355 (in review): AI explain sends 'time since entry' for an idea that was never entered (DRREDDY: WATCHLIST time 12:16)
- T-1362 (in review): Web alert shell: delete the dead watch_only handling (T-1334/T-1301 follow-up)
- T-1392 (in review): Test a day 7/8: runner via jobs spool + read-only TEST API + Desk Review 'Test a day' section and Desk TEST t…
- T-1474 (in review): Every page shows information by relevance and urgency (one urgency scale across the app)
- T-1487 (in review): One in-session deploy lane: Run-Docker -Service refuses in market hours unless called by mm hotfix
- T-1490 (in review): Health shows a failing ideas pass (DEGRADED after N failed passes or 3 min without a pass)
- T-1491 (in review): Stable staged event ids keyed by idea + stage + bar time, not list position
- T-1514 (in review): Code review 23 Oct: dead price feed never marked stale; old held tick can hide a stop (HIGH x2) + 10 more
- T-1519 (in review): System: a failing service shows what to do and a safe Restart button
- T-1552 (in review): Stage 3: lease idea/position option contracts into the stream so their minute bars come from the engine
- … and 123 more (Development page)
<!-- status:end -->

Last checked 29 Oct 2026 against develop `667dc2f3`. Commands and runtime procedures are in
[docs/COMMANDS.md](COMMANDS.md) and [docs/OPERATIONS.md](OPERATIONS.md); the system's shape is in
[docs/ARCHITECTURE.md](ARCHITECTURE.md). **The single read-through document** (owner, 21 Oct: "don't create many
documentation files, try to keep all details together so one can read through for entire details"). Session notes and
hand-offs go into this file. Ticket detail lives only in the task database (`python scripts/tasks.py list|show`, or the
Development page); this file never copies ticket rows.

Contents:
1. Where things stand (29 Oct)
2. What runs today
3. What changed on 26-29 Oct (live since the 29-30 Oct releases)
4. Open problems
5. Design: services on demand
6. How progress is tracked
7. Rules
8. Where everything else is
9. Old docs that are wrong
10. History: Windows memory (22 Oct)

---

## 1. Where things stand (29 Oct)

| Item | State |
|---|---|
| Live build | `0b38e0b99` (30 Oct 01:00: Charts redesign + OI, option context, Backtest page, Desk plan strip); collector `480efe80b` (29 Oct 21:46, its own project) |
| `main` | `23159b8a` (PR #101) |
| `develop` | `667dc2f3`, pushed, 141 commits ahead of `main`; no develop -> main PR open yet |
| Next release | one full gate on the develop SHA, deploy, live checks, then the develop -> main PR for the owner |
| Next big piece | T-2123: collectors untouchable by deploys (own compose project and image, deploy only off-market) and releases in minutes (change-impact tests, nightly full suite, HTTP health smoke) |

Section 3 is **live** since the 29-30 Oct releases (PRs #105-#108).

---

## 2. What runs today

- **Machine:** the PC `utkarsh-1`, Docker Desktop (WSL2 backend). Live data in Docker named volumes
  (`deploy/docker/data-volumes.json`); secrets, the Kite env file, morning check and watchdog files under
  `D:\MarketMind\local-data\docker`.
- **Address:** only the web app is published: `http://127.0.0.1:4000` locally, and the Tailscale HTTPS address for
  private remote use (`docs/OPERATIONS.md` section 11). The local copy is `localhost:3000` (`mm dev up`, no Kite login).
- **Services (8 containers, `deploy/docker/services.json`):**

  | Container | Job |
  |---|---|
  | web | every page; the only door in |
  | server | Kite login and account reads, news (rollback writer), charts |
  | decisions | ideas, risk and alert gates, inbox, Desk verdict and alerts |
  | trades | your real positions and fills, day net |
  | market-data | the one Kite REST owner: quotes, option chains, OI, history; the minute Recorder (T-2105) |
  | live-signals | the one Kite WebSocket: ticks, bars, signals (observe-only) |
  | jobs | `batches.yaml` loop: after-close chain, nightly history, backtests, archives |
  | ai | AIAD backend: news writer, knowledge, AI answers (always on this PC) |

  Ollama (local Qwen) runs on Windows, outside Docker; it unloads its model at the market-window end.
- **Day cycle:** `scripts/mm.ps1 start` in the morning (last good release, health, readiness, waits for the Kite
  login); the after-close chain from 16:00; `scripts/mm.ps1 rest` stops the stack and local AI for the night (the
  watchdog runs it once the chain is done).
- **Release:** full gate on the exact commit (`scripts/mm.ps1 gate`), deploy with `scripts/mm.ps1 deploy <sha>` (smoke,
  automatic rollback), live check, push develop, develop -> main PR that the owner merges. Market hours: only
  `scripts/mm.ps1 hotfix <sha> <service>`. Every command is in `docs/COMMANDS.md`.

---

## 3. What changed on 26-29 Oct (live since the 29-30 Oct releases)

**Desk and alerts**
- **Take or watch is decided on the server.** Each idea gets `desk_action` TAKE only when every check passes (backtest,
  time window, liquidity, risk gate, entry triggered on the right side); everything else is WATCH with one plain
  reason and its paper result. Desk lanes: My trades, Ready to take (with Why take, risk for 1 lot, Ready since),
  Watch only ("do not trade" and the reason, no Approve), Finished. The sound plays once, only for Ready to take.
- **Service down is a critical alert.** The watchdog turns each service problem into one CRITICAL alert with sound and
  a Restart button (never for the collector in session), cleared when the service is healthy again.
- **One day net** on Dashboard, Trades and Desk: realised today + open P&L at the shown price - charges paid today, with
  source, as-of and LIVE / STALE / MARKET_CLOSED. Root cause of the wrong figure: only closed legs were summed.
- **Expiry-aware exits.** The 15:15 exit is for intraday plans only; a carried option shows expiry, sessions left,
  holding cost per lot per day and gap risk. Profit steps per lot (+Rs 1,000 / +Rs 2,500).
- **Data collection card** on System > Health: per dataset the sessions held, gaps in the last 20 sessions, today's
  ticks and why some were rejected, and a plain verdict.

**Speed**
- Decisions reads 3-4x faster: card facts cached per underlying, a held option chain served instead of waited for,
  ATM signals built once per input change, the recorder reads a light inbox view. Desk first build 1,723 -> 179 ms.
- `/monitor` sends market-wide facts (VIX, limits, events, stamps) once per body instead of on every card: default body
  457.7 -> 437.5 KB, Desk 398.9 -> 377.2 KB.
- Kite limiter priority lanes: urgent capture repair and open-position quotes go before bulk candle refreshes; every
  Kite-backed read is recorded (caller, cache outcome, queue wait, data age).
- Index audit: indexes where hot queries scanned, and scanning queries rewritten (snapshot day reads, inbox counts, ack
  list, tracker filters with migrations 4 and 5, journal idea id).
- Live streams are no longer timed as slow reads.

**Removed (owner 28 Oct)**
- The SHADOW / PAPER / ALERT trading mode (a label only), the NIFTY ALERT release gates, the 15-minute opening block,
  the stock-options block, the owner's own-rules feature, unread blocks and never-set kill switches. The screen now
  says "Decision support only: MarketMind never places orders."

**Operations**
- After-close chain: the 16:05 step waits inside the chain; the chain is done only when nothing waits; one line
  "Machine can close at ~HH:MM IST"; the night rest runs only after every critical job succeeded (otherwise one plain
  reason and the stack stays up); a refused backtest run is a real failure.
- `mm start` finds Ollama where it is installed and never stops the trading stack over a missing local AI.
- Test fixtures no longer expire with the calendar (contracts moved to 2099-12-31).
- Codex phone UI round (PR #102 merged into develop): phone shell, drawers, Desk lanes on the phone.

---

## 4. Open problems

- **Collector not protected from deploys** (T-2123, T-2105): live-signals shares the app's compose project and the
  minute Recorder runs inside market-data, so a market-data hotfix or restart interrupts recording.
- **Live-signals restart mid-session** replays the day's tick spool on the event loop: 8-27 s of stalled ticks
  (T-2067).
- **Dropped ticks leave no gap event** (T-1174, in review) and **four candle builders** (T-1176, in review, owner).
- **Backtest verdicts:** every verdict in the 26-28 Oct funnel review was HOLD, about 300 from data faults
  (`docs/reviews/`, idea blocking funnel).
- Long-standing items are on the board: `python scripts/tasks.py list`.

**Open work whose report was retired in the docs consolidation (T-2529, 31 Oct).** One line each; the full report is
in git history (`git show 543472879:<path>`, `docs/PROCESS.md` section 10):
- 31 Oct full-system audit progress (T-2493..T-2498, T-2442, T-2490..T-2492): `543472879:docs/reviews/2026-10-31-progress.md`.
- Strategy research, 30 and 31 Oct (managed exit T-2421, holdout T-2349, new strategies):
  `543472879:docs/reviews/2026-10-30-strategy-research.md`, `543472879:docs/reviews/2026-10-31-strategy-research.md`.
- AI library (RAG) quality and speed, T-2493 (the guard `tests/ops/architecture/test_t2493_rag_never_decides.py` and
  the eval `ai/tests/test_t2493_library_eval.py` hold the rules): `543472879:docs/reviews/2026-10-31-rag-research.md`,
  `543472879:ai/docs/evaluation/T-2493-library-eval.md`.
- App and AI review, reliability review (30 Oct): `543472879:docs/reviews/2026-10-30-app-and-ai-review.md`,
  `543472879:docs/reviews/2026-10-30-reliability-review.md`.
- Idea blocking funnel (28 Oct, every verdict HOLD) and flags trim: `543472879:docs/reviews/2026-10-28-idea-blocking-funnel.md`,
  `543472879:docs/reviews/2026-10-28-flags-trim-audit.md`; UI rethink behind T-2507: `543472879:docs/reviews/2026-10-28-ui-rethink.md`.
- 26 Oct architecture review (Option C: protected collector project plus the hardened Python app; T-2123 built it):
  `543472879:docs/reviews/2026-10-26-architecture-review.md`; the 26 Oct option studies (R-113, T-2038):
  `docs/research/2026-10-26-*.md`.
- One market-data owner stage 3 (built behind switches, not switched; `docs/ARCHITECTURE.md` section 11):
  `543472879:docs/architecture/market-data-owner.md`, `543472879:docs/architecture/market-data-calls.md`.
- Cloud transformation (Oracle move paused until 15 Nov 2026, owner 17 Oct): `543472879:docs/transformation/README.md` and its
  ledger, data-rights, storage, security and strategy-lab notes.
- Owner choices listed as still needed on 5 Oct (status unclear; check the board before asking): T-016 medium-term
  stock family stop and holding period, T-198 when the risk gate routes only PASS ideas, T-199 activation-card wording,
  T-118 / T-116 AI knowledge questions and paid-AI escalation: `543472879:docs/LIQUIDE_PLAN.md`.
- Selection model (T-184): a research pipeline proven on 6 replay sessions, not validated and not in use:
  `543472879:docs/SELECTION_MODEL.md`.
- Owner KT handover (KT-1..5, T-2302..T-2306): the tour, local-development and operator runbook were folded into
  `README.md`, `docs/OPERATIONS.md` (sections 3, 7a, 11) and `docs/PROCESS.md` section 11 (`docs/kt/*.md`).

---

## 5. Design: services on demand

- **Tier 1** (web, server, decisions, trades, market-data, live-signals, jobs): always on while the stack runs, each
  with a memory and CPU limit and a health check; the watchdog restarts an unhealthy one and raises one critical alert.
- **Night:** after the after-close chain is done and its critical jobs succeeded, `mm rest` stops the stack; `mm start`
  brings it back in the morning. Anything a trade decision depends on is never "on demand" in market hours; losing it
  fails closed with a visible alert.
- **Tier 3:** ai (`mm ai on|off|status`, compose profile). On this PC `ai-mode always` (it writes the news); elsewhere
  on demand. When it is off every AI panel says "AI is off: start it on System"; no decision waits on it.
- **Planned (T-2123):** the collectors in their own compose project and image, deployed only off-market.

---

## 6. How progress is tracked

1. **During a session:** the task list the app pins under Claude's latest message.
2. **Across sessions:** the Development page and `python scripts/tasks.py list` (TODO, IN PROGRESS, IN REVIEW with the
   commit, DONE with live evidence).
3. **This file:** section 1 is updated at the end of every session.

---

## 7. Rules (full reasons in `docs/DECISIONS.md` and `CLAUDE.md`)

- **Trading safety:** MarketMind never places, changes or cancels a broker order. AI never approves, sizes or executes a
  trade.
- **Secrets:** they stay on the machine. Never read, print, log or commit them.
- **Safe defaults:** no order code and a read-only Kite allowlist; approval checks every alert's quality first; a
  strategy family goes live only when certified and approved by the owner (the SHADOW trading mode is deleted, T-2122).
  Personal limits advise and never block.
- **Honest data:** demo and replay data are always labelled.
- **Change freeze:** 08:15-15:45 IST on trading days. No heavy runs in market hours.
- **Releases:** the full gate runs on the exact commit before any deploy. PRs go develop -> main, and the owner merges.
  Never `--no-verify`.
- **Architecture docs:** a change to the compose file, `services.json`, `data-volumes.json`, `owners.yaml` or a store's
  schema updates `docs/ARCHITECTURE.md` in the same branch (T-2104).
- **Tooling:** analyse before adding any tool, connector or setting, even when asked.
- **Dev machine:** it never logs in to Kite.
- **Deferred, do not start without the owner:** signal-engine forwarding; device approval with pairing codes and HTTPS
  for remote write access; paid data vendors or paid tunnels; a personal model trained on the owner's trades.

---

## 8. Where everything else is

| Need | File |
|---|---|
| Every command | `docs/COMMANDS.md` |
| Tickets | `python scripts/tasks.py`; the Development page; `docs/BOARD.md` (generated) |
| How the system is built | `docs/ARCHITECTURE.md`; generated diagrams in `docs/architecture/diagrams/` |
| Target architecture | `docs/architecture/target-2026-10/` (the owner's specification and diagram index) |
| Interfaces (events, health, slow list, personal trades, backtest) | `docs/ARCHITECTURE.md` section 11 |
| Decisions and their reasons | `docs/DECISIONS.md` |
| Docker runtime, remote access, session day | `docs/OPERATIONS.md` (sections 6, 7a, 11) |
| Day-to-day operations | `docs/OPERATIONS.md` |
| Moving machines, machine baseline | `docs/MIGRATION_CHECKLIST.md` |
| Which md files may exist | `docs/PROCESS.md` section 10 |

Older hand-off blocks (7-24 Oct) are in git history (`git log -p docs/CURRENT_STATE.md`).

---

## 9. Old docs that are wrong (do not trust the older doc)

| Doc | Says | Reality |
|---|---|---|
| Old notes, runbooks of 6-9 Oct | WSL/systemd stack, `marketmind update`, `Launch-MarketMind.cmd`, port 3000 (the live app) | Docker Desktop, `scripts/mm.ps1`, live port 4000 (3000 is the local copy since T-1603) |
| Anything naming the trading mode SHADOW / PAPER / ALERT | a mode switch | deleted 28 Oct (T-2122); decision support only |

---

## 10. History: Windows memory (22 Oct)

Measured read-only on 22 Oct 04:13 IST (spec `docs/architecture/target-2026-10/MASTER-SPEC.md` section 14): of 31.4 GB,
~24.2 GB in use; the Docker VM held 11.3 GB while Linux inside reported 6 GB free, so freed VM memory was not returned
to Windows (`autoMemoryReclaim=gradual`, same as 19 Oct, T-1083). Containers used ~2.4 GB, Ollama had no model loaded
(T-1169 works). Candidates: builds only off-market, an off-market clean start, `memory=10GB` and
`autoMemoryReclaim=dropCache` (T-1260). Full table in git history.
