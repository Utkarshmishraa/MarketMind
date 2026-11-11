# MarketMind: current state (one document, read top to bottom)

<!-- status:start -->
## Status (generated at every commit by `scripts/current_state.py`; do not edit this block)

<!-- status:live:start -->
**Live now** (desired-stack record, `local-data/deploy-smoke/desired.json`):

| Service | Commit | Set | Why |
|---|---|---|---|
| ai | `de944311` | 12 Nov 02:42 IST | deploy/gate of de944311, check passed |
| broker | `de944311` | 12 Nov 02:42 IST | deploy/gate of de944311, check passed |
| collector | `de944311` | 12 Nov 02:43 IST | deploy collector de944311, check passed |
| ideas | `de944311` | 12 Nov 02:42 IST | deploy/gate of de944311, check passed |
| jobs | `de944311` | 12 Nov 02:42 IST | deploy/gate of de944311, check passed |
| market-data | `de944311` | 12 Nov 02:42 IST | deploy/gate of de944311, check passed |
| trades | `de944311` | 12 Nov 02:42 IST | deploy/gate of de944311, check passed |
| web | `de944311` | 12 Nov 02:42 IST | deploy/gate of de944311, check passed |

**Last 5 releases** (`deploy-log.tsv`, newest first):

- 12 Nov 02:43 IST · `de944311` · collector deployed, check passed · collector at de944311; no ticket names this commit
- 12 Nov 02:42 IST · `de944311` · deployed, check passed · T-2763, T-2802, T-3113, T-3145, T-3163, T-3175, T-3204, T-3205, T-3209, T-3210, T-3222, T-3223, T-3224, T-3258, T-3261, T-3262, T-3275, T-3276, T-3277, T-3278, T-3310, T-3311
- 12 Nov 01:14 IST · `08dec074` · collector deployed, check passed · collector at 08dec074; no ticket names this commit
- 12 Nov 01:10 IST · `08dec074` · deployed, check passed · T-3184
- 10 Nov 14:53 IST · `b35de495` · deployed, check passed · every service at b35de495; no ticket names this commit
<!-- status:live:end -->

**Open P0/P1 tickets** (128):

