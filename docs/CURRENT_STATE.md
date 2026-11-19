# MarketMind: current state (one document, read top to bottom)

<!-- status:start -->
## Status (generated at every commit by `scripts/current_state.py`; do not edit this block)

<!-- status:live:start -->
**Live now** (desired-stack record, `local-data/deploy-smoke/desired.json`):

| Service | Commit | Set | Why |
|---|---|---|---|
| ai | `a85f0aa3` | 19 Nov 09:08 IST | deploy-in-session/gate of a85f0aa3, check passed |
| broker | `a85f0aa3` | 19 Nov 09:08 IST | deploy-in-session/gate of a85f0aa3, check passed |
| collector | `215603b3` | 19 Nov 06:28 IST | deploy collector 215603b3, check passed |
| ideas | `a85f0aa3` | 19 Nov 09:08 IST | deploy-in-session/gate of a85f0aa3, check passed |
| jobs | `a85f0aa3` | 19 Nov 09:08 IST | deploy-in-session/gate of a85f0aa3, check passed |
| market-data | `a85f0aa3` | 19 Nov 09:08 IST | deploy-in-session/gate of a85f0aa3, check passed |
| trades | `a85f0aa3` | 19 Nov 09:08 IST | deploy-in-session/gate of a85f0aa3, check passed |
| web | `a85f0aa3` | 19 Nov 09:08 IST | deploy-in-session/gate of a85f0aa3, check passed |

**Last 5 releases** (`deploy-log.tsv`, newest first):

