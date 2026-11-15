# MarketMind: current state (one document, read top to bottom)

<!-- status:start -->
## Status (generated at every commit by `scripts/current_state.py`; do not edit this block)

<!-- status:live:start -->
**Live now** (desired-stack record, `local-data/deploy-smoke/desired.json`):

| Service | Commit | Set | Why |
|---|---|---|---|
| ai | `499daa87` | 14 Nov 18:00 IST | deploy/gate of 499daa87, check passed |
| broker | `499daa87` | 14 Nov 18:00 IST | deploy/gate of 499daa87, check passed |
| collector | `499daa87` | 14 Nov 18:01 IST | deploy collector 499daa87, check passed |
| ideas | `499daa87` | 14 Nov 18:00 IST | deploy/gate of 499daa87, check passed |
| jobs | `499daa87` | 14 Nov 18:00 IST | deploy/gate of 499daa87, check passed |
| market-data | `499daa87` | 14 Nov 18:00 IST | deploy/gate of 499daa87, check passed |
| trades | `499daa87` | 14 Nov 18:00 IST | deploy/gate of 499daa87, check passed |
| web | `499daa87` | 14 Nov 18:00 IST | deploy/gate of 499daa87, check passed |

**Last 5 releases** (`deploy-log.tsv`, newest first):

- 14 Nov 18:01 IST · `499daa87` · collector deployed, check passed · collector at 499daa87; no ticket names this commit
- 14 Nov 18:00 IST · `499daa87` · deployed, check passed · T-3127, T-3250, T-3341, T-3346, T-3354, T-3358, T-3366, T-3367, T-3368, T-3369, T-3370, T-3371, T-3374, T-3375, T-3379, T-3381, T-3382, T-3383, T-3385, T-3388, T-3389, T-3425, T-3428, T-3438, T-3439, T-3442, T-3446, T-3450, T-3461, T-3469, T-3507, T-3565, T-3566, T-3567, T-3568, T-3569, T-3570, T-3571, T-3572, T-3573, T-3574, T-3575, T-3576, T-3577, T-3578, T-3579, T-3580, T-3582, T-3583, T-3584, T-3585, T-3586, T-3587, T-3588, T-3589, T-3592, T-3593, T-3594, T-3595, T-3596, T-3597, T-3599, T-3600, T-3601, T-3602, T-3603, T-3605
- 14 Nov 08:06 IST · `df5c5069` · collector deployed, check passed · collector at df5c5069; no ticket names this commit
- 14 Nov 08:05 IST · `df5c5069` · deployed, check passed · T-3372, T-3475, T-3476, T-3477, T-3483, T-3484, T-3485, T-3488, T-3495, T-3496, T-3500, T-3501, T-3502, T-3503, T-3506, T-3509, T-3512, T-3513, T-3514, T-3515, T-3518, T-3519, T-3520, T-3523, T-3524, T-3525, T-3526, T-3527, T-3528, T-3529, T-3531, T-3534, T-3535, T-3536, T-3537, T-3538, T-3539, T-3540, T-3541, T-3542, T-3543, T-3544, T-3545, T-3546, T-3547, T-3548, T-3549, T-3550, T-3551, T-3552, T-3554, T-3555, T-3556, T-3557, T-3558, T-3560, T-3561
- 13 Nov 23:26 IST · `987fd0c6` · collector deployed, check passed · collector at 987fd0c6; no ticket names this commit
<!-- status:live:end -->

**Open P0/P1 tickets** (119):

