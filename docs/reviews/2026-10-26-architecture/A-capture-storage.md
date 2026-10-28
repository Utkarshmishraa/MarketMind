# A. Market-data capture, protection boundary and storage (brief sections 3, 5C, 5D, 6, 9)

Read-only review of `develop` HEAD 267f48bc (26 Oct 2026). Compared with 23159b8a: the 5 commits in between change only
docs, the board and `deploy/docker/DeployImages.ps1` (the restart-plan "not running" fix, 043c30bc). Nothing in
`mia/signal_engine`, `mia/insight_data` or compose changed, so every code finding below holds for both commits.
Evidence sources: code (file:line), `local-data/deploy-smoke/deploy-log.tsv`, `local-data/docker/watchdog/rest-log.jsonl`,
board rows T-2067 / T-1976 / T-2053 / T-1967. No container, prod DB, volume or secret was touched.

"Implemented" = what the code does. "Intended" = what a comment/doc/services.json says.

---

## 1. The capture path as implemented (5C)

Everything runs in ONE Python process (`python -m signal_engine`, container `live-signals`), ONE asyncio event loop plus
the Twisted reactor thread of `KiteTicker`. HTTP API, capture, bar building, strategies, research and alert delivery
share that loop.

| Step | Where (file:line) | What it does | Thread |
|---|---|---|---|
| Broker session readiness | `collector.py:98-118` `read_credentials` (file `SERVER_KITE_ENV_FILE=/var/lib/mia/insight-session/session.env`, written by `server`, compose.yaml:200; read-only bind compose.yaml:623-628) | re-read on every (re)connect (`_supervise` collector.py:891) | loop |
| | `service.py:365-375` `_credential_ready` = sync `httpx.get(market-data/health)` | used by `start_session` (554) and `_maybe_rewarm` (388) | loop (blocking, 3 s timeout) |
| Engine start | `service.py:215-277` `Engine.start` | probe packages, load universe, StateStore (`state/engine.sqlite3`), ParquetStore, SpoolWriter, ResearchLab, scanner, Gateway, KiteTickerAdapter, Collector | loop |
| Ticker init | `collector.py:304-355` `KiteTickerAdapter.start` | `KiteTicker(reconnect=True, max_tries=50, max_delay=5)`, `connect(threaded=True)` | reactor |
| WS callbacks | `collector.py:320-353` | `on_ticks` -> `Collector._on_tick`; connect/close/error -> `_on_state` (pending list); `on_order_update` -> ring buffer | reactor |
| Tick queue | `collector.py:603` `queue.SimpleQueue`, cap `max_queue=50_000` ticks (577, not configurable in yaml) ; overflow drops OLDEST batches (683-691) and records a per-token range (693-708) | reactor |
| Drain + durable spool | `collector.py:1118-1179` `_drain_once`: validate, `spool.append_many` (1160) BEFORE sink, then `sink(t)` per tick (1175), then `spool.ack(seq)` (1177) | loop, every 50 ms (`run` 1181-1195) |
| Spool format | `spool.py:144-233` `SpoolWriter`: `spool/YYYY-MM-DD/ticks-HH.ndjson`, per-day seq, flush per batch, fsync every 1 s, `ack` file via atomic replace on every drain | loop |
| Tape window | `spool.py:237-261` `tape_open` (T-1606): only session-window ticks are spooled | loop |
| Candle generation | `service.py:914-1003` `on_tick` -> `BarBuilder` -> `_on_1m` -> `_release_join` (index waits for FUT volume) -> `TimeframeStack` -> `_dispatch` 5m/15m/60m | loop (inside the drain) |
| Quiet-minute close | `service.py:1090-1107` `_tick_loop` (every TICK_LOOP_S) | loop, no try/except |
| Option subscriptions | price watch `collector.py:904-934` `want` (lease `WATCH_LEASE_S=330`, line 49, T-1967); bar leases `collector.py:937-985` `lease_bars` (ttl 300 s, `config/signal_engine.yaml` leases.ttl_s), renewed by decisions `orchestrator/ideas/stream_leases.py:93-103` each fast pass; subscription diff applied in `_apply_watch` 1014-1034; pinned universe never unsubscribed (T-1314, 647) | loop -> reactor via `callFromThread` (371-380) |
| Gap detection | WS loss: `GapTracker` 533-566 via `_apply_states` 818-851; stale socket watchdog (`stale_after_s=10`) 880-889; queue overflow -> `_flush_overflow` 710-760 | loop |
| Gap repair | `service.py:723-768` `_on_gap` -> `_backfill` (REST 1m candles through market-data `/api/market/historical`, `_fetch` 640-646) ; single-minute WS gaps are NOT refilled (745-760); leased contracts get a hole, no refill (821-841) | loop (async task) |
| Recovery replay | `service.py:590-594` `start_session` -> `collector.recover(self.on_tick, day)` (collector.py:1200-1209) replays the WHOLE day's spool from seq 0, synchronously | loop (blocking) |
| Checkpoints | `spool.ack` (spool.py:217-225) is written but never used on restart: `recover` is called with `only_unacked=False` (service.py:592). Bars: Parquet `bars_1m` flushed every 5 min (`flush_bars` 625-637) ; ticks compacted to Parquet at end of session (`end_session` 603-613, `store.compact_ticks` store.py:144-221, verified row counts) ; `clean_spool` T-1551 (615-623, spool.py:331-369) | thread |
| Signal generation | `service.py:1046-1084` `_on_5m` -> `research.on_5m` (observe-only) and `state.step` (EMA44 family, off unless `rules.enabled`) -> `state_store.record` (sync SQLite on the loop) | loop |
| Alert forwarding | `gateway.py:100-147` POST to `decisions` (`_STACK_SERVICE_HOSTS`), retries on 5xx/network, STALE after `max_signal_age_min`, result stored in engine.sqlite3. No durable outbox: a FAILED delivery is never retried later | loop |
| HTTP APIs | `service.py:1306-1506`: `/health /state /signals /research /scanner /indicators/{s} /bars/{token} /leases (GET/POST) /orders/updates /orders/stream /ticks/latest /ticks/stream` + user_rules | loop (some `to_thread`) |
| Readers of the HTTP API | decisions (`/bars`, `/leases`, ticks), market-data (`SIGNAL_ENGINE_URL` option quotes, compose.yaml:504), trades (`/ticks/stream`, `/orders/stream`), jobs | - |

