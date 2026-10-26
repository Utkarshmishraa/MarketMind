# MarketMind — Architecture Review and Rebuild Assessment (26 Oct 2026)

Brief: `docs/reviews/2026-10-26-architecture-review-brief.md`. Evidence notes with file:line references:
`docs/reviews/2026-10-26-architecture/A-capture-storage.md` (capture, failures, storage),
`B-deploy-backend-perf.md` (deploy, release, tests, backend, performance), `C-alerts-trading.md` (alerts and trading).
Repository state: develop HEAD `267f48bc` (26 Oct 20:32 IST). Since `23159b8a` the only non-doc change is the
`DeployImages.ps1` start fix (192b452), so every code finding applies to both.
Method: read-only code inspection by three review passes, plus committed reports and one off-market `docker ps` /
`docker stats` snapshot (20:36 IST). Nothing was changed, restarted or deployed. These are review perspectives, not
consultations with outside people. Numbers are measured unless marked *inferred*.

---

## Part 1 — Executive verdict

**Best architecture: Option C — "Protect the collector, simplify the rest".**
- Keep Python/FastAPI and Next.js.
- Put only the Kite WebSocket capture into its own small, protected Compose project with its own image.
- Everything else stays in one application project, released by service.
- Fix the 2 P0 and 6 P1 defects first. They are the real reasons capture breaks and alerts arrive late. The language and
  the service count are not.

| Question | Answer |
|---|---|
| Adopt NestJS? | **No.** Every slow path measured is a design problem, not a language problem. Examples: Kite history held at its 2.5 req/s limiter target, ATM signals recomputed per request, per-row monitor builds, 0.6–0.85 MB responses. A rewrite would carry these over and add a third language. |
| Multiple Compose projects? | **Two, not three.** A separate project for the collector is a real protection boundary: `compose down`, the night rest and `--remove-orphans` of the app project cannot touch it. Splitting app and batch further adds no protection (same engine, VM, memory and volumes) and breaks health dependencies across projects. |
| Extract the collector? | **Yes, but narrowly.** Capture, spool, checkpoint and gap detection go in the collector. Strategy and research code moves out of the tick path and becomes a reader of the spool. |
| Largest unresolved risks | (1) Strategy code runs inside the tick drain; one exception drops the Kite connection. (2) A failed research setup silently ends capture while `/health` stays 200. (3) Ordinary deploys and the night rest recreate the collector. (4) No idea family has a proven edge after costs, so the speed of an alert is not the problem. |

---

## Part 2 — Verified current architecture (facts, not intentions)

| Service (container) | Role in code | Starts after | Writes |
|---|---|---|---|
| web (Next.js) | UI + the only front door, proxies, tester privacy (middleware.js, owner-private.mjs) | server, decisions | none (proxies) |
| server (Node/TS) | Kite session, portfolio, candles API, gateway shadow | — | server-state volume (Kite env file, reports) |
| market-data (insight_data, FastAPI) | quotes, option chain, instruments, the Kite history limiter | server | insight caches |
| live-signals (signal_engine) | **the one KiteTicker**, spool, bars, scanners, strategies, research, HTTP | server, market-data (*health dependency*) | engine.sqlite3, tick spool |
| decisions (orchestrator, FastAPI) | idea passes, backtest gate, alert service (one writer), monitor, Desk reads | market-data, live-signals | decisions store, alerts |
| trades (trade_tracker, FastAPI) | personal positions, levels, stop_in_force | server | trades store |
| jobs (batch_scheduler) | the after-close chain, archives, backtest, research | several | jobs-state, replay-data, **also engine.sqlite3** (signal_outcomes) |
| ai (aiad + Ollama) | optional explanations | — | aiad store |

Facts that matter:
- **One build context:** all Python images build from all of `mia/` (compose.yaml:559-590). Nearly any Python change gives
  live-signals a new image, and the restart plan (DeployImages.ps1:75-93) then recreates it.