- T-3092 P0 (in review): Every new idea notifies the owner (owner 6 Nov), never blocked by count: flow control on loudness only (top-r…
- T-3093 P0 (in review): Same-side limit stops blocking (owner 6 Nov): delete the block and re-offer loop; state same-side exposure on…
- T-3094 P0 (in progress): Deep review of the idea-to-notification system: every limit with source and evidence, past patches, root caus…
- T-3102 P0 (in review): Chrome notifications on the desktop web view (owner 6 Nov: phone not the focus now): system notification with…
- T-3114 P0 (in review): Notification review fixes before a session: a late idea silent after its window's notice, 'Ready' shown on an…
- T-3132 P0 (in review): Independent audit: are cost and spread values and code correct, per primary sources, and has any code softene…
- T-3144 P0 (in review): My strategy: live alerts from the owner's setups with somewhat positive results (EMA and DEMA crosses, the st…
- T-3146 P0 (in review): Tune the five My strategy candidates for the best honest outcome on measured costs; live on Sun 8 Nov Muhurat…
- T-3165 P0 (in review): Owner's index rule: NIFTY and BANKNIFTY either direction by daily and weekly trend; weekly contract for a day…
- T-3168 P0 (in review): Late-day index calls buys the contract it was tested on: at least 15 days from expiry, not the nearest weekly
- T-3186 P0 (in review): Day close stored before the closing auction's final price; no check that the day's capture was complete
- T-3188 P0 (in review): Data lost in session is always backfilled: from Kite history, or the whole day refetched once connected
- T-3193 P0 (in progress): Review: 20 EMA pullback on stop alerts, every recent run and edge, how to improve prediction and alerts
- T-3194 P0 (in review): False stop alerts: a zero-volume candle carried an old price into a stop hit (FORCEMOT 6 Nov 14:46), and one…
- T-3196 P0 (in review): AI read at a 20 EMA pullback on a held position: predict hold or fail, suggest adding and how much, recorded…
- T-3200 P0 (in review): Alert filter search: no duplicate contracts, one contract per stock and side, liquid options only, owner's fi…
- T-3260 P0 (in review): Alert filter holds stock-option alerts as 'quote could not be read' because it only looks in the in-memory qu…
- T-3266 P0 (in review): Options alerts reach the Desk on every replayed session, on time: replay, fix, repeat (owner 8 Nov)
- T-3284 P0 (in review): Trades: restore the equity and drawdown chart and Performance figures the rebuild deleted (EquityChart.jsx, P…
- T-3285 P0 (in review): Rebuild audit: every feature of the old Desk, Trades, Backtest, System, Charts pages (git e2cc54be4^ and earl…
- T-3286 P0 (in review): Alerts 9 Nov: 974 alerts: NEW_IDEA sent twice + READY_TO_TAKE for the same idea; exits of ideas not taken not…
- T-3299 P0 (in progress): MVP program (owner 11 Nov): incident fixes + lost Desk/Trades info + MVP backlog MM-MVP-001..031 (scenario fr…
- T-1613 P1 (in review): Special-session reader: Muhurat Sun 8 Nov 2026 (cited in session_schedule.yaml) must open the app's session,…
- T-1642 P1 (in review): Muhurat MIS square-off times from a cited Zerodha source (broker_rules.yaml)
- T-1652 P1 (in review): Special sessions: watchdog in_freeze/ai_warm_decision, Insight expiry holiday shift and session-page MIS disp…
- … and 103 more (Development page)

**Waits on the owner** (5; the Development page's Needs you rule):

- T-3109 (in review): News story briefing by local RAG (owner 6 Nov): per story what is known from all its reports, related earlier…
- T-3203 (in review): Nightly improvement loop: score the day's alerts, update confidence, try challengers against the best rule se…
- T-3212 (todo): One pre-registered holdout: 15:15 close entry, and volume 3x plus day and week up plus daily EMA 20 pullback
- T-3259 (in review): Special sessions: the Desk says 'no setups today yet' for index options when the staged lane deliberately doe…
- T-3302 (todo): Owner decision: raw Kite data retention vs disk (staged 0.7 GB/day; full universe 1.3-2.6 GB/day; D: full in…

**In-session checks pending** (58; open tickets whose notes say Monday or in session):

- T-1350 (in review): Pending idea whose premium closes at/below its stop before entry stays alive and can re-arm (DRREDDY, PNBHOUS…
- T-1491 (in review): Stable staged event ids keyed by idea + stage + bar time, not list position
- T-1553 (in review): Record option-contract tick tapes so stage 3 can be replay-proven
- T-1830 (todo): Switch on MIA_KITE_GATEWAY_READS after a full-session shadow comparison; delete the direct reads and kite_gat…
- T-2067 (in review): Live signals: a mid-session restart replays the day's spool ON the event loop (26 Oct: 1.16 M ticks 8 s at 10…
- T-2155 (in review): R values use 2 decimals everywhere: Evening recap 'Biggest mover KPITTECH · 2.328 R' (one R formatter)
- T-2273 (in progress): [perf] api market-data /api/market/historical/{instrument_token}/{interval} over budget
- T-2347 (in review): Strategy research 30 Oct (P2): 40-session paper trial of STAGED_BREAKDOWN PE with the managed exit + a 10% co…
- T-2424 (in review): Recorder marks the minutes missed during an emergency market-data hotfix as a labelled gap
- T-2642 (todo): Wed 4 Nov night: MarketMind complete system refinement mandate (owner 1 Nov) - findings to work
- T-2678 (in review): market-data option quotes p95 2.0 s at 13:32 (likely why strike checks still say 'no quote read' 90 vs 9, T-2…
- T-2691 (in review): Trader give-back and re-entry awareness (advisory, never a block): 2 Nov peak +39,918 at 12:16, closed +11,83…
- T-2891 (in review): Past-session Day Review read takes 4.9 s in session (GET /api/ideas/day-review?session=2026-11-04, budget 500…
- T-2893 (in review): market-data /api/market/option-quotes still ~1.4-2.0 s p95 in session for orchestrator-liquidity (budget 500…
- T-2930 (in review): Desk (/orchestrator) page settles 4.0 s p95 on 5 Nov (38 views; desk/watch read 1.4-2.2 s) - acceptance: 15:3…
- T-2938 (todo): Inbox detail read /api/ideas/inbox/:id p95 798 ms in browser reads (5 Nov, 18 reads) though probes <= 214 ms…
- T-2984 (in review): broker memory grows ~60 MB/h in session (141 -> 679 MB on 5 Nov): find the growing cache
- T-2995 (in review): market-data steady p95 1217 ms by route: option-quotes (orchestrator-liquidity, 3,643 req, p95 1288 ms), hist…
- T-3019 (in review): market-data reads p95 1.2 s ALL session on 5 Nov (steady 15,534 reads p95 1217 ms vs 500 ms budget), not only…
- T-3024 (in review): ideas still makes ~19.5k Kite history reads a day (orchestrator-candles) with both stream switches on: find w…
- T-3050 (in review): Put the ~180 watchlist stocks that are off the stream onto the live stream (would remove ~4,500 Kite history…
- T-3051 (in review): Charts still wait 0.4-1.5 s: chart tail reads ask Kite for today's bars on every read and burst 3-7 reads; se…
- T-3052 (in review): [perf] api ideas /api/ideas/inbox over budget
- T-3054 (in review): [perf] api ideas /api/ideas/monitor over budget
- T-3055 (in review): [perf] api ideas /api/ideas/list over budget
- … and 33 more (Development page)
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