Start-up dependencies (implemented):

* compose.yaml:630-632 `depends_on: server: service_healthy, market-data: service_healthy`. A `docker compose up` that
  includes live-signals will not start it while server or market-data is unhealthy. Run-Docker uses `--no-deps` for
  service and plan-based ups (Run-Docker.ps1:501, 508), so the dependency bites on full `up` / `mm start` / Docker restart.
* Runtime: warm-up and every gap refill need market-data (HTTP) -> Kite REST through the shared limiter; credential
  readiness needs market-data `/health`; the Kite token needs server's login file; option-contract bar leases need
  decisions to renew them every <= 300 s. Circular runtime link: market-data reads quotes from live-signals and
  live-signals reads history from market-data.
* `services.json` marks live-signals `capture: true` (and jobs `capture: true`, although jobs' "recorder"
  `replay_lab/tools/live_session_recorder.py` only polls the Orchestrator inbox; it is not market-data capture).

Extraction boundary (minimal, reuses the existing pipeline): `KiteTickerAdapter + Collector + SpoolWriter + tape
window + GapTracker + leases/watch + ticks/latest, ticks/stream, orders/*, leases` = the protected capture process.
Everything from `sink` onward (`Engine.on_tick`, bar building, scanner, strategies, research, gateway, `/bars`,
`/indicators`, `/scanner`) becomes a consumer that tails the spool by seq (the `ack` file already exists; it needs one
ack per consumer). The only shared contract is the spool record format (spool.py:7) and the seq/ack files.

---

## 2. Re-verification of earlier findings

