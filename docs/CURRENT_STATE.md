# MarketMind: current state (one document, read top to bottom)

<!-- status:start -->
## Status (generated at every commit by `scripts/current_state.py`; do not edit this block)

<!-- status:live:start -->
**Live now** (desired-stack record, `local-data/deploy-smoke/desired.json`):

| Service | Commit | Set | Why |
|---|---|---|---|
| ai | `5932a9ea` | 6 Nov 03:30 IST | deploy/gate of 5932a9ea, check passed |
| broker | `5932a9ea` | 6 Nov 03:30 IST | deploy/gate of 5932a9ea, check passed |
| collector | `27c31858` | 5 Nov 01:18 IST | deploy collector 27c31858, check passed |
| ideas | `5932a9ea` | 6 Nov 03:30 IST | deploy/gate of 5932a9ea, check passed |
| jobs | `5932a9ea` | 6 Nov 03:30 IST | deploy/gate of 5932a9ea, check passed |
| market-data | `5932a9ea` | 6 Nov 03:30 IST | deploy/gate of 5932a9ea, check passed |
| trades | `5932a9ea` | 6 Nov 03:30 IST | deploy/gate of 5932a9ea, check passed |
| web | `5932a9ea` | 6 Nov 03:30 IST | deploy/gate of 5932a9ea, check passed |

**Last 5 releases** (`deploy-log.tsv`, newest first):

- 6 Nov 03:30 IST · `5932a9ea` · deployed, check passed · T-2307, T-2350, T-2527, T-2634, T-2643, T-2644, T-2647, T-2648, T-2675, T-2678, T-2680, T-2683, T-2691, T-2695, T-2696, T-2738, T-2740, T-2752, T-2758, T-2760, T-2761, T-2769, T-2774, T-2778, T-2781, T-2782, T-2786, T-2793, T-2796, T-2801, T-2807, T-2808, T-2810, T-2811, T-2816, T-2818, T-2819, T-2823, T-2826, T-2827, T-2839, T-2840, T-2842, T-2843, T-2849, T-2850, T-2851, T-2852, T-2853, T-2856, T-2857, T-2858, T-2859, T-2862, T-2863, T-2864, T-2867, T-2868, T-2872, T-2874, T-2875, T-2880, T-2881, T-2882, T-2884, T-2887, T-2889, T-2890, T-2891, T-2893, T-2898, T-2903, T-2905, T-2906, T-2914, T-2915, T-2916, T-2917, T-2918, T-2924, T-2925, T-2926, T-2930, T-2932, T-2937, T-2939, T-2940, T-2941, T-2942, T-2951, T-2956, T-2957, T-2958, T-2959, T-2960, T-2961, T-2963, T-2964, T-2965, T-2966, T-2967, T-2968, T-2970, T-2974, T-2975, T-2976, T-2977, T-2978, T-2982, T-2983, T-2984, T-2985, T-2990, T-2995, T-2996, T-2997, T-2998, T-3003, T-3007, T-3008
- 5 Nov 17:52 IST · `082d0dcb` · deployed, check passed · T-2679, T-2854, T-2855, T-2860, T-2861, T-2865, T-2866, T-2869, T-2870, T-2871, T-2886, T-2892, T-2907, T-2909, T-2910, T-2911, T-2912, T-2920, T-2923, T-2927, T-2928, T-2929, T-2944, T-2945, T-2946, T-2948, T-2952, T-2953, T-2954, T-2955
- 5 Nov 15:49 IST · `8ead4567` · deployed, check passed · T-2767, T-2792, T-2813, T-2822, T-2844, T-2846, T-2847, T-2877, T-2878, T-2883, T-2897, T-2901, T-2913, T-2919, T-2921, T-2922
- 5 Nov 08:05 IST · `c0e9804d` · deployed (market-data), check passed · T-2136, T-2814
- 5 Nov 07:55 IST · `398c5ad6` · deployed (web), check passed · web at 398c5ad6; no ticket names this commit
<!-- status:live:end -->