- **Restarts in the session on 26 Oct:**
  - the collector reconnected at 10:33 and 14:05, during two full deploys the owner allowed in session. The deploy log
    gives no reason for either;
  - decisions restarted 9 times (6 hotfixes);
  - each restart replayed the day's ticks: 1.16 M at the first, 3.95 M at the second.
- **Night rest:** at 19:52 the rest ran `compose down` on the whole stack and removed every prod container
  (watchdog/rest-log.jsonl). The morning start then failed until the fix in 192b452 (T-2074).
- **Already single:** one KiteTicker, one alert writer (alerts/service.py), one approval function, one personal stop
  (stop_in_force).
- **Duplicated:**
  - who decides an alert is worth showing: server facts plus a browser chime;
  - two 1m→5m resamplers, and the live one hard-codes 09:15 (bar_source.py:120);
  - the 08:35 instruments time (KITE_FACTS_READY);
  - eligibility spread across about 7 checks;
  - engine.sqlite3 has two writers.

---

## Part 3 — Review findings by discipline (short)

| Perspective | Finding | Objection / trade-off |
|---|---|---|
| Architect | Boundaries are mostly right. The coupling is inside live-signals (capture + strategy + research in one process) and in the shared build context. | Do not add services; split one process along the spool. |
| Python engineer | Tick drain unguarded (collector.py:1175); day replay on the event loop (service.py:592); 50k queue hard-coded (collector.py:683). | Fixes are local and testable offline. |
| NestJS/TS architect | No measured gain. The Next.js front door already does auth/stripping well. | Fastify alone: same verdict. Shared types are available via JSON schemas without a new backend. |
| Quant engineer | Payoff shape (T1 0.28 ATR vs stop 0.44 ATR, stop floor 12 % premium, staged.py:580-581) needs 59–66 % hits; measured 54–62 %. Live and backtest rules differ (trail vs T1/stop, liquidity and side cap live-only, slippage 0.5 % vs measured 0.8–1.5 %). | No filter fixes the shape; only an exit/target study can. |
| Market-data engineer | One shared Kite history queue with no priority (T-1976). Gap repairs wait behind bulk reads. Option candles still default to kite_history. | Priority lane, not more calls; stream option bars (T-1552) needs replay proof. |
| DevOps | One Compose project can't protect capture from `down`/`--remove-orphans`/rest; the image is shared. | A second project for capture only is cheap; three is not. |
| SRE | `/health` 200 while capture is off (service.py:1310); the watchdog can restart capture with no capture rule; the rest fires even when jobs failed (chain.py:100). | Health must report capture state; the rest must skip capture. |
| Test/release | 1,201 e2e plus all suites on every release (3–7 min, heavy). The hotfix lane already selects tests by changed area. | Make change-area selection the default; full gate nightly. |
| Storage | SQLite is fine (single writers, WAL). Problems: engine.sqlite3 has 2 writers, replay-data has 4 read-write mounts, a rollback across a migration leaves the service down. | Keep SQLite; fix ownership; migrations must ship alone and be rollback-safe. |
| Security | Kite env in one volume; tester privacy now enforced at the front door; one known gap: new reads must be added to STRIPPED/PRIVATE_READS by hand. | Add a guard test that lists every decisions/tracker route and fails on an unclassified one. |
| Trader UX | The browser chime ignores paper-only; the 09:30 NIFTY plan may be approvable; no "No setup qualifies today" card. | Chime only from alert-service facts. |

---

## Part 4 — Critical defects (ranked)