- 19 Nov 09:09 IST · `a85f0aa3` · partial: deployed web, broker, ideas, trades, market-data, jobs, ai; waiting for after the session: collector; collector drift (2): core/config/mood.yaml, core/config/ui · collector at a85f0aa3; no ticket names this commit
- 19 Nov 09:08 IST · `a85f0aa3` · deployed in session (web,broker,ideas,trades,market-data,jobs,ai), check passed · T-3747, T-3783, T-3785, T-3791, T-3794, T-3795, T-3803, T-3810, T-3811, T-3812, T-3814, T-3821, T-3823, T-3825, T-3829, T-3834, T-3842, T-3844, T-3846, T-3849, T-3850, T-3853, T-3854, T-3868, T-3877, T-3881, T-3886, T-3887, T-3899, T-3900, T-3901, T-3913, T-3917, T-3920, T-3923, T-3924, T-3926, T-3931, T-3932, T-3933, T-3934, T-3935, T-3939, T-3940, T-3943, T-3945, T-3946, T-3947, T-3948, T-3949, T-3953, T-3960, T-3961, T-3964, T-3968, T-3977, T-3980, T-3981, T-3982, T-3987, T-3988, T-3990, T-3997, T-3998, T-4013, T-4025, T-4032, T-4033, T-4034, T-4035, T-4036, T-4054, T-4060, T-4061, T-4072, T-4082, T-4088, T-4103, T-4163, T-4171, T-4190, T-4191, T-4193
- 19 Nov 08:43 IST · `6a8272ae` · never started: refused in session (collector would keep running the old code of core/ideas/alerts/news_context.py, core/ideas/research_ · every service at 6a8272ae; no ticket names this commit
- 19 Nov 08:14 IST · `66cda2d3` · deployed, check passed · T-3937, T-4022, T-4144, T-4161
- 19 Nov 06:28 IST · `215603b3` · collector deployed, check passed · collector at 215603b3; no ticket names this commit
<!-- status:live:end -->

**Open P0/P1 tickets** (117):

- T-3372 P0 (in review): 7 Dec 2026 session rules: 4 UNVALIDATED rows (close time, F&O close method, two windows); read the NSE implem…
- T-3373 P0 (in progress): 2027 NSE holiday list needed before mid-Dec, else every day reads unknown from 1 Jan and alerts stop (T-766)
- T-3421 P0 (in progress): OWNER DECISION record + design: live GTT placement on Account A only (automatic within hard size/loss limits,…
- T-3736 P0 (todo): Phase 0 live-check sweep 17-20 Nov: every fixed and deployed ticket checked live once, evidence recorded
- T-3739 P0 (in review): Trades: account A closed total matches its fills (shows +4.23 lakh, the fills support +3.35 lakh)
- T-3797 P0 (in review): a deploy no longer starts the backtest rebuild at once: one rebuild a night, after deploys go quiet, with a s…
- T-3802 P0 (in review): deploys are allowed in market hours for the app services; only the collector is blocked (market-data needs th…
- T-4094 P0 (in review): Backtest replay and the settled-close reread never overlap; a run whose inputs changed is invalidated
- T-4116 P0 (todo): Fold v2 into this app (owner 19 Nov night): v2 work moves here by planned slices; v2 repo frozen as reference
- T-4117 P0 (in review): Drishti provider in ai: credit guard (300-credit phase, 700 reserve, live balance first), atomic reservations…
- T-4168 P0 (in review): Collector at its 1 GB memory limit in session on 19 Nov: 20 s stall, false 'silent feed' reconnect, a 24.5 s…
- T-3394 P1 (todo): OWNER DECISION next week: separate, switched-off order service for live tests (per-trade owner approval, hard…
- T-3647 P1 (todo): Training and job logs in plain words (owner 15 Nov: logs must always be user-understandable)
- T-3673 P1 (in progress): FABLE FULL REVIEW + FUTURE ROADMAP: one ticket holding every future requirement (owner 16 Nov)
- T-3714 P1 (in review): WORKSTREAM A · backtest correctness before any optimisation (owner 16 Nov)
- T-3715 P1 (in progress): WORKSTREAM B · research for option buying: target-before-stop, implied vs forecast volatility, time-of-day, j…
- T-3721 P1 (in review): WORKSTREAM B · ideas in every market condition: coverage matrix, then calibrated rules (owner 16 Nov)
- T-3727 P1 (in review): breakouts and breakdowns on every index, both sides, each on its own trend (index watch)
- T-3728 P1 (in review): UI refinement of every page: one design, Ideas by kind, one alert surface, Home index switcher
- T-3729 P1 (in review): new idea kinds: hedges for holdings and the portfolio, single-leg option sell ideas, holding review on Ideas
- T-3730 P1 (in review): multi-leg strategies become takeable: replay on recorded quotes, daily paper record, certification rule, owne…
- T-3732 P1 (in review): machine and pipeline: parallel heavy runs by capacity (max 4), checks once per tree, idle-process reaper, no…
- T-3733 P1 (in progress): every file has one role: remove unused files, dead routes, duplicates and old names (MIA, AIAD); split the si…
- T-3735 P1 (in review): Performance program: every slow read and page back under its budget for 5 sessions in a row
- T-3737 P1 (todo): Data and capture correctness program: repairs, BSE as a first-class market, capture capacity on two keys, col…
- … and 92 more (Development page)

**Waits on the owner** (14; the Development page's Needs you rule):

- D-38 (todo): Owner: GitHub branch rules for main and develop (PR required, no force push or delete)
- D-39 (todo): D Owner decision: should a My-strategy alert end when the underlying closes back under its signal candle's cl…
- D-40 (todo): D Owner decision: per-index liquidity floors for index option alerts, or one line 'this index's options are t…
- D-41 (todo): D Owner decision: when a signal was live before your entry, is the trade's stop-at-entry the signal's stop or…
- D-42 (todo): D Owner decision: after you add to a position, do its targets stay on the first entry's ladder or move to the…
- D-43 (in progress): OWNER DECISION: NSE file downloads and NSE's terms of use (automated collection is prohibited)
- T-3721 (in review): WORKSTREAM B · ideas in every market condition: coverage matrix, then calibrated rules (owner 16 Nov)
- T-3790 (in review): the alert note is written from the code template, not by a language model; the unused explainer model referen…
- T-3892 (todo): Three My-strategy families with one trigger triple every decision and flood the alert log
- T-3967 (todo): Kite API list puts 'Orders and trades' and 'Publisher (offsite orders)' under 'Future'
- T-4067 (todo): Read BSE's official announcements feed (the current BSE read is refused and switched off)
- T-4083 (todo): D: drive: nightly compaction while the stack rests, hourly disk-file samples, agent test copies out of the vh…
- T-4104 (blocked): Build the CM bhavcopy liquidity universe for 2018-2025 so equity days have a point-in-time list
- T-4145 (in review): [perf] market-data re-reads the whole day's option rows every recorded minute: Option chain reads of all 9 in…

**In-session checks pending** (138; open tickets whose notes say Monday or in session):

- T-3716 (in review): WORKSTREAM C · AI and model tuning on evidence: numeric model report, 50-case review, error review, live-fact…
- T-3734 (todo): P0S1 · /P1: production-readiness actions from the two committees (alerts reach the owner off-screen, restore…
- T-3735 (in review): Performance program: every slow read and page back under its budget for 5 sessions in a row
- T-3740 (in progress): Alert flow fixes from review A: Ready path for non-lane cards, quote re-read age, lane health alert, failed-s…
- T-3741 (in review): Execution cost measured per alert: bid, ask and depth at fire and +10/+30/+60 s, the owner's real fill, and a…
- T-3743 (todo): Automate the lead's manual steps: in-session live checks, DONE proposals, perf auto-close, night cleanup, bac…
- T-3747 (in review): Market mood per index and per stock: a labelled read built from measurable parts, shown with each part and it…
- T-3754 (todo): Production gate record: two clean weeks of sessions, the readiness checklist all PASS, a final outside review
- T-3785 (in review): option pricing model: validated pricer, volatility surface per index, model-vs-market read
- T-3788 (in review): backup and disk follow-ups from the 17 Nov review (stale disk facts line, replaced folders, child time limit,…
- T-3791 (in review): [perf] read portfolio-risk over budget
- T-3802 (in review): deploys are allowed in market hours for the app services; only the collector is blocked (market-data needs th…
- T-3804 (in review): WSL sized for the time of day: small in market hours, large for the night jobs, switched automatically
- T-3807 (todo): Logs the owner can read in every service: web shows its logs, each service says what it is doing in plain wor…
- T-3808 (todo): Ask MarketMind answers the question asked: 'target and sl' means my open trades and live ideas, the right sub…
- T-3809 (in review): System page clean: every failed, late or over-limit item of 17 Nov fixed at its cause (external copy, stores…
- T-3810 (in review): [perf] api ideas /api/ideas/mood/indices over budget
- T-3811 (in review): Trades page true and readable: one account scope everywhere, figures that agree, no stop equal to target, pla…
- T-3812 (in review): Ideas page true and readable: holdings shown once, plain reasons, dates as the app writes them (owner live pa…
- T-3814 (in review): News and AI pages true and readable: stories matched to the right company, the right day change, figures that…
- T-3823 (in review): [perf] api trades /api/trades/personal/portfolio-risk over budget
- T-3825 (in review): The alert banner and Act now show the same thing: one list, one count, no card in Act now that cannot be acte…
- T-3828 (in progress): An idea card tells one story at a time: one status, a late entry said as a fact, mood words that carry their…
- T-3829 (in review): [perf] api ideas /api/ideas/event-risk over budget
- T-3832 (in review): Alerts you can tell apart by ear: a short spoken line and a distinct tone per kind of alert, grouped when sev…
- … and 113 more (Development page)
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
| Live build | `0b38e0b99` (30 Oct 01:00: Charts redesign + OI, option context, Research page, Ideas plan strip); collector `480efe80b` (29 Oct 21:46, its own project) |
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
  | decisions | ideas, risk and alert gates, inbox, Ideas verdict and alerts |
  | trades | your real positions and fills, day net |
  | market-data | the one Kite REST owner: quotes, option chains, OI, history; the minute Recorder (T-2105) |
  | live-signals | the one Kite WebSocket: ticks, bars, signals (observe-only) |
  | jobs | `batches.yaml` loop: after-close chain, nightly history, backtests, archives |
  | ai | ai backend: news writer, knowledge, AI answers (always on this PC) |

  Ollama (local Qwen) runs on Windows, outside Docker; it unloads its model at the market-window end.
- **Day cycle:** `scripts/mm.ps1 start` in the morning (last good release, health, readiness, waits for the Kite
  login); the after-close chain from 16:00; `scripts/mm.ps1 rest` stops the stack and local AI for the night (the
  watchdog runs it once the chain is done).
- **Release:** full gate on the exact commit (`scripts/mm.ps1 gate`), deploy with `scripts/mm.ps1 deploy <sha>` (smoke,
  automatic rollback), live check, push develop, develop -> main PR that the owner merges. Market hours (T-3802,
  owner 17 Nov 2026): the same deploy restarts only the app services a change reaches; never the collector. Every command is in `docs/COMMANDS.md`.

---

## 3. What changed on 26-29 Oct (live since the 29-30 Oct releases)

**Ideas and alerts**
- **Take or watch is decided on the server.** Each idea gets `desk_action` TAKE only when every check passes (backtest,
  time window, liquidity, risk gate, entry triggered on the right side); everything else is WATCH with one plain
  reason and its paper result. Ideas lanes: My trades, Ready to take (with Why take, risk for 1 lot, Ready since),
  Watch only ("do not trade" and the reason, no Approve), Finished. The sound plays once, only for Ready to take.
- **Service down is a critical alert.** The watchdog turns each service problem into one CRITICAL alert with sound and
  a Restart button (never for the collector in session), cleared when the service is healthy again.
- **One day net** on Home, Trades and Ideas: realised today + open P&L at the shown price - charges paid today, with
  source, as-of and LIVE / STALE / MARKET_CLOSED. Root cause of the wrong figure: only closed legs were summed.
- **Expiry-aware exits.** The 15:15 exit is for intraday plans only; a carried option shows expiry, sessions left,
  holding cost per lot per day and gap risk. Profit steps per lot (+Rs 1,000 / +Rs 2,500).
- **Data collection card** on System > Health: per dataset the sessions held, gaps in the last 20 sessions, today's
  ticks and why some were rejected, and a plain verdict.

**Speed**
- Decisions reads 3-4x faster: card facts cached per underlying, a held option chain served instead of waited for,
  ATM signals built once per input change, the recorder reads a light inbox view. Ideas first build 1,723 -> 179 ms.
- `/monitor` sends market-wide facts (VIX, limits, events, stamps) once per body instead of on every card: default body
  457.7 -> 437.5 KB, Ideas 398.9 -> 377.2 KB.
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
- Codex phone UI round (PR #102 merged into develop): phone shell, drawers, Ideas lanes on the phone.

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