| # | Finding | Status | Evidence (file:line) |
|---|---|---|---|
| 1 | `Engine.start()` returns early when optional research init fails | **Confirmed** | service.py:245-252: on a ResearchLab exception it `return`s BEFORE `self.universe`, runtimes, scanner, gateway, port and `self.collector` are built. `disabled` stays False, so `run_background` (279-285) starts the loops: `_collector_task` hits `None.run` and loops `collector_task_failed` every 5 s forever (287-296); `start_session` dies on `self.collector.recover` (592). Result: no ticker, no capture, while the container stays healthy (see 2). Trigger: an invalid `config/research_strategies.yaml` or ledger. |
| 1b | (new) Storage init failure | **Confirmed** | service.py:237-244 sets `disabled=True` but does not return; collector is still built with `spool=None`; `run_background` then starts nothing. Capture fully off, HTTP 200. |
| 2 | `/health` HTTP 200 while collection is disabled | **Confirmed** | service.py:1310-1314 always returns a dict (200); health.py:44-123 puts DISABLED/DEGRADED only in the body. Compose healthcheck (compose.yaml:633-638) is `urlopen` = any 2xx is healthy. Watchdog `decide` (watchdog.py:236) acts only on Docker `unhealthy`. With finding 1, off-session the body even says READY (collector None -> no reasons). |
| 3 | Blocking `collector.recover()` at session start | **Confirmed** (ticket T-2067 TODO) | service.py:590-594 calls it synchronously on the loop; collector.py:1200-1209 replays from seq 0 (`only_unacked=False`). Live 26 Oct: 1.16 M ticks / 8 s at 10:41, 3.95 M / 27 s at 14:13 (T-2067). During the replay nothing drains the tick queue, no HTTP request is answered (Tracker `ReadTimeout`s), and the warm-up before it is serial per symbol (start 10:33 -> session_started 10:41). Linear growth: a 15:20 restart would block ~40 s. |
| 4 | Tick-queue overflow drops tick batches | **Confirmed, partially mitigated** | collector.py:577 (`max_queue=50_000`, hard-coded), 683-691 drops the oldest batch. Drops happen BEFORE the spool, so dropped ticks are lost from the tick tape for good; T-1174 (693-760) turns them into a gap and refills the 1m BARS by REST, never the ticks. Leased option contracts get a hole only (service.py:821-841). Whether 26 Oct's replays overflowed: **needs runtime evidence** (`/health` queue.dropped, `queue_overflow` events). |
| 5 | Collector start depends on `server` and `market-data` | **Confirmed** | compose.yaml:630-632. Plus runtime dependence (section 1). |
| 6 | Shared Python build contexts | **Confirmed** | compose.yaml:23 and 563-564: every Python image is built from the whole `mia/` folder; the source stage only drops web/tests/BOARD (30-33, 566-569). jobs reuses the live-signals recipe (656). Any change in orchestrator/, config/, insight_data/ ... gives live-signals a new image content id, so the T-1707 restart plan (DeployImages.ps1:75-105, "new image") recreates live-signals on nearly every full deploy. |
| 7 | Capture-service protections (freeze, watchdog `session_guarded`, hotfix lane) | **Partially fixed** | Present: Run-Docker.ps1:110-131 refuses full up/down and capture services in the freeze; mm.ps1:334/359 refuses full deploy/rollback; hotfix lane excludes capture (Services.ps1:12); owner restarts need `confirm_in_session` (watchdog.py:721-722, 783). Holes: (a) `-AllowInSession -Reason` skips ALL capture checks (Run-Docker.ps1:117 wraps the capture refusals) - an ordinary override, not a separate recovery procedure; (b) `MM_NOW` (a test clock) is honoured by the production hold rule (`scripts/market_hours_guard.py:71`), so a set env var silently opens the freeze; (c) the automatic watchdog heal (`decide`, watchdog.py:216-250) restarts an unhealthy live-signals in session with no capture guard; (d) deploy-log.tsv shows two FULL deploys in session on 26 Oct (10:39 febb5b00, 14:11 167f62ee, lane `deploy/gate`) that recreated live-signals (T-2067 restarts 10:33, 14:05) - owner-approved per memory, but the log row does not record the override used: **how they passed the freeze needs runtime evidence**. |
| 8 | `rest_cycle.py` stops the full stack incl. live-signals | **Confirmed (by design, after close)** | rest_cycle.py:271 runs `Run-Docker -Action down` -> `docker compose down --remove-orphans` (Run-Docker.ps1:516): every container is removed. rest-log.jsonl: `2026-10-26T14:22:10Z` (19:52 IST) `docker_down_exit 0`. Refused inside the freeze (rest_decision 145-146). Consequences: (i) nothing restarts on its own: `restart: unless-stopped` cannot help removed containers, the watchdog heals nothing while the resting marker exists (watchdog.py:1257-1263), so capture next morning depends on a person running `mm start`; (ii) `mm start` re-ups with `-AllowInSession` (rest_cycle.py:317-318), i.e. it uses the override path at any hour. |
| 9 | Batch completion vs critical batch success | **Confirmed** | chain.py:100 `done = counts["not_run"] == 0`; FAILED, TIMEOUT, DEFERRED and SKIPPED all count as done. rest_decision (rest_cycle.py:152-156) rests on `done` regardless of `verdict` (FAILED/INCOMPLETE). A failed archive/backup/compaction job is followed by stack shutdown with no retry slot. |
| 10 | Data-volume ownership | **Partially fixed** | T-1640 made jobs-state single-writer and orchestrator/tracker read-only for jobs. Still multi-writer: `replay-data` RW in decisions (compose.yaml ~416), market-data (529-533), live-signals (612-616), jobs (745-749); `insight-data-state` RW in market-data and jobs (740-744); `engine.sqlite3` (live-signals' DB) is written by the jobs batch `signal_outcomes` (batches.yaml:160-164, outcomes.py:239) and read by decisions (strategy_register.py:255-258). data-volumes.json lists an `owner` uid, not an owning service. |
| 11 | Historical Kite API contention | **Confirmed** (T-1976 TODO; T-2053 IN REVIEW 6e937103 fixes the 16:05 refetch only) | One limiter for all services (kite_limiter.py:1-15, flock FIFO, no priority). Live 26 Oct: historical pinned at the 2.5/s target, ~59 s waited per minute, 1044 of 1271 calls from orchestrator-candles. The engine's warm-up and gap refills (service.py:640-646 -> market-data) wait in the same queue, so a capture gap's repair is delayed by research/candle reads. |
| 12 | Option watch-lease expiry (T-1967, 330 s) | **Fixed for the price watch, residual for bar leases** | collector.py:43-49 `WATCH_LEASE_S=330`. Residual: bar leases still end after 300 s without a renewal (signal_engine.yaml leases.ttl_s; collector.py:1000-1012) and renewals come only from decisions' fast pass (stream_leases.py), so a decisions outage > 5 min stops the option tick tape (capture depends on decisions). Stale comment `service.py:1509` ("lease is 30 s"). |
| 13 | Option candles default to `kite_history` | **Confirmed** | config/ideas.yaml:346 `option_bars_source: kite_history`; bar_source.py:88-92 falls back to it. |
| 14 | Orchestrator memory growth | **Partially fixed / needs runtime evidence** | compose.yaml:309-311 `MALLOC_ARENA_MAX=2` (T-1420), `mem_limit 4g` (437). No code evidence of an unbounded structure was in scope here; needs RSS samples over a full session. |

---

## 3. Section 6 failure table (current behaviour from code)

Data-loss legend: TAPE = ticks lost from the tick tape (unrecoverable; Kite has no tick replay), BARS = minute bars
refillable from Kite REST, NONE.

| Scenario | Current behaviour | Proposed behaviour | Data-loss risk | Necessary fix | Offline test |
|---|---|---|---|---|---|
| NestJS deployment | No NestJS service exists in compose (n/a today) | Separate compose project; capture never in its graph | NONE | keep capture out of its build/compose | compose graph test: capture has no depends_on |
| Next.js (web) deploy | `--no-deps` single service; live-signals untouched (Run-Docker.ps1:501) | same | NONE | - | existing T-1707 plan tests |
| Python quant (decisions) deploy | hotfix lane, `--no-deps`; live-signals untouched. But decisions down > 300 s ends bar leases | lease renewals owned by capture-side config, ttl >= 15 min, or leases persisted | TAPE (option contracts) if > 5 min | longer ttl or capture-owned lease list | fake clock: no renew for 6 min -> lease still held |
| Full-stack deploy | Out of session: live-signals recreated whenever its image changed, which is nearly always (shared context). In session: refused unless `-AllowInSession`/`MM_NOW` | capture image built from capture-only paths; full deploy never touches capture project | TAPE for restart minutes (10:33, 14:05 on 26 Oct) | split build context; capture in its own compose project | image content id unchanged when orchestrator/ changes |
| Compose restart / `docker compose down` | `down --remove-orphans` stops/removes all (Run-Docker.ps1:516); refused in freeze | capture project separate; `down` of app project cannot reach it | TAPE if in session (guarded) | separate project | dry-run test of compose project names |
| `--remove-orphans` | In one project, a service renamed/removed elsewhere removes orphans of the same project (incl. a renamed capture service) | separate project | TAPE | separate project | - |
| Rollback | `mm rollback <sha> <service>` in session allowed for good SHAs (DeployEvidence.ps1:240-242); live-signals can be rolled back in session only via override. Schema newer than code is refused by sqlite_migrations (see 9) | capture rollback only off-session | NONE/BARS | rollback refuses capture in session | hold-rule test |
| Shared image change | see full deploy | - | TAPE | split context | - |
| Shared compose config change | config hash differs -> recreate (DeployImages.ps1:75-105); `x-python-defaults` / `x-python-environment` anchors are shared, so an edit for decisions recreates live-signals | capture service defined without shared anchors | TAPE | own anchors/project | config-hash test per service |
| Shared network change | `backend`/`kite-egress` shared; network change recreates all attached containers | capture own network for its consumers | TAPE | - | - |
| Credential file update (new Kite login) | file re-read only on (re)connect (collector.py:891); a new login invalidates the old token -> 403 -> `session_invalid` -> retry every 60 s (`session_retry_s`, 578) | watch file mtime, reconnect at once | TAPE up to 60 s | mtime watch | fake creds change -> reconnect < 5 s |
| Kite auth restart / token expiry | `session_invalid`, retry 60 s in window (860-863); /health DEGRADED | same + alert | TAPE until login | - | existing |
| REST API failure (market-data down) | warm-up/backfill fail -> symbols stay `gap_pending` (no signals); capture continues; `_credential_ready` blocks loop 3 s per call (service.py:372) and `_maybe_rewarm` calls it every 10 s while armed | non-blocking async readiness | NONE (capture) / signals paused | async httpx | fake slow market-data: drain latency < 100 ms |
| Historical provider throttling | shared FIFO limiter; engine refills wait behind orchestrator-candles (T-1976) | priority class for capture repair, or capture-owned history budget | BARS repair delayed | limiter priorities | limiter test: capture family served first |
| AIAD failure | no link to capture | - | NONE | - | - |
| Background job failure (jobs) | jobs writes engine.sqlite3 (`signal_outcomes`) and replay-data; a runaway jobs task can fill disk / hold a SQLite write lock (busy_timeout 30 s, state.py:191) while `state_store.record` runs on the loop | jobs never writes capture stores | TAPE if loop stalls > queue time | move signal_outcomes to jobs-state | lock-holder test: drain continues |
| CPU exhaustion | cpus: 2 for live-signals; GIL shared by reactor thread and loop; heavy loop work (replay, warm-up) delays reads | capture process does no strategy work | TAPE (overflow) | process split | load test with fake ticker |
| RAM exhaustion / WSL pressure | sum of mem_limits = 14.3 GB (web .5, server 1, decisions 4, trades .19, market-data .64, live-signals 1, jobs 6, ai 1) vs WSL 14 GB: overcommitted; no `oom_score_adj` on live-signals | `oom_score_adj: -800` on capture, jobs limit lowered in session | TAPE | compose tweak | compose lint |
| Disk full | `append_many` raises -> `tick_persist_failed` -> `run` stops the WS port, restarts after 5 s (collector.py:1158-1164, service.py:294-296), the drained batch is lost; loops forever. `disk.low` (500 MB) only blocks signals (service.py:1016) | spool on a reserved volume; refuse non-capture writers at low disk | TAPE | reserved space, alert | fake ENOSPC: port not restarted, ticks buffered |
| SQLite locking | engine.sqlite3 writes (record, save_signal) sync on loop with 30 s busy timeout; jobs is a second writer | single writer | TAPE if stall | see above | - |
| Durable spool backlog | spool is write-ahead in the drain; backlog = in-memory queue only | - | TAPE on overflow | bigger, configurable queue; spool before parse | overflow test exists (T-1174) |
| Tick-queue overflow | drops oldest (683-691), bars refilled by REST | spool in reactor thread (append-only, cheap) so nothing is dropped before disk | TAPE | move append before queue | burst test |
| WebSocket reconnect | KiteTicker auto-reconnect (5 s, 50 tries) + collector back-off; gap event, REST bar refill; 1-minute gaps not refilled (service.py:745) | same | TAPE for outage, BARS refilled | - | existing |
| Unexpected process crash | `restart: unless-stopped`; restart = full serial warm-up + whole-day replay on the loop (T-2067) | replay from last ack in chunks / consumer tails spool | TAPE for downtime; more if replay overflows | T-2067 | replay 4 M ticks: loop never blocked > 200 ms |
| Exception in strategy/indicator/scanner code | raised inside `sink(t)` (collector.py:1175) -> propagates out of `_drain_once` -> `run` finally stops the WS port -> restart after 5 s. A deterministic bug at each 5m close repeats the outage every 5 min. `_tick_loop` (service.py:1090-1107) has no try: one exception ends it for the day | consumer isolated from capture; per-tick try/except with counter | TAPE (>= 5 s per occurrence) | process split; at minimum catch around sink | fake sink raising: port stays connected |
| Watchdog-initiated restart | unhealthy 3 runs -> `docker restart`, budget 3/h, no capture guard (watchdog.py:216-250). The blocking replay can make /health time out -> restart -> replay again | capture: never auto-restarted in session unless the socket is dead (health must say so) | TAPE | capture-aware decide() | decide() unit test |
| Automatic after-close rest | `compose down` all (19:52 on 26 Oct); rests even if the chain FAILED | stop app project only; capture idles itself (already does: `stream_due`, collector.py:865-873) | NONE tonight; next-day TAPE if nobody runs `mm start` | rest only app services; rest only on verdict OK | rest_decision test with FAILED verdict |
| Morning startup | manual `mm start`; waits up to 180 min for Kite login; watchdog heals nothing while resting | capture always running; auto start at pre-open | TAPE (whole morning) if missed | scheduled start or never stop capture | - |
| Data-volume migration | Migrate-ToVolumes / Volume-Copy refuse in freeze (MarketHoursHold) | same, capture stopped explicitly off-session | NONE | - | existing |
| Windows / Docker Desktop restart | containers with `unless-stopped` come back, but live-signals waits for server+market-data healthy (depends_on); if the stack was rested, nothing comes back | capture with no depends_on | TAPE (unavoidable for the outage, avoidable for the wait) | drop depends_on | compose graph test |

---

## 4. Protection boundary options (5C / 5D)

Facts from code: the Kite token is owned by `server` (login, writes `.env.local` and publishes `session.env`;
compose.yaml:200, 258-261). WebSocket: live-signals only (one connection asserted, collector.py:583-584). Kite REST
market data: market-data is the de-facto gateway for history/quotes (decisions, live-signals, server-chart and jobs call
its `/api/market/*`, gateway_client.py), while server calls Kite directly for account/positions/login
(broker_controller.py:267-273). Rate limits: one flock-based FIFO limiter shared by 5 services (kite_limiter.py), no
priorities; documented limits in `config/kite_limits.yaml`. Kite allows 3000 instruments per connection and 3
connections per key (collector.py:38-40, 633-636).

| Option | Pros | Cons | Verdict |
|---|---|---|---|
| 1. Protect WS capture only | smallest change; capture code already separable (section 1); REST outages never touch the tape | gap repair still waits behind app REST traffic; token still owned by server | **Recommended core** |
| 2. WS + Kite REST gateway in the protected unit | one owner of the Kite budget, can prioritise capture repair | market-data changes often (8 restarts of related code in a day); every REST bug or slow handler (T-1976, T-1967 2 s p50) would sit next to capture; heavy memory (option chain, instruments) | Reject |
| 3. WS capture and REST gateway as separate services | failure isolation; each can be deployed on its own | needs a priority lane in the limiter for capture repair | **Recommended**, with a `capture` priority family in `kite_limiter` |
| 4. Combine selectively | e.g. capture owns `/ticks/*`, `/orders/*`, `/leases`; gateway owns history/quotes | - | Same as 3 with the lease API moved into capture |

Token ownership: keep the login in server (it is the only service with the login flow), but make the capture process
read the file itself with an mtime watch, never via HTTP, and never depend on server being healthy. Rate limits: add a
priority to `kite_limiter` (capture-repair first, research/candles last) and a per-caller share for orchestrator-candles.

---

## 5. Storage map (section 9)

| Store | Location (volume / bind) | Writer(s) (implemented) | Readers | Immutable? | Disposable? | Backup | Schema migration | Rollback-after-advance risk |
|---|---|---|---|---|---|---|---|---|
| Tick spool (ndjson, seq, ack) | replay-data `market_minds/spool/` | live-signals | live-signals (replay, compaction), backups | append-only per day | after verified compaction + 3 days (`spool_keep_days`) | hourly safety copy (append-safe), 16:10 copy, 04:30 snapshot (same disk) | format fixed in spool.py:7, no version field | a format change breaks old readers; no version byte |
| Tick Parquet | replay-data `market_minds/ticks/symbol=/date=/` | live-signals (compact_ticks) | jobs, research | yes per day | no (kept forever, store.py:28) | as above | pyarrow schema in code | low |
| 1m bars Parquet | replay-data `market_minds/bars_1m/` | live-signals (flush, replace_bars on reconcile) | decisions?, jobs | rewritten during the day, then stable | no | as above | code schema | low |
| engine.sqlite3 (signals, transitions, research ledger, signal_outcomes) | replay-data `market_minds/state/` | live-signals AND jobs (`signal_outcomes`) | decisions (strategy_register), jobs | no | no (evidence) | backup API copies | `CREATE IF NOT EXISTS` only (state.py:215-231), no user_version | silent: columns added by new code unknown to old |
| Quote tapes | replay-data `live_sessions/` | market-data (chain tape), decisions (desk tape), jobs (session_log) | jobs, replay | append-only | no | as above | none | low |
| Minute history / universe / backtest cache / reconcile / reports | replay-data | jobs (nightly), decisions (cache) | live-signals (warm-up reads minute_history), decisions | merged | backtest cache yes | as above | none | low |
| orchestrator.sqlite3, -evidence, -observability, ideas | orchestrator-state | decisions | jobs (RO), backups | no | observability prunable | backup API + nightly compaction | mixed: own `schema_version` in several modules, `sqlite_migrations` for ideas (persistence_migrations.py) | sqlite_migrations REFUSES a newer DB (sqlite_migrations.py header): rolling decisions back past a migration = service will not start |
| tracker.sqlite3 (personal trades) | tracker-state | trades | jobs (RO) | no | NEVER | backup API | `trade_tracker/migrations.py` (sqlite_migrations) | same refusal on rollback |
| paper ledger, batch state, market events, archive | jobs-state | jobs | decisions RO, market-data RO | archive yes | ledger rebuildable | archive mirrored to external drive (Mirror-Archive.ps1) | ad hoc | low |
| instrument_master, snapshots.db, history_days.sqlite3, daily instrument files | insight-data-state | market-data AND jobs | live-signals RO (universe/FUT tokens, collector.py:165-185) | daily files yes | history_days cache yes | backups | ad hoc | low |
| server news.db, wealth, chroma, session exports | server-state | server | - | no | chroma rebuildable | backups | wealth_db uses sqlite_migrations | refusal |
| Chart candle cache | server-candles | server | server | no | yes | - | - | none |
| Kite env (.env.local), session.env | binds `server-state`, `insight-session` | server | live-signals, market-data, decisions, jobs (RO) | no | regenerated by login | never copied (secret patterns) | - | - |
| kite-limiter state | kite-limiter | 5 services | same | no | yes | not needed | - | - |
| AIAD DBs | aiad-state | ai | ai | no | news yes | backups | AIAD own | - |
| client-cache | client-cache | web | web | no | yes (copy:false) | no | - | - |
| watchdog, restart-requests, morning-check, archive-outbox, secrets | D: binds | host / decisions / jobs | host, decisions | - | logs yes | - | - | - |

Answers:
* Owner per dataset: as the Writer column, with three violations to fix: engine.sqlite3 (jobs writes), replay-data
  (4 RW mounts; split into `capture-data` for live-signals only and `research-data` for jobs/decisions),
  insight-data-state (jobs RW).
* Container restart: spool resumes seq from the files (spool.py:173-176), truncated last line isolated (180-182); SQLite
  WAL recovers. Today a restart replays the whole day (T-2067).
* Independent consumers' checkpoints: only one `ack` file per day, written by the in-process sink and never read on
  restart. A split needs one ack file per consumer (`ack.<consumer>`), consumers tail by seq.
* Schema changes: three styles coexist (sqlite_migrations with user_version + VACUUM INTO pre-copy; module
  `schema_version`; bare CREATE IF NOT EXISTS). Rule: every SQLite store uses sqlite_migrations; migrations are
  expand-only (add columns/tables) so the previous release keeps working; a data migration ships in its own release.
* Consistent backups: SQLite via the online backup API (volume_copy.py), append-only files cut at the last full line.
  All copies except the archive mirror are on the same physical disk.
* Rollback after schema advance: sqlite_migrations refuses old code on a newer DB, so a rollback of decisions/trades
  across a migration fails at start (in session = Desk/alerts down). Needs: expand-only migrations + a "min reader
  version" instead of a hard refusal, or a rollback that restores the VACUUM INTO pre-copy (data written since is lost).
* SQLite vs PostgreSQL: **keep SQLite** (and files for ticks). One host, one user, single writer per store, peak write
  rates far below SQLite WAL limits; Postgres would add a daemon that capture and every service would depend on (a new
  shared failure point), plus backup/upgrade work. Postgres is justified only if several services must write the same
  tables concurrently, which the target design forbids.

---

## 6. Defects (P0 highest)

| ID | P | Where (file:function) | Evidence | Root cause | Fix | Offline test |
|---|---|---|---|---|---|---|
| A-1 | P0 | `signal_engine/service.py:Engine.start` (245-252) | early `return` skips universe/collector; `run_background` still runs | optional research init placed before mandatory wiring and returns | build capture first; research failure only sets `self.research=None` (no return) | ResearchLab factory raising -> collector built, `/health` shows research off, ticker started (fake port) |
| A-2 | P0 | `service.py:create_app.health` (1310-1314) + compose healthcheck (633-638) | always HTTP 200; DISABLED/no-collector counted healthy | liveness and readiness not separated | `/health/live` (process up) for Docker; `/health` returns 503 when capture is disabled, collector None, or in session the WS is not connected beyond a grace | TestClient: collector None -> 503 |
| A-3 | P0 | `collector.py:Collector._drain_once` (1175) / `service.py:on_tick`, `_on_5m` | any exception in bar/strategy/research/user-rule code propagates out of the drain, `run` stops the WS port, restarts in 5 s | strategy code runs synchronously inside the capture drain with no isolation | short term: try/except around `sink(t)` with counter + one log per minute; long term: capture process separate, consumers tail the spool | fake sink raising on every 100th tick: port never stopped, all ticks spooled |
| A-4 | P1 | `service.py:start_session` (590-594) / `collector.py:recover` (T-2067) | 26 Oct: 27 s loop block, Tracker stream timeouts, signals 7-8 min late | whole-day replay from seq 0 synchronously on the loop; ack unused | chunked replay yielding every N ticks with live ticks buffered (T-2067 plan), or replay only into bar state from Parquet bars + spool tail after the last bar flush | replay 4 M synthetic ticks: max loop stall < 200 ms, no queue drop |
| A-5 | P1 | `collector.py:_on_tick` (683-691), `max_queue` 577 | overflow drops ticks before they are durable | spool write happens on the loop, after the queue | append raw packets to the spool in the reactor thread (cheap ndjson append) or a dedicated writer thread; make `max_queue` config | burst 200 k ticks while the loop is blocked 30 s: zero spool loss |
| A-6 | P1 | `deploy/docker/compose.yaml` live-signals build (563-589), `x-python-defaults` | capture image changes with any mia/ change; recreated on most full deploys | one build context for all Python services | capture image built from an explicit path list (signal_engine, market_schedule, market_contracts, market_observability, config files it reads); own compose project `marketmind-capture` | test: change orchestrator file -> capture image content id unchanged |
| A-7 | P1 | `Run-Docker.ps1:117` (`-AllowInSession`), `scripts/market_hours_guard.py:71` (`MM_NOW`), `watchdog.py:decide` (216-250) | three paths restart capture in session; 26 Oct full deploys 10:39 / 14:11 recreated live-signals | override and test clock are ordinary inputs; heal has no capture rule | capture refusals outside the override; ignore `MM_NOW` unless a test flag file/env `MM_TEST=1`; capture restart in session only if `/health` reports socket dead (separate recovery command) | hold-rule tests with MM_NOW set in prod mode; decide() with capture service |
| A-8 | P1 | `rest_cycle.py:rest_decision` (152-156), `batch_scheduler/chain.py:summarize` (100) | rests when the chain is FAILED/INCOMPLETE | `done` = "nothing not run" | rest only on verdict OK, or after a retry window; never `down` the capture project (it idles itself off-market) | rest_decision with FAILED verdict -> none |
| A-9 | P1 | `rest_cycle.py:do_rest` (271) + morning start | 19:52 26 Oct all containers removed; next session needs a manual `mm start` | rest implemented as `compose down` of the one project | stop app services only (or `stop`, not `down`), keep capture running; scheduled pre-open start check that alerts if capture is not running | rest plan dry-run lists no capture service |
| A-10 | P1 | `compose.yaml:630-632` depends_on | capture cannot start after a Docker restart while server/market-data unhealthy | start-order coupling | remove depends_on; capture already degrades without them | compose config test |
| A-11 | P2 | `service.py:_credential_ready` (365-375) | sync `httpx.get` 3 s on the loop, every 10 s while `_warm_cred_missing` | blocking I/O in async code | `httpx.AsyncClient` or read the session file directly | fake slow /health: drain cadence unaffected |
| A-12 | P2 | `kite_limiter.py` (shared FIFO), T-1976 | historical at target all session, 59 s wait/min | no priority between capture repair and bulk candles | priority families or per-caller shares | limiter unit test with two callers |
| A-13 | P2 | engine.sqlite3 written by jobs (`signal_outcomes`, batches.yaml:160) ; replay-data 4 RW mounts ; insight-data-state jobs RW | cross-service writes into the capture store | volumes grouped by folder, not by owner | `signal_outcomes` into jobs-state; split replay-data into capture-data (live-signals RW only) and research-data | tests/ops: only live-signals mounts capture-data RW |
| A-14 | P2 | `collector.py:_end_bar_leases` + `stream_leases.py` | option tick tape stops if decisions does not renew within 300 s | capture's subscription list owned by an app service | capture keeps leases for open positions until explicitly released / session end; ttl >= 15 min | fake clock 6 min without renew -> tier D lease kept |
| A-15 | P2 | `service.py:_tick_loop` (1090-1107) | no try/except; one exception ends quiet-minute closing for the day | missing guard | wrap like `_session_loop` | inject exception -> loop continues |
| A-16 | P2 | compose mem_limits (sum 14.3 GB vs WSL 14 GB), no `oom_score_adj` | host-level OOM could pick live-signals | overcommit | `oom_score_adj: -800` on capture; cap jobs lower in session | compose lint |
| A-17 | P2 | `collector.py` disk-full path (1158-1164) | ENOSPC -> port stop/restart loop, drained batch lost | spool failure treated like a code bug | keep the socket, buffer in memory with a bound, alert; reserved spool space | fake ENOSPC test |
| A-18 | P2 | sqlite_migrations refuse newer DB | rollback across a migration = service down | hard refusal + non-expand migrations | expand-only migrations, min-reader-version | migration test: old code on new schema reads OK |
| A-19 | P3 | `gateway.py:_deliver` | FAILED delivery never retried later | in-memory retries only | small outbox table in engine.sqlite3, retried while fresh | - |
| A-20 | P3 | credential change detection (`collector.py:_supervise` 891) | new login -> up to 60 s of 403 retries | creds only re-read on connect | mtime watch -> reconnect | fake file change |
| A-21 | P3 | `services.json` jobs `capture: true` | recorder only polls the Orchestrator inbox | misclassification blocks jobs hotfixes and hides that jobs is not capture | set capture false; keep a "no restart while a batch runs" rule instead | services test |
| A-22 | P3 | `service.py:1509` comment "lease is 30 s"; `create_app.health` runs `engine.health` in a thread reading loop-mutated dicts | stale doc; possible "dict changed size" 500 | - | fix comment; compute stats on the loop | - |

Needs runtime evidence: queue drops during the 26 Oct replays; how the two in-session full deploys passed the freeze;
orchestrator RSS trend over a session; whether 26 Oct's chain verdict was OK when the rest fired.