| # | P | File / function | Evidence | Root cause | Impact | Fix | Test | Migration needed? |
|---|---|---|---|---|---|---|---|---|
| 1 | P0 | signal_engine service.py:245-252 `Engine.start` | early `return` when research or storage setup fails; loops still start; no ticker | optional init gates the mandatory one | capture silently off all day | build the collector first, unconditionally; research failure = a degraded flag | offline: research init raises → ticks still spooled | no |
| 2 | P0 | collector.py:1175 tick drain, `_tick_loop` | strategy/scanner/research run in the drain, no exception guard | strategy shares the capture loop | one bug drops the WebSocket; a gap every ~5 min if it repeats | guard plus move consumers out (spool readers) | inject an exception into a strategy → no disconnect, no lost tick | no (step 1), refactor (step 2) |
| 3 | P0 | service.py:1310 `/health` | 200 when the collector is not running | health = process up | watchdog and deploy smoke think capture is fine | health returns capture state: ticker connected, last tick age (time-aware via market_schedule) | health 503 when no collector in session | no |
| 4 | P1 | service.py:592 day replay; collector.py:683 queue 50k | 27 s blocked, 3.95 M ticks replayed at 14:05; the spool ack is never read | restart replays the whole day on the loop | ticks dropped before disk; signals 7–8 min late | resume from the spool checkpoint; replay off-loop, in batches | restart mid-day with a 4 M-tick spool → no drop, loop lag < 1 s | no |
| 5 | P1 | compose.yaml:559-590; DeployImages.ps1:75-93 | every Python image builds from all of mia/ | shared build context | ordinary deploys recreate capture | own image + build context for the collector; the restart plan skips capture unless `deploy collector` | a web or decisions deploy plan never lists live-signals | no |
| 6 | P1 | rest_cycle.py, chain.py:100 | 19:52 `down` of the whole stack; the rest fires after failed jobs | rest scoped to the whole project | capture stopped every evening; morning depends on a manual start | rest = app project only (collector stays or stops on its own off-market rule); rest only after critical jobs succeed | rest plan excludes capture; a failed critical job blocks the rest | no |
| 7 | P1 | market_hours_guard.py:71; mm.ps1 `-AllowInSession` | the test clock MM_NOW is read by the real freeze check; the override skips capture checks | test hook in production path | a full deploy can recreate capture in session | MM_NOW only in tests; no override for capture services; log every override with its reason | guard test: MM_NOW ignored outside tests | no |
| 8 | P1 | alerts-fx.js:333-347, useGlobalAlerts.js:110-127; backtest_gate enforce_negative; router.py:1306 | chime has no paper-only check; a verdict with no figure is released; INDEX_LEVELS may be approvable | rules repeated outside the one alert service | unproven ideas can still chime, alert or be approved | chime only from server alert facts; owner decision: no figure = held; index plan information-only | live check + tests per path | no |
| 9 | P2 | kite_limiter | one queue, no priority; 59 s waited per minute | shared budget | late exits (85–150 s), slow history | priority lane: capture gap repair > live exits > bulk | measured wait per caller | no |
| 10 | P2 | bar_source.py:120; instruments.py KITE_FACTS_READY | hard-coded times | not reading market_schedule | wrong on special sessions | one resampler on market_schedule | Muhurat fixture | no |
| 11 | P2 | engine.sqlite3, replay-data mounts | 2 writers; 4 read-write mounts | ownership drift | lock waits, integrity risk | one writer per store; others read-only mounts | volume-ownership guard | no |
| 12 | P2 | compose memory limits 14.3 GB vs WSL 14 GB | limits add up to more than the VM | sizing | OOM under load | rebalance (AI off in session, capture reserved) | stress off-market | no |
| 13 | P3 | page-timing.js | stream connections counted as reads ("Stream 9.8 s", "Charts 44 s") | measurement artefact | false slow-page alarms | exclude streams from page timing | unit test | no |

---

## Part 5 — Target architecture (small diagrams)

**1. Overall**
```mermaid
flowchart LR
  subgraph feed[Compose project: marketmind-feed]
    CAP[collector: KiteTicker + spool + checkpoint + gaps]
  end
  subgraph app[Compose project: marketmind-app]
    WEB[web Next.js] --> DEC[decisions FastAPI]
    WEB --> TRD[trades FastAPI]
    DEC --> MD[market-data + Kite REST]
    SIG[signals: bars + strategies] --> DEC
    JOBS[jobs] -.after close.-> MD
    AI[ai optional]
  end
  CAP -- spool read-only --> SIG
```

**2. Protected market-data path**
```mermaid
flowchart LR
  K[Kite WS] --> T[ticker callback] --> Q[bounded queue] --> S[(tick spool, durable)]
  S --> C[checkpoint per reader]
  S --> G[gap detector] --> R[repair via REST priority lane]
```