- T-3094 P0 (in progress): Deep review of the idea-to-notification system: every limit with source and evidence, past patches, root caus…
- T-3114 P0 (in review): Notification review fixes before a session: a late idea silent after its window's notice, 'Ready' shown on an…
- T-3132 P0 (in review): Independent audit: are cost and spread values and code correct, per primary sources, and has any code softene…
- T-3188 P0 (in review): Data lost in session is always backfilled: from Kite history, or the whole day refetched once connected
- T-3193 P0 (in progress): Review: 20 EMA pullback on stop alerts, every recent run and edge, how to improve prediction and alerts
- T-3299 P0 (in progress): MVP program (owner 11 Nov): incident fixes + lost Desk/Trades info + MVP backlog MM-MVP-001..031 (scenario fr…
- T-3357 P0 (todo): Room today worst case / open risk / day net go unknown when a futures or equity leg is open (daily_budget.leg…
- T-3372 P0 (in review): 7 Dec 2026 session rules: 4 UNVALIDATED rows (close time, F&O close method, two windows); read the NSE implem…
- T-3373 P0 (todo): 2027 NSE holiday list needed before mid-Dec, else every day reads unknown from 1 Jan and alerts stop (T-766)
- T-3414 P0 (in review): One place for every service's logs: a central log store and a Logs page (all services, level, time, search, e…
- T-3419 P0 (in review): Accounts A / B / Both selector on Trades, Performance, Holdings and every money card (remembered, default B m…
- T-3420 P0 (in review): Shadow GTT plan for Account A: after each entry the system computes the GTTs it would place (stop and target…
- T-3421 P0 (in progress): OWNER DECISION record + design: live GTT placement on Account A only (automatic within hard size/loss limits,…
- T-3436 P0 (in progress): Web build fails: edge bundle pulls node:crypto/node:fs via instrumentation.js
- T-3443 P0 (in review): Night rest stopped the whole stack at 07:59 IST on a trading day (13 Nov): rest for session 12 Nov ran when t…
- T-3474 P0 (in review): certify crashed on 60 T-3229 study rows that stored a date span as development
- T-3489 P0 (in review): an options-lane row stays Ready to take on its firing-time facts for up to 30 min; re-check the live price ea…
- T-3560 P0 (in review): Release gate fd98dd2e: five stale tests after tonight's merges (lane OI/volume fixtures, config-context fixtu…
- T-3561 P0 (in review): a failed Kite holdings read with an MCP fallback can overwrite holdings_snapshot.json with an empty list
- T-2642 P1 (todo): Wed 4 Nov night: MarketMind complete system refinement mandate (owner 1 Nov) - findings to work
- T-2646 P1 (in review): Mandate W4: two-layer backtest - Layer A underlying edge (direction, MAE/MFE, hit by horizon, target-before-s…
- T-2755 P1 (todo): Wire approved research-loop candidates into live cards (effective_config in the card builder), owner go-ahead…
- T-2892 P1 (todo): Option bars still fall back to Kite history in session (~520 option history reads 09:30-10:30, historical bus…
- T-3026 P1 (todo): Disk build-up slows the PC (owner 6 Nov: D: 62 GB free): web package cache 53 GB (keyed by work-copy name, ne…
- T-3028 P1 (todo): Data diet (owner 6 Nov): raw ticks / quote tapes / chain snapshots stay 5 trading days in the live stores, ol…
- … and 94 more (Development page)

**Waits on the owner** (9; the Development page's Needs you rule):

- D-38 (todo): Owner: GitHub branch rules for main and develop (PR required, no force push or delete)
- T-3212 (in review): One pre-registered holdout: 15:15 close entry, and volume 3x plus day and week up plus daily EMA 20 pullback
- T-3299 (in progress): MVP program (owner 11 Nov): incident fixes + lost Desk/Trades info + MVP backlog MM-MVP-001..031 (scenario fr…
- T-3301 (in review): Research follow-ups: re-run lane_matrix after replay rebuild (fired_at fix); calibrate slippage ticks from re…
- T-3320 (in review): Re-run on the pinned research split (2024-04-30): oscillators-by-market-type preview, provisional-list study,…
- T-3380 (in progress): 52 web tests regex-match source/CSS instead of behaviour; T-3331 repeated T-3148 without the RECURRING tag
- T-3457 (todo): 13 Nov open: Market data Historical p95 2.9 s (server-chart 29 reads p95 3.4 s, signal-engine p95 1.0 s) afte…
- T-3524 (in review): deeper F&O membership history so research grades can use the dated list (follow-up T-3500)
- T-3533 (todo): can the ai container reach 127.0.0.1:4000 through its Windows-host route (would arrive like the PC and be own…

**In-session checks pending** (24; open tickets whose notes say Monday or in session):

- T-1350 (in review): Pending idea whose premium closes at/below its stop before entry stays alive and can re-arm (DRREDDY, PNBHOUS…
- T-1830 (todo): Switch on MIA_KITE_GATEWAY_READS after a full-session shadow comparison; delete the direct reads and kite_gat…
- T-2155 (in review): R values use 2 decimals everywhere: Evening recap 'Biggest mover KPITTECH · 2.328 R' (one R formatter)
- T-2273 (in review): [perf] api market-data /api/market/historical/{instrument_token}/{interval} over budget
- T-2347 (in review): Strategy research 30 Oct (P2): 40-session paper trial of STAGED_BREAKDOWN PE with the managed exit + a 10% co…
- T-2642 (todo): Wed 4 Nov night: MarketMind complete system refinement mandate (owner 1 Nov) - findings to work
- T-2891 (todo): Past-session Day Review read takes 4.9 s in session (GET /api/ideas/day-review?session=2026-11-04, budget 500…
- T-2930 (todo): Desk (/orchestrator) page settles 4.0 s p95 on 5 Nov (38 views; desk/watch read 1.4-2.2 s) - acceptance: 15:3…
- T-3103 (in review): Alert filter lab: test any setup against recorded alerts; first 9/20 EMA cross on 15 min, large volume, price…
- T-3132 (in review): Independent audit: are cost and spread values and code correct, per primary sources, and has any code softene…
- T-3188 (in review): Data lost in session is always backfilled: from Kite history, or the whole day refetched once connected
- T-3204 (in review): Hold sector membership and per-stock futures OI, for the pullback read and alerts
- T-3386 (in review): [perf] api broker /zerodha/candles/history over budget
- T-3399 (in review): [perf] api broker /zerodha/holdings over budget
- T-3420 (in review): Shadow GTT plan for Account A: after each entry the system computes the GTTs it would place (stop and target…
- T-3426 (in review): Priority lane: alerts from strategies and rules that are switched on AND have a backtest edge go first (Desk…
- T-3509 (in review): morning readiness view: process / dependencies / Kite auth / data / warm / market-ready, not one healthy flag
- T-3519 (in review): System page shows each startup warm read (status, attempts, last error, retrying / gave up)
- T-3586 (in review): Check Monday's capture coverage: do futures get any slot at 8,700, and rotate inside the session?
- T-3600 (in review): Trades waits 15 min to re-read positions after a start-up ConnectError; tick stream backs off to 300 s
- T-3604 (in review): Option research rows: option-buyer costs (not a futures round trip); forward option_cost_pct counts theta twi…
- T-3614 (in review): Delete broker recommendation and signal-feedback reads of the dead ticker alert table
- T-3616 (in review): test_t2901_intraday_backtest_rows::test_a_recent_only fails on develop; ideas test_backtest pacer test flaky…
- T-568 (in review): Reduce equity-scan latency with a measured fast lane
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
