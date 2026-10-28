# B. Deployment, backend choice, blue/green, performance, release controller, test matrix

Reviewer B, 26 Oct 2026 ~20:40 IST, develop HEAD 267f48bc (5 commits after 23159b8a, none touch deploy code).
Read-only: no code/config change, no restart. One `docker ps` + one `docker stats --no-stream` at 20:36 IST (off-market).
Labels: **FACT** (seen in code/logs, file:line), **INFERENCE** (reasoned, not measured), **UNVERIFIED** (needs a check).

---

## 0. Headline findings

1. **FACT — the capture service was restarted twice in today's session by ordinary full deploys.**
   `local-data/deploy-smoke/deploy-log.tsv`: `febb5b00 all DEPLOYED ... deploy/gate` at 10:39 IST and
   `167f62ee all ... deploy/gate` at 14:11 IST. `scripts/market_hours_guard.py` (run with MM_NOW=10:39 / 14:11)
   answers REFUSED (hold 08:15-15:45, OPEN day). The deep scan confirms the effect: one Kite WebSocket connect per start
   "08:45, 10:33, 14:05" and `session_started` replays of 1.16 M / 3.95 M ticks, live-signals blocked 8-27 s, signals
   7-8 min (docs/reviews/2026-10-26-deep-scan-data-signals-ai-web.md:22,30). The full gate for febb5b00 also ran in
   session (gate log: 6m40s, GATE_JOBS=9). The code refuses this three times (scripts/mm.ps1:334, Run-Docker.ps1:119,
   release-gate.sh:53) and the hold fails closed (MarketHoursHold.ps1:72-77), so the guards were bypassed from outside
   (most likely a test clock `MM_NOW` in the caller's environment; UNVERIFIED) and **the deploy record carries no trace
   of the bypass** (lane `deploy/gate`, no reason). This is the single most important deployment defect: requirement 3B is
   violated by our own release habit, not by Docker.
2. **FACT — the live-signals image contains all of `mia/` except web/tests/board** (compose.yaml:559-590, shared
   `source` stage). Any Python change anywhere (orchestrator, tracker, config) gives live-signals and jobs a new image,
   and the T-1707 restart plan then recreates them (DeployImages.ps1:75-93: "new image" -> recreate). So today a
   "decisions-only" release outside the freeze still restarts capture. A web-only commit keeps them only when BuildKit
   reuses cached layers: the context is a `git archive` (Run-Docker.ps1:184), whose file mtimes are the commit time, so
   after a build-cache prune (BuildCache.ps1, 4 GB cap) the layer can differ. INFERENCE; check with
   `docker image inspect` ids before/after a web-only deploy.
3. **FACT — decisions was restarted 9 times in session** (supervisor_started 10:33 ... 15:51;
   deep-scan-decisions.md:94-100): 6 hotfixes + 2 full deploys + 15:51. Each costs warm caches, SSE resyncs, a backtest
   version mismatch (blind share 0 -> 0.37, item 5) and ~60 browser 5xx (deep-scan web item 7). Restarts, not
   language, are today's biggest source of user-visible slowness and lost signal quality.
4. **Verdicts:** keep one Compose project (5A); no NestJS, no Fastify rewrite: better-organised Python (5B); no
   blue/green (5E); fix latency by design changes (Kite history volume, per-request recompute, payload size,
   measurement artefacts), each with a measured baseline below.

---

## 1. Deployment end to end (as built)

| Step | What happens | Where |
|---|---|---|
| `mm gate` | refuses in freeze; WSL `run-gate.sh` -> `release-gate.sh` (guards manifest, all Python suites, vitest 1544, client e2e 218-228 specs / 1177-1201 tests, Windows script tests); evidence `local-data/gate-logs/<sha8>` | mm.ps1:280-288, release-gate.sh:49-72 |
| `mm deploy <sha> [svc]` | needs gate log (or hotfix evidence for one svc, or `-NoGate '<reason>'`); refuses a full deploy in freeze; calls Run-Docker `up -ReuseImages` | mm.ps1:314-338, DeployEvidence.ps1:244-256 |
| Run-Docker `up` | freeze/capture hold (T-1130/T-1487) -> git-archive context `.docker-context/<sha>` -> reuse `marketmind/<svc>:<sha8>` or same-tree twin, else build (decisions + live-signals recipe first) -> volume init -> compose up | Run-Docker.ps1:108-133, 170-225, 436-514 |
| What is recreated | one svc: `up --no-deps <svc>`; full prod: **restart plan** recreates only services that are not running, run another image content, or whose `compose config --hash` differs; `-RestartAll` recreates all | Run-Docker.ps1:500-513, DeployImages.ps1:75-160 |
| `--remove-orphans` | only on full ups (with the restart plan or -RestartAll) and `down`; never on a one-service up. It removes containers of services no longer in compose (e.g. a retired one); it cannot touch live-signals while live-signals is in compose.yaml | Run-Docker.ps1:508,512,516 |
| Smoke + watch | post-deploy-smoke (pages, build stamp), then a 300 s decisions watch; image/SHA mismatch check per covered service | mm.ps1:113-121, 179-238 |
| Auto-rollback | failed smoke/watch -> `Deploy $prev -Reuse` of `last-good.txt` (same service scope) | mm.ps1:248-254 |
| Manual rollback | `mm rollback [sha] [svc]` only to a smoke-passed commit (`good-history.txt`); one service allowed in freeze, full rollback refused in freeze | mm.ps1:340-362 |
| Cleanup | after every good deploy: Daily-Cleanup `-KeepRollbackShas 2 -KeepImageHours 0` (running images + one earlier good commit), build cache to 4 GB, contexts keep current + 1 | mm.ps1:239-245, Run-Docker.ps1:216-220 |
| Hotfix lane | `mm hotfix <sha> <svc>`: hotfix_plan refusals (more than one service, compose/Docker/deploy files, locks, migrations, `mia/config`, shared MIA code, uncovered file) -> changed-area tests -> one-service deploy + that service's smoke pages + auto rollback; capture services not hotfixable | hotfix_plan.py:1-60, 95-130; services.json; mm.ps1:363-383 |
| Watchdog | every minute (Windows task): unhealthy 3 runs -> `docker restart`, budget 3/h, then handover; **no capture exemption for automatic healing** (correct for a failed collector, but it is the only "recovery procedure" and it is not separately controlled) | watchdog.py:216-250; owner restarts guarded in session (watchdog.py:712-790) |
| Rest cycle | after the after-close chain: `Run-Docker -Action down` + stop Ollama; `mm start` brings everything back (all containers "not running" -> all recreated) | rest_cycle.py:5-16, 131-156 |
| Image tags | `marketmind/<svc>:prod` + `:<sha8>`; dev stack `:dev`; four API services share one recipe (same layers) | compose.yaml:19-35, DeployImages.ps1 |

Facts of the day: gate wall time 3m03s-6m40s on the last five gates (client e2e is the critical path: 316 s wall,
1026 CPU-s; orchestrator 6 shards 258 s). 12 deploy rows on 26 Oct (deploy-log.tsv). All prod containers were created
at 20:01 IST by the post-rest start (docker ps).

Other deployment observations:
- **FACT** compose `depends_on: condition: service_healthy` (web on 4 APIs, decisions on server+market-data,
  live-signals on server+market-data, jobs on decisions+market-data; compose.yaml:167-171, 427-429, 630-632, 770-772)
  matters only on a cold start; every deploy uses `--no-deps`, so a recreate of server never cascades to live-signals.
- **FACT** mem_limit sum of the prod stack = 14.3 GB (web 0.5, server 1, decisions 4, trades 0.19, market-data 0.64,
  live-signals 1, jobs 6, ai 1) against a 14 GB WSL VM, plus the dev stack's own limits. Limits are caps, not use, but
  jobs (6 g) + decisions (4 g) + a gate (MemoryMax 6G, ops.conf) can overcommit the VM together.
- **FACT** the dev stack runs next to prod (6 containers, ~645 MiB at 20:36), including `marketmind-dev-live-signals`.
- **FACT** no deploy row records which services the restart plan actually recreated (only `all`); the plan line is
  printed to the console only (Run-Docker.ps1:506). Evidence of "capture kept" therefore has to be dug out of logs.

## 2. 5A — one Compose project vs three projects on one engine

| Aspect | One project (today) | Three projects, same engine |
|---|---|---|
| DNS | service names resolve on shared networks | only via an `external: true` shared network; names must stay unique across projects |
| Networks | `backend` internal + per-egress networks (compose.yaml:868-892) | the shared network must be created outside compose and declared external in all three; no gain in isolation (same bridge) |
| Volumes | named `<prefix>-<key>` via data-volumes.json | same volumes declared `external`; ownership unchanged (Docker has no per-project ACL) |
| Health deps | `depends_on: service_healthy` works | **does not work across projects**; startup order becomes a script's job |
| Names / images | `container_name` already explicit, images already role-named | unchanged |
| Scripts | Run-Docker/DeployImages/Services/watchdog/go_no_go key on one `com.docker.compose.project` label | every label filter, restart plan, cleanup, watchdog, snapshot, morning check must learn 3 projects |
| Protection | a mistaken `docker compose up` without service names could recreate capture | a mistaken `down` in the app project cannot touch the capture project: **this is the only real gain** |

**Verdict: organisational, not a protection boundary.** All projects share one daemon, one VM, one memory pool,
one network namespace and the same volumes; a daemon hang, a VM OOM or a `docker system prune` hits all of them
equally. The failure that actually happened today (capture restarted by a deploy) is prevented by a rule in the
release entry point, not by a project boundary. Recommendation: keep one project, and make capture protection a
hard property of the tool: (a) a separate capture image whose context is only `signal_engine/`, `batch_scheduler/`
and the shared modules they import, so app changes never change its image; (b) Run-Docker never puts a capture
service in an `up` list unless the action is `deploy-collector` (outside the freeze, typed confirmation); (c) the
freeze bypass leaves a mandatory reason in deploy-log.tsv. A second compose project for the collector is acceptable
later only if (a)-(c) prove insufficient.

## 3. 5B — is NestJS justified?

Measured from code: Python services 101 k lines outside tests (orchestrator 56.9 k, server 30.1 k, signal_engine
11.8 k, trade_tracker 8.1 k, insight_data 6.0 k), about 369 routes (orchestrator 159, server 134, insight_data 36,
tracker 27, signal_engine 13). Handlers are mostly `async def` (orchestrator api.py 59 async / 7 sync; tracker 18/2;
insight_data 28/1) with 285 `to_thread`/`run_in_executor` offloads in orchestrator. The Next.js front door is thin:
one route table (front-door-routes.json, 50 lines), front-door.cjs (75), middleware.js (95), 9 route handlers; three
proxy prefixes rewrite straight to the Python services. There are no shared types between Next.js and Python today;
contracts are guarded by tests.

Where the time goes (measured):

| Symptom (owner list / probe) | Measured | Cause | Language-bound? |
|---|---|---|---|
| History read 2.5 s, Server History 921 ms, Desk history 1.3-3.4 s in session | probe 26 Oct 05:57Z: chart history 3389 ms; T-1976: historical 150 req/min = 2.5/s limiter target (settings_registry.yaml:6629 `limit_per_second 3.0, target 2.5`), 58.9 s waited per minute | Kite's 3 req/s cap, saturated by decisions candles; plus the nightly 450-day refetch for ~710 symbols (T-2053, fixed 6e937103) | No: call volume |
| ATM signals 2.8 s | direct API 298-574 ms in session, 5260-5334 ms inside the page (probe 04:27Z/05:57Z/08:59Z) | `atm_api.py:166-175`: `async def` recomputes every symbol's model and OTT on each request on the event loop, no cache; concurrent page reads queue behind it | No: per-request recompute on the loop |
| Desk monitor build p50 1.24 s, max 6.4 s | 175 `monitor_build_slow` lines; annotate.row.card_facts 0.64 s mean (max 11.9 s), backtest 0.57, sizing 0.48 (deep-scan-decisions.md:97-101) | per-row annotation work; already a one-writer snapshot served in 26-76 ms (router.py:2241-2266) | No: per-row recompute |
| Inbox 1.3 s | API 111-178 ms but 637-772 KB body in session; monitor 174-852 KB | payload size, parsing and transfer on phones | No: payload design |
| Trades page 16.8 s, slowest read 776 ms | probe 05:57Z: /personal-trades settled 13.6 s with slowest read 303 ms | the page's busy period, not one read: sequential/polled reads (personal-poll 5 s active) keep it "busy" | No: page design / measurement |
| Stream 9.8 s, Charts 44 s | page-timing.js:28,82-90 counts every same-origin `/mia-backend/` resource, so a closed SSE connection is recorded as a "read" lasting its lifetime and extends the busy period (settle quiet 1 s, max observe 60 s) | **measurement artefact** | No |
| Board read 8 s | server `/development/board` from BOARD/board.json (route table line "T-1283") | whole-board parse per request (INFERENCE) | No |
| Positions 500 ms | trades positions 157-629 ms | tracker reads + decisions enrichment (INFERENCE) | No |

**Verdict: latency is design-bound, not language-bound.** Every measured slow path is Kite rate limits, recompute
per request, big payloads, restarts or a measurement artefact. NestJS would add a third runtime (Node API next to
Next.js and Python), duplicate the domain logic that must stay in Python (risk, strategy, replay share code with the
backtests), and fix none of the causes above. Fastify alone has the same problem. **Recommendation: better-organised
Python** — keep FastAPI; enforce the rules that already exist (no CPU work in `async def`, cached snapshots for
computed reads like atm-signals, lean views/ETags like monitor's for inbox, one Kite history demand planner). Shared
types: generate TypeScript types from the FastAPI OpenAPI schemas for the few hot contracts if desired; no rewrite.

## 4. 5E — blue/green vs targeted replacement

Host facts: WSL 14 GB, prod used ~2.2 GiB off-market (docker stats 20:36: decisions 530 MiB, jobs 599, server 282,
ai 231, market-data 186, live-signals 140, web 112, trades 84) plus the dev stack ~645 MiB; gates are capped at 6 GB.
- web: a second Next.js container is ~110 MiB; the gain is sub-minute downtime. SSE already reconnects with
  Last-Event-ID and back-off (desk-poll.js:281-322). A switch would need a reverse proxy (new component) or port swap
  logic. **Not worth it**; T-2069 (one retry of an idempotent GET on connection refused) covers most of the 5xx seen.
- decisions: blue/green is unsafe: it is a stateful single writer (orchestrator SQLite, supervisor, alert writer,
  stream leases). Two copies means two writers or a complex hand-over; the 9 restarts problem is solved by restarting
  less (batched releases, hotfix only for real breakage) and by faster warm start (T-2067 for live-signals' replay).
- collector: never blue/green (one Kite WebSocket per API key).
**Verdict: targeted container replacement (today's T-1707 plan) plus fewer restarts.** Add blue/green for web only if
measured web downtime per deploy stays above an agreed budget after T-2069.

## 5. Section 8 — performance plan (measured baselines only)

| # | Baseline (measured) | Bottleneck | Change | Measure | Risk |
|---|---|---|---|---|---|
| P1 | 2 capture restarts + 9 decisions restarts on 26 Oct; replays of 1.16 M / 3.95 M ticks; signals paused 7-8 min | deploys in session | enforce the freeze in the entry point with a logged reason; capture image decoupled from app code; batch hotfixes | count `session_started` / `supervisor_started` per session (target capture 1, decisions 1) | low |
| P2 | historical 150/min at the 2.5/s target, 58.9 s waited/min; quotes 41-45/min waited 38-45 s/min (T-1976) | decisions candle demand + nightly refetch | one history demand planner in market-data: de-duplicate same (symbol, interval, range) requests, serve from server-candles store, refetch only missing tail; T-2053 already halves the evening scan | `market_data_requests` per caller per minute; waited_s | medium (bar freshness) |
| P3 | option-quotes p50 1.65 s, 2,664 REST /quote calls (T-1967) | WATCH_LEASE_S 30 < reader cadence | lease 330 s (in review) | ratio stream-served / REST | low |
| P4 | atm-signals 298-574 ms direct, 5.3 s in page | per-request recompute on the event loop | compute once per new chain snapshot, serve cached; or `to_thread` | probe apiReads + in-page read | low |
| P5 | monitor build p50 1.24 s, card_facts max 11.9 s | per-row annotate | cache per-row facts by (idea, quote version); profile card_facts | `monitor_build_slow` stage timings | medium |
| P6 | inbox body 637-772 KB, monitor 174-852 KB in session | payload | lean list view + detail on demand (monitor's T-602 pattern), ETag/304 | probe bytes, phone LCP | low-medium (UI contract) |
| P7 | "Stream 9.8 s", Charts 44 s | perf capture counts SSE as reads | exclude `text/event-stream`/EventSource entries and long-polls from reads and busy period; report streams separately | rerun probe; Charts settled time | low (measurement only) |
| P8 | live-signals blocked 8-27 s at session start after restart | sync `collector.recover()` on loop (T-2067) | chunked replay yielding to the loop | blocked time at `session_started` | medium |
| P9 | gate 3-7 min, client e2e 1026 CPU-s on the shared VM | full suite per release | change-impact selection (section 7) | gate CPU-s per release | low if guards stay mandatory |

In-session container memory was not measured in this review (only an off-market snapshot); a per-minute docker stats
sample during the session (watchdog already runs every minute) would give the baseline for the jobs 6 g / decisions 4 g
caps. Not measured either: SQLite lock waits, event-loop lag (add a loop-lag probe per service before optimising).

**Can the current architecture become fast enough by removing duplicate processing and coupling? Yes**, per the table:
none of the measured causes needs a new runtime or a new service.

## 6. Section 10 — release controller (one command, ten verbs)

Keep `scripts/mm.ps1` as the only entry point; reshape its verbs around service groups from services.json (add a
`group` field: ui=web; app=server,decisions,trades,market-data; ai=ai; collector=live-signals,jobs; research=jobs batch).

| Command | Does | In freeze |
|---|---|---|
| `mm status` | running SHA per service, image id vs last-good, health, capture health (ticks/min, last bar), freeze state | always |
| `mm deploy ui <sha>` | web only, impact-selected checks, smoke of web pages | allowed (hotfix-style evidence) |
| `mm deploy app <sha> [svc]` | named app services only, never collector | one service only, with evidence |
| `mm deploy ai <sha>` | ai only | allowed |
| `mm deploy collector <sha>` | live-signals/jobs; refused in freeze **with no override flag**; typed confirmation; capture check before/after | refused |
| `mm rollback <svc|group> [sha]` | commit-tagged images of a smoke-passed SHA | app/ui/ai one service |
| `mm verify capture` | ticks flowing, bars final, spool lag, WS connects today (read-only) | always |
| `mm recover collector` | the separate, logged procedure for an already-failed collector (owner-confirmed) | allowed only when unhealthy |
| `mm gate [--area]` | full gate (nightly / release) | refused |
| `mm release` | full gate on develop SHA -> deploy app+ui (collector only if changed and outside freeze) -> live check -> push + PR | refused |

Rules the controller enforces: a full `up` never includes a capture service unless the verb is `deploy collector`;
every row in deploy-log.tsv lists recreated and kept services; any clock override (MM_NOW) refuses a prod deploy.

Option comparison: (1) single project + selective deploy = today, keep; (2) multiple projects = organisational only
(section 2); (3) single project + release controller = **recommended**, it is mostly existing code regrouped;
(4) blue/green = no (section 4).

## 7. Section 11 — change-impact test matrix

Today: one full gate per release (all suites, 1177-1201 e2e tests, 3-7 min, 9-16 jobs); dev gate = syntax + guard
manifest (tests/guards.txt, 48 entries, budget 60 s; dev-gate.sh:63-101); hotfix lane = changed-area selection
(hotfix_plan.py select_python/select_web via import graph).

| Change class | Mandatory | Optional | Periodic (nightly/off-market) |
|---|---|---|---|
| UI-only (mia/web components/pages) | syntax, guards manifest, vitest of import-reached files, e2e specs reaching the changed route (hotfix_plan.select_web), web smoke; live check on devices | full vitest | full client e2e (228 specs) |
| API-only (one service routes) | that service's tests importing the changed module + contract (timing-marked) files; front-door route guard (t1575); smoke of its pages | consumer web specs | full service suite |
| Application workflow (orchestrator ideas/inbox/alerts flow) | orchestrator selected tests + replay-a-day for the touched family; backtest fingerprint check | other shards | full orchestrator 6 shards + replay_lab |
| Alert notification | alert-quality gate tests (fail closed), dedupe/one-writer tests, alert history | web alert specs | full |
| Personal trades | trade_tracker suite (326 tests, 2m39s), tracker contract tests, positions smoke | | full |
| Trading strategy / config ideas.yaml | strategy + replay/backtest regression for the affected families, settings-registry citation guard, backtest version | | full replay |
| Market-data readers (insight_data) | insight_data suite (290, 14 s), Kite gateway guard (read-only allowlist), limiter tests | | full |
| Collector (signal_engine, batch_scheduler) | signal_engine suite (897), restart-over-recorded-store test, sandbox-no-Kite guard; deploy outside freeze only | | soak on dev mirror |
| Shared config/contracts (mia/config, owners.yaml, settings registry, shared modules) | full Python suites of every importer (graph), architecture lane | | full gate |
| Storage migration | migration + rollback test on a copy of the volume, backup verify, restart-mid-session test | | restore drill |
| Docker/release tooling | Windows script tests (deploy/docker/tests, 98 s), ops policy + go/no-go (639), docker context check, `rollback -DryRun` | | full gate |

Keep: tests/ops/architecture guards and the guard manifest on every push (never weakened); hotfix_plan selection
(promote it from "market-hours lane" to the default selector for every change); post-deploy smoke + decisions watch;
docker context check; gate cache (gate-cache.sh) and per-suite stamps. Change: release gate = union of the impact rows
for the release's diff + guards, with the full gate moved to a nightly off-market run on develop (its result gates the
next main PR, not every deploy); client e2e split by route so a Desk-card change runs its route's specs only; the
"release gate PASSED ... safe to push develop and main" verdict should name what was skipped. Retire: running every
Python suite for web-only diffs; the `deploy/gate` lane label when the gate ran under a clock override; any check that
duplicates another (gate already de-duplicated per owner 24 Oct). Never relax: alert-quality fail-closed gates, broker
read-only allowlist, risk/eligibility tests, collector continuity tests.

## 8. Facts vs intentions (summary)

- Intention (CLAUDE.md, T-1130): capture never restarted in session. Fact: restarted at 10:33 and 14:05 on 26 Oct.
- Intention (T-1749): web-only commit leaves Python images byte-identical. Fact: only with a build-cache hit (UNVERIFIED
  after prune).
- Intention (T-1707): unchanged services keep running. Fact: true per image content; but capture shares app code, so any
  Python change recreates it.
- Intention: hotfix lane is one service. Fact: enforced (DeployEvidence.ps1:231, hotfix_plan refusals).