**3. Application boundaries (no NestJS)**
```mermaid
flowchart LR
  B[browser] --> W[web: pages + front door + privacy]
  W --> D[decisions: ideas, gate, alerts, Desk reads]
  W --> T[trades: positions, levels]
  W --> S[server: Kite session, portfolio]
```

**4. Alert generation and delivery**
```mermaid
flowchart LR
  BAR[closed bar] --> STR[strategy] --> GATE[backtest + paper-only + risk]
  GATE --> AS[alert service: one writer] --> PUSH[SSE push]
  PUSH --> DESK[Desk + chime from server facts only]
```

**5. Storage ownership**
```mermaid
flowchart LR
  CAP[collector] -->|writes| SP[(spool, engine.sqlite3)]
  DEC[decisions] -->|writes| DS[(decisions + alerts)]
  TRD[trades] -->|writes| TS[(trades)]
  JOBS[jobs] -->|writes| RD[(replay-data, jobs-state)]
  SP -.read-only.-> SIG[signals] & JOBS
```

**6. Independent deployment flow**
```mermaid
flowchart LR
  CH[changed files] --> SEL[select tests by area] --> T[targeted tests] --> B[build that service] --> R[replace that container] --> SM[smoke that area]
  CH -->|collector files| OFF[deploy collector: off-market only]
```

**7. Failure and restart behaviour**
```mermaid
flowchart LR
  F[app service fails] --> W[watchdog restarts app service only]
  F2[collector unhealthy in session] --> P[page owner, controlled recovery command]
  N[night rest] --> A[stop app project only]
```

---

## Part 6 — Service responsibility matrix

| Service | Responsibility | Lang | Owns | Depends on | Deploy alone | Restart | In session |
|---|---|---|---|---|---|---|---|
| collector (new, from signal_engine) | Kite WS capture, spool, checkpoints, gap detection | Python | tick spool, capture DB | Kite token file (read-only) | only off-market | self-heal reconnect; never by deploys | always on |
| signals (rest of signal_engine) | bars, scanners, strategies, research from the spool | Python | signal outcomes | collector spool (read) | yes | any time; resumes from its checkpoint | on |
| market-data | quotes, chain, instruments, Kite REST + limiter with priority lanes | Python | caches (disposable) | server (token) | yes | any time | on |
| decisions | ideas, backtest gate, the one alert service, Desk reads | Python | decisions + alerts DB | market-data, signals | yes | off-session preferred | on |
| trades | personal positions, levels, one stop | Python | trades DB | server | yes | any time | on |
| server | Kite session, portfolio, gateway | Node/TS | Kite env file, reports | — | yes (keeps session) | any time | on |
| web | UI + front door + privacy | Next.js | none | app services | yes | any time | on |
| jobs | after-close chain, research, backups | Python | replay-data, jobs-state | market-data, stores (read) | yes | off-session | idle |
| ai | explanations | Python + Ollama | aiad DB | — | yes | any time | optional (off in session if memory is short) |

---

## Part 7 — Performance (measured baselines only)

| Item | Measured now | Bottleneck | Change | How to measure | Risk |
|---|---|---|---|---|---|
| Kite history | 150/min at the limiter target, 59 s waited per minute (T-1976) | one queue, bulk reads mixed with live needs | priority lanes; the evening 450-day refetch is already fixed (T-2053, merged) | limiter wait per caller per minute | low |
| Option quotes | 2,664 REST calls for 2,673 reads, median 1.65 s | 30 s watch lease (fixed: 330 s, T-1967, merged) | confirm live | REST share of reads | low |
| ATM signals | 0.3–0.57 s direct, 5.3 s in page | recomputed per request | cache per bar close | p50/p95 server timing | low |
| Monitor build | p50 1.24 s; responses 0.6–0.85 MB | per-row work, large payloads | incremental build, smaller Desk shape | Server-Timing steps (T-1928) | medium |
| Restart cost | 9 decisions restarts in session; 27 s loop block on the capture replay | deploys in session; day replay | release off-session; checkpoint resume | restarts per session; loop lag | low |
| Page timing | "Stream 9.8 s", "Charts 44 s" | streams counted as reads | exclude streams | page-timing unit | none |
| Memory | limits 14.3 GB vs 14 GB VM | sizing | rebalance | docker stats in session | low |