**Open P0/P1 tickets** (58):

- T-2897 P0 (in review): After an add a held leg shows three different risk figures (NIFTY26NOV24500CE 5 Nov 11:03: risk_at_stop Rs 11…
- T-1581 P1 (blocked): Bug: stock ideas are backtested over 2 sessions though they hold up to 10 (Flash) and 63 (Short Term)
- T-1613 P1 (in review): Special-session reader: Muhurat Sun 8 Nov 2026 (cited in session_schedule.yaml) must open the app's session,…
- T-1642 P1 (in review): Muhurat MIS square-off times from a cited Zerodha source (broker_rules.yaml)
- T-1652 P1 (in review): Special sessions: watchdog in_freeze/ai_warm_decision, Insight expiry holiday shift and session-page MIS disp…
- T-1911 P1 (in review): Trailed stop hit gets no plan-exit-overdue alert and no PLAN_STOP close kind (monitor._PLAN_END_KIND lacks TR…
- T-2067 P1 (in review): Live signals: a mid-session restart replays the day's spool ON the event loop (26 Oct: 1.16 M ticks 8 s at 10…
- T-2127 P1 (in review): Approve route still accepts a written-reason approval for a WATCH row when called directly; it must refuse an…
- T-2139 P1 (in review): After T-2050: the Tracker's STOP_HIT / TRAILING_STOP_HIT price alert still fires on MIA's trailed stop, not t…
- T-2302 P1 (blocked): KT-1 Handover (owner 29 Oct, end-of-project task): the owner runs MarketMind independently - one guided walkt…
- T-2307 P1 (in review): Playwright to a small browser-only set (owner approved 29 Oct): ~30-40 specs for real-browser behaviour, the…
- T-2404 P1 (in review): Target-reached alert arrived 20 min late: POWERGRID 265CE 'T1 reached' shown at 11:02 marked 'LATE: the event…
- T-2419 P1 (in review): Selecting a card far down the Desk (or Charts) list jumps the page to the top and loses the list position
- T-2450 P1 (in review): Redesign 7/7 (order 1): Ask MarketMind - a chat page under /ai: ask about a share, index, option or the marke…
- T-2451 P1 (in review): AI faster and steadier: answers dropped at 120 s vs 150 s, AI label on fixed-sentence text, model unloads aft…
- T-2642 P1 (todo): Wed 4 Nov night: MarketMind complete system refinement mandate (owner 1 Nov) - findings to work
- T-2643 P1 (in review): Mandate W1: verify repo state + service responsibility audit (owners, state/DB owners, CPU/memory, interferen…
- T-2644 P1 (in review): Mandate W2: market-data correctness trace Kite -> ticks -> candles -> indicators -> signals -> ideas; re-veri…
- T-2645 P1 (in review): Mandate W3: backtest coverage report (symbol x dataset x interval: first/last, sessions, gaps, duplicates, ad…
- T-2646 P1 (todo): Mandate W4: two-layer backtest - Layer A underlying edge (direction, MAE/MFE, hit by horizon, target-before-s…
- T-2755 P1 (todo): Wire approved research-loop candidates into live cards (effective_config in the card builder), owner go-ahead…
- T-2756 P1 (todo): Owner decision: point-in-time F&O history (fetch NSE F&O bhavcopy history) vs keep stock backtests index-only
- T-2757 P1 (blocked): Staged T1 at 1.5 R doubles ideas passing the live cost_share loss filter (CE dev trades 22.7k -> 43.0k): revi…
- T-2759 P1 (todo): EMA 9/20 vs 9/21 study done (64 variants, both indices, 5m/15m): no variant supported; 5m loses 0.16-0.77 R/t…
- T-2762 P1 (in review): Confirmation groups (mandate 4.1-4.2): 7 groups, one vote each, stored at signal time, trend-contradiction wa…
- … and 33 more (Development page)

**Waits on the owner** (5; the Development page's Needs you rule):

- T-2668 (blocked): Local AI model stays loaded all session: Ollama llama-server holds 7.8 GB RAM from 09:30 (host 24.7 of 31.4 G…
- T-2757 (blocked): Staged T1 at 1.5 R doubles ideas passing the live cost_share loss filter (CE dev trades 22.7k -> 43.0k): revi…
- T-2776 (blocked): News capture lag 45-70 min median (only 12-17% within 15 min): add a faster source (NSE corporate announcemen…
- T-2873 (blocked): Backtest family board: add the owner go-live switch (off by default) beside each family's readiness
- T-2917 (in review): Ideas memory grows ~0.17 GB/h all session (1.03 GB 09:39 -> 1.5 GB 12:37); gc.freeze hit its 24 cap by 12:00…

**In-session checks pending** (49; open tickets whose notes say Monday or in session):

- T-1350 (in review): Pending idea whose premium closes at/below its stop before entry stays alive and can re-arm (DRREDDY, PNBHOUS…
- T-1491 (in review): Stable staged event ids keyed by idea + stage + bar time, not list position
- T-1553 (in review): Record option-contract tick tapes so stage 3 can be replay-proven
- T-1581 (blocked): Bug: stock ideas are backtested over 2 sessions though they hold up to 10 (Flash) and 63 (Short Term)
- T-1729 (in review): Mark events re-derived by a new rule version (a mid-session rule deploy re-dates the morning's events after t…
- T-1767 (in review): Time-awareness audit (owner 24 Oct: 'our all process should be aware of time'): every service, job and read t…
- T-1830 (todo): Switch on MIA_KITE_GATEWAY_READS after a full-session shadow comparison; delete the direct reads and kite_gat…
- T-2067 (in review): Live signals: a mid-session restart replays the day's spool ON the event loop (26 Oct: 1.16 M ticks 8 s at 10…
- T-2155 (in review): R values use 2 decimals everywhere: Evening recap 'Biggest mover KPITTECH · 2.328 R' (one R formatter)
- T-2273 (in review): [perf] api market-data /api/market/historical/{instrument_token}/{interval} over budget
- T-2347 (in review): Strategy research 30 Oct (P2): 40-session paper trial of STAGED_BREAKDOWN PE with the managed exit + a 10% co…
- T-2424 (in review): Recorder marks the minutes missed during an emergency market-data hotfix as a labelled gap
- T-2450 (in review): Redesign 7/7 (order 1): Ask MarketMind - a chat page under /ai: ask about a share, index, option or the marke…
- T-2451 (in review): AI faster and steadier: answers dropped at 120 s vs 150 s, AI label on fixed-sentence text, model unloads aft…
- T-2480 (todo): [perf] read watchlist over budget
- T-2642 (todo): Wed 4 Nov night: MarketMind complete system refinement mandate (owner 1 Nov) - findings to work
- T-2668 (blocked): Local AI model stays loaded all session: Ollama llama-server holds 7.8 GB RAM from 09:30 (host 24.7 of 31.4 G…
- T-2675 (in review): [perf] api ideas /api/ideas/alerts/acks over budget
- T-2678 (in review): market-data option quotes p95 2.0 s at 13:32 (likely why strike checks still say 'no quote read' 90 vs 9, T-2…
- T-2679 (in review): A personal option opened while its idea was on the Desk carries no idea link (ETERNAL 350 CE 10:22; idea id a…
- T-2680 (in review): [perf] api ideas /api/ideas/risk-day over budget
- T-2691 (in review): Trader give-back and re-entry awareness (advisory, never a block): 2 Nov peak +39,918 at 12:16, closed +11,83…
- T-2740 (in review): [perf] api ideas /api/ideas/paper-ledger over budget
- T-2760 (in review): Still slow: inbox 'annotate' card facts (up to 630 ms) and the ideas list 'links' step (497 ms once); test_t1…
- T-2830 (todo): Desk Explain read still 0.5-1.1 s in session perf probes (4 Nov) after the async explain change; acceptance:…
- … and 24 more (Development page)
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