Not yet measured, with how to measure it:
- **Container memory in session:** run `docker stats` every 5 minutes, read-only.
- **SQLite lock waits:** turn on the busy_timeout counters.
- **Event-loop lag:** the existing event_loop_lag metric, per service.

Verdict: the current architecture becomes fast enough by removing duplicate processing, adding the limiter priority
lanes, cutting restarts and fixing the measurement artefacts. No framework change is needed.

---

## Part 8 — Alert-system improvements

1. **Timing:** limiter priority lanes, streamed option bars (T-1552 after replay proof), slow-pass ordering (T-2029,
   merged) and instant linking (T-2030, merged).
2. **Reliability:** capture protected (defects 1–7). A stale fact must not alert (data_age_s recorded only, T-2007).
3. **Duplicates:** one alert writer already; remove the browser's own chime decision; quiet-until-new (T-2037, merged).
4. **Accuracy:** one resampler on market_schedule; live and backtest rules aligned (same exit, same slippage, side cap
   and liquidity modelled).
5. **Risk:** a verdict with no backtest figure is held (owner decision). The index plan is information only.
6. **Option contract choice:** liquid strikes (T-2013, merged). The REAL layer is thin (29 sessions); keep collecting.
7. **Actionable vs research:** option families stay paper only (T-2018). Owner decision: should cash ideas with no
   proven figure also be paper only?
8. **Personal-trade alerts:** already timely (stop 1.8 s, target 0.7 s); auto-clear on close (T-2037, merged).

None of this makes the ideas profitable. The next research step is a pre-registered study of target/stop geometry only
(R-113 cause).

---

## Part 9 — CI/CD and test simplification

**Release controller.** Keep `scripts/mm.ps1` as the one entry point, with 10 verbs:

| Verb | What it does |
|---|---|
| `deploy ui` | web |
| `deploy app <service>` | decisions, trades, market-data, server, signals |
| `deploy ai` | the AI service |
| `deploy research` | jobs |
| `deploy collector` | refused 08:15–15:45 on trading days, with no override |
| `rollback <service>` | puts one service back to its last good build |
| `status` | what is running, which build, last deploy |
| `capture-check` | ticker connected, last tick age, spool lag |
| `start` | the morning start |
| `rest` | the evening rest (app project only) |

**Change-impact test policy.** The hotfix lane's changed-area selection becomes the default for every change.

| Change class | Mandatory | Optional / periodic |
|---|---|---|
| UI-only | build, affected Vitest, specs that touch the changed files, device check | full e2e nightly |
| API-only | contract test of the route, affected pytest | — |
| Workflow / notification | affected pytest + dedup/delivery tests | e2e nightly |
| Personal trades | trade_tracker suite | — |
| Strategy | affected tests + replay on recorded days | full backtest nightly |
| Market-data readers | affected tests + one recorded-tape replay | — |
| Collector | offline recovery, restart and continuity tests (mandatory) | soak off-market |
| Shared config / contracts | architecture guards + every consumer's tests | — |
| Storage migration | backup, migrate, roll back and integrity tests on a copy (mandatory, alone in its release) | — |
| Tooling | the PowerShell stubbed tests + a dry-run plan | — |

**Collector guarantees.** The tool refuses any plan that recreates the collector unless the verb is `deploy collector`
outside the freeze. Every override is logged with its reason, and MM_NOW is ignored outside tests.

**Kept as is:** the architecture guards, the alert-quality fail-closed gates and the broker read-only checks.

**Retired:** the per-release full gate becomes a nightly off-market run.

---

## Part 10 — Migration roadmap (small, reversible steps)

| Step | Reuse | Change | Containers | Data | Risk | Validation | Rollback | Done when |
|---|---|---|---|---|---|---|---|---|
| 1 Capture safety | collector, health | defects 1, 2 (guard), 3, 7 | none | none | low | offline fault-injection tests | redeploy the previous image off-market | an injected strategy error doesn't drop the WS; health shows capture state |
| 2 Restart cost | spool ack | defect 4 (checkpoint resume, off-loop replay) | none | none | medium | mid-day restart replay test on a recorded spool | previous image | loop lag < 1 s on restart, zero drops |
| 3 Deploy isolation | Run-Docker, DeployImages | own collector image/context; restart plan skips capture; rest scoped to app | none | none | low | dry-run plans for every verb | revert scripts | a web/decisions deploy never lists the collector |
| 4 Feed project | compose.yaml | move the collector into `marketmind-feed` (same volume, read-only mounts for readers) | +1 project, same container count | none (same volumes) | medium | off-market cutover, capture-check, one session watched | start the old service definition | `down` of the app project leaves capture running |
| 5 Split consumers | signal_engine strategy/scanner code | strategies read the spool with checkpoints (signals service) | +1 (signals) | checkpoint table | medium | replay equivalence on recorded days | collapse back into one process | capture process holds no strategy code |
| 6 Limiter lanes + resampler | kite_limiter, market_schedule | priority lanes; one resampler | none | none | low | measured waits per caller | config switch off | gap repair wait < 5 s |
| 7 Test policy | hotfix_plan.py selection | default change-area selection; nightly full gate | none | none | low | a week of nightly gates green | re-enable the per-release gate | releases run only the affected tests |

---

## Part 11 — Final recommendation

**Option C wins.**

| Dimension (weight) | A: harden one project | B: 3 projects + NestJS | C: collector project + hardened Python app |
|---|---|---|---|
| Market-data continuity (25) | 3 | 4 | **5** |
| Isolation and integrity (20) | 3 | 4 | **4** |
| Independent deploys (15) | 3 | 4 | **4** |
| Simplicity (15) | **5** | 2 | 4 |
| Signal correctness (10) | 4 | 3 (rewrite risk) | **4** |
| Resource efficiency (10) | **5** | 2 (extra runtime) | 4 |
| Migration risk (5) | **5** | 1 | 4 |
| **Weighted (out of 5)** | 3.70 | 3.20 | **4.35** |

Scores are judgements from the evidence above, not benchmarks.

- **KEEP:**
  - Python/FastAPI and Next.js
  - SQLite with WAL and single writers
  - one KiteTicker, one alert service, one approval path, stop_in_force
  - the front-door privacy layer
  - the architecture guards
  - `mm.ps1` as the one entry point
  - the after-close chain
- **REFACTOR:**
  - `Engine.start` ordering, the tick-drain guard, health semantics
  - checkpoint resume instead of the day replay
  - restart-plan rules, rest scope, MM_NOW in tests only
  - limiter priority lanes, one resampler on market_schedule
  - the browser chime from server facts only
- **MIGRATE:**
  - the collector into its own Compose project and image
  - strategies and scanners into spool readers
  - the per-release full gate to a nightly run with change-area selection by default
- **REMOVE:**
  - the duplicate 08:35 constant and the hard-coded 09:15
  - the second writer of engine.sqlite3
  - extra read-write mounts of replay-data
  - streams counted as reads in page timing
  - `backtest_tail`, which duplicates `backtest_fetch` (T-2071)
- **DEFER:**
  - NestJS / Fastify (no evidence of gain)
  - blue/green (RAM-limited host; decisions and the collector are single-instance by nature)
  - PostgreSQL
  - Redis or any queue
  - cloud
  - streamed option bars until replay-proven (T-1552)

**Is it simpler and faster?** Yes. It adds one Compose project and, later, one service, and removes duplicate logic. The
expected speed gains come from fewer restarts, limiter lanes and less per-request work, not from a new framework. Those
gains are expected, not measured; each has a measurement plan in Part 7.

**Owner decisions needed:**
1. Should a backtest verdict with no figure be held instead of released?
2. Should cash ideas with no proven figure also be paper only?
3. Approve roadmap steps 1–3 as the next work, with no framework change?
