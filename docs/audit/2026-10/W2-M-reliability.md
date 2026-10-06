# W2-M: distributed-systems and reliability audit (Agent M, 6 Oct 2026)

Lead: Claude. Question: does this system deserve trust under concurrency, retries, restarts and load, judged on failures that can ALTER A TRADING DECISION or what the user sees as live. Basis: committed code at c2a4309 (`git archive`, extracted to a scratch folder; nothing under mia/, scripts/, config, deploy/ edited; no service touched, no restart, no Kite call, no env file read). Experiments are under `docs/audit/2026-10/tools/M/` and ran against the real code on throwaway temp databases / loopback ports on this dev PC (not the 5070 Ti).

No [FOUNDATIONAL] finding (no data, time, candle, instrument or option-price defect found in this scope). Findings that affect operational evidence or the delivery of exit alerts are M-001 and M-002.

## 0 Scope and method

Read: orchestrator/{supervisor,decision_scheduler,api,storage,inbox,events,shutdown,signal_router,alert_acks,tracker_quotes,aiad_validation,providers,pipeline,candles}.py, orchestrator/ideas/{service,barcache,store,picks,early_exit,monitor,liquidity,router}.py, signal_engine/{collector,gateway,spool,service,state}.py, trade_tracker/{api,monitor,outbox,storage,personal_trades}.py, telegram_bot/{api,storage}.py, market_observability/client.py, batch_scheduler/{runner,jobs}.py, config/{batches,ideas,picks,logging,signal_engine}.yaml, all systemd units under mia/deploy/systemd and deploy/systemd, scripts/{watchdog.sh,watchdog-lib.sh,ai-diagnose.sh}, deploy/ops.conf, all 24 dashboard JS files (poll rates), docs/designs/T-350-crash-diagnostics.md, docs/RTX5070TI_SETUP.md. Greps: every `sqlite3.connect`, every `PRAGMA`, every `DELETE`/`prune`, every `create_task`, an AST scan for sync calls inside `async def` (tools/M/async_block_scan.py).

Experiments (all re-runnable, each prints its result):
| tool | what it shows |
|---|---|
| tools/M/telemetry_poison_pill.py | M-001: one NaN event wedges the real TelemetryClient forever |
| tools/M/early_exit_lost_alert.py | M-002: ledger committed, alert never filed |
| tools/M/loop_block_sqlite.py | M-003: a 4 s writer lock freezes the whole loop for 3.8 s |
| tools/M/monitor_cost.py, loop_cpu_staged.py, loop_cpu_daily.py | M-004: CPU the event loop spends per poll / pass |
| tools/M/gateway_crash_window.py | M-006: signal gateway two-transaction crash window |
| tools/M/async_block_scan.py | candidate list of sync calls inside async def (heuristic) |

## 1 REFERENCE EXPECTATIONS (written before reading the code)

What a trading decision-support service must do, from first principles:

1. **Idempotency and effectively-once visible effects.** Every producer of a user-visible event carries a stable key; every consumer is idempotent on it; the key is committed in the SAME transaction as the side effect it protects (transactional outbox). A "fired" marker must never be committed before the thing it marks exists. (General distributed-systems practice; AWS Builders' Library "Making retries safe with idempotent APIs" and "Timeouts, retries and backoff with jitter": UNVERIFIED, not opened.)
2. **Fail closed, and say so.** When an input, a lock or a dependency is missing, the system must not produce an alert/idea that looks live, and must show the degraded state. A silent loss of an ALERT is worse than a visible late one.
3. **Bounded resources.** Every queue, cache, table, file and thread pool has a stated bound and an eviction/retention rule; retries use capped back-off; fan-out toward a rate-limited upstream goes through ONE limiter per upstream key.
4. **Event-loop discipline.** asyncio: "Blocking (CPU-bound) code should not be called directly... if a function performs a CPU-intensive calculation for 1 second, all concurrent asyncio Tasks and IO operations would be delayed by 1 second" and blocking work belongs in an executor (https://docs.python.org/3/library/asyncio-dev.html, opened). Debug-mode slow-callback threshold is 100 ms (same page).
5. **SQLite semantics.** WAL allows many readers and exactly one writer; "a long-running read transaction can prevent a checkpointer from making progress... no checkpoints will be able to complete and hence the WAL file will grow without bound"; automatic checkpoint at about 1000 pages (https://www.sqlite.org/wal.html, opened). A busy_timeout of 30 s means a caller on the event-loop thread can freeze for up to 30 s.
6. **Upstream limits are facts, not tuning.** Kite Connect (https://kite.trade/docs/connect/v3/exceptions/, opened): quote 1 req/s, historical candle 3 req/s, order 10 req/s, other 10 req/s; HTTP 429 on excess. The limits are per API key; here one key is shared by every process (MAP-architecture section 5).
7. **Restart is a normal event.** After a restart the system must rebuild from durable state, must not re-fire what already fired, must not drop what has not, and must not run background work that competes with the live session for a shared budget.
8. **Watchdogs must not create the outage they guard against**: readiness probes must be cheap, local and bounded; a restart must be rare, budgeted and never triggered by a transient.
9. **Observability of the failure itself.** The telemetry path must be the most robust path in the system (poison messages dead-lettered, never retried at the head of the queue forever).

## 2 What I inspected and what remains UNVERIFIED

Inspected: see section 0. Quantified from code + local measurement: request rate per dashboard tab, Kite quote budget, event-loop cost per poll and per pass.

UNVERIFIED (cannot be observed from here; each is a question for the user or the live-machine session):
- Anything about the 5070 Ti itself: RAM, `.wslconfig`, Windows event log, `dmesg`, `nvidia-smi`, journald, NRestarts. The two crashes remain UNEXPLAINED; section 5 ranks hypotheses and names the evidence that decides each. `Crash-Report.cmd` (T-350) is the right collector and its output should be attached to the ledger.
- Athena internals (217 files: ticker-intelligence scanner thread every 120 s, news ingestion scheduler 15 min, broker-fill capture thread, market_feed thread): only listed as resource consumers, not profiled.
- AIAD, Ollama and the Next.js client memory use.
- Real per-tick CPU of the signal engine (single event loop; tick drain is synchronous).
- Real write-transaction durations on the live Orchestrator DB (determine how often M-003 bites).
- Whether Windows or WSL cap RAM (`.wslconfig` is not in the repository).

## 3 Findings

### M-001 | AGENT M | Observability / retry | HIGH | VERIFIED (reproduced)
- CLAIM: one telemetry event that cannot be serialised (NaN/Infinity anywhere in its data) blocks the telemetry queue of that service permanently: the same event is retried every 2 s forever and nothing queued behind it is ever delivered. Operational logs, incident events (including the supervisor's `worker_failed`) and request records stop reaching the Operations collector, silently.
- CURRENT IMPLEMENTATION: market_observability/client.py:79-100 (`_work`: `pending = pending or self.queue.get()`; `except Exception: ... time.sleep(2)` with `pending` NOT cleared); `sanitize()` (client.py:23-37) passes floats through unchanged, so `json.dumps(pending, allow_nan=False)` (client.py:89) raises ValueError for NaN/Inf. Same loop for the Orchestrator itself: `sink=operations.accept` raises ValueError on any invalid event (operations.py:49-68, also `allow_nan=False`) and is retried forever the same way. Any 4xx from the collector (e.g. 413/422) is also retried forever (urlopen raises HTTPError).
- REFERENCE EXPECTATION: principle 9: poison messages are dropped or dead-lettered after N attempts; the queue head never blocks.
- EVIDENCE: `python tools/M/telemetry_poison_pill.py <mia dir>` against the real class and a loopback sink: `delivered: ['before_nan']`, `queue depth still: 5`, an event emitted 10 s later is not delivered either.
- REPRODUCTION METHOD: as above (about 12 s).
- FAILURE MODE: after one NaN-bearing log record in Tracker, Notifier, Athena or Orchestrator, that service's records vanish from the Operations collector for the rest of the process life; `telemetry_dropped` counts up after the 1000-slot queue fills. Session bundles and incident reports (built from the collector) then look clean while the service misbehaves. Market data NaN (ATR, zero division) in an `athena_fields` record is the realistic trigger.
- DEPENDENT COMPONENTS: Operations summary/events panel, session_bundle, incident analysis, any evidence relying on the collector.
- USER IMPACT: loss of post-market evidence and of the early warning that something is failing; no direct trading effect.
- CONFIDENCE: high.
- RECOMMENDED ACTION (decision item): in `_work`, clear `pending` after the first failure for a record that raises ValueError/serialisation error or an HTTP 4xx, and only retry network errors/5xx with a cap (for example 5 tries) then drop with a counter; make `sanitize()` map non-finite floats to None.
- ALTERNATIVES: validate with `json.dumps(allow_nan=False)` in `emit()` (producer side) and reject there. TRADE-OFFS: producer-side check costs a serialisation per event on the request thread (the module's contract is "no cost on the request thread").
- TEST REQUIRED: unit test that a NaN event does not block the next event; chaos test with a sink returning 422.
- STATUS: VERIFIED.

### M-002 | AGENT M | Alerting / durability | HIGH | VERIFIED (b) + CODE-TRACED (a)
- CLAIM: (a) early-exit warnings for open positions are evaluated and filed ONLY as a side effect of a browser calling GET /api/orchestrator/monitor. No tab polling = no early-exit ACTION alert, ever. (b) The once-per-cause ledger is committed before the alert is filed (two transactions): any exception other than ValueError between them permanently suppresses the alert while the ledger says it fired.
- CURRENT IMPLEMENTATION: (a) the only callers are monitor.py:624 `early_exit.annotate_positions` inside `build_monitor` (monitor.py:539), reached only from the route at ideas/router.py:760; `grep` finds no worker, scheduler or script calling either. The supervisor workers (api.py:253-275) include `lapse_sweeper` (sweep only) but nothing evaluating early exit. (b) early_exit.py:438-455 `record()`: `with store.connect()` commits `INSERT OR IGNORE INTO early_exit_warnings`, THEN `_file_alert` (early_exit.py:457-476) catches only `ValueError`. The exception propagates to `annotate_positions` (early_exit.py:540) which swallows it as "evaluation failed".
- REFERENCE EXPECTATION: principle 1 (marker and effect in one transaction) and principle 2 (a safety alert for a real position must not depend on a UI being open). Contrast: the Tracker's own STOP_NEAR/STOP_HIT/TARGET alerts are server-driven (personal_trades.worker) and commit state and event in one transaction (personal_trades.py:620-650), which is the correct pattern.
- EVIDENCE: `python tools/M/early_exit_lost_alert.py <mia dir>`: first call raises `OperationalError database is locked` out of `record()`; second call with a healthy DB returns `False`; `ledger rows: 1 | alerts in the feed: 0`.
- FAILURE MODE: (a) laptop locked / dashboard tab closed / phone asleep while a position deteriorates: no early-exit prompt. Hidden tabs keep polling only for scripts not gated on `document.hidden` (alerts-fx.js polls /monitor unconditionally; ideas-view.js does not while hidden), and phone browsers suspend timers, so the guarantee depends on the OS. (b) a lock timeout or disk error at the wrong moment loses the alert permanently; the row still shows the warning as "active" in /monitor while true, but with no ACTION-tier alert, no sound, no feed entry. Note the study S-09 says acting on every warning loses R vs baseline, so the alert is advisory; the defect is the delivery guarantee, not the rule.
- DEPENDENT COMPONENTS: alert_budget tiering, alerts-fx.js sounds, alert_acks, Tracker personal positions.
- USER IMPACT: medium to high for a trader who relies on the prompt; the user is told the alerts exist.
- CONFIDENCE: high for (b) (executed); high for (a) (call graph, grep).
- RECOMMENDED ACTION (decision item): evaluate early exit in a supervised server worker on a timer (reusing the BarCache source), and file the alert and the ledger row in one transaction (or file first, ledger second with INSERT OR IGNORE on the alert's event_id, which is already idempotent).
- ALTERNATIVES: keep browser-driven evaluation but state it in the UI ("early-exit prompts only while this page is open"). TRADE-OFFS: a worker adds one more loop sharing the event loop (see M-003/M-004: make it thread-based).
- TEST REQUIRED: test that kills `inbox.accept` once and expects the alert on the next pass; test that no browser poll still produces the alert.
- STATUS: VERIFIED.

### M-003 | AGENT M | Concurrency / event loop | MEDIUM | VERIFIED
- CLAIM: many `async def` paths call synchronous SQLite directly on the event-loop thread while connections are configured with `busy_timeout = 30000`, so any writer holding the WAL write lock freezes the whole Orchestrator (all requests, SSE heartbeats, the decision scheduler, the supervisor) for as long as the lock is held, up to 30 s.
- CURRENT IMPLEMENTATION: storage.py:30-34 / inbox.py:59-63 / ideas/store.py:95-97 / trade_tracker/storage.py:33-36 (busy_timeout 30000 on every connection). Direct sync calls on the loop (tools/M/async_block_scan.py, confirmed by reading): api.py:145,149,155 (deliver_outbox: `repo.accept_delivery`, `idea_store.inbox.accept`), api.py:177,186 (`inbox.mark_forward`), api.py:443 (`ban_list_store.set_ban_list`), api.py:623,642,1449-1458 (replay and daily batch), pipeline.py:133,185,294,297 (`repo.save_technical_snapshot`, `save_regime_snapshot`, `save_forecast`, `save_breadth_snapshot`: every 30 s decision cycle), ideas/service.py:204,304,456,534,659,669 (`store.latest_scan`, `save_scan`, `inbox.accept` in `_post_index_plan`), ideas/monitor.py:546-562,662-693 (the whole /monitor read model), ideas/router.py:401,516,539,621, operations.py:142-143, universe.py:39-59, trade_tracker/monitor.py:15-62 and outbox.py:45-74 and personal_trades.py:523-728, telegram_bot/api.py:119-206, trade_tracker/manual_trades.py:208-224.
- REFERENCE EXPECTATION: principle 4 and 5.
- EVIDENCE: `python tools/M/loop_block_sqlite.py <mia dir> 4`: with a competing writer holding the lock 4.0 s, `IdeaStore.inbox.accept()` called on the loop (exactly as api.py:149 and service.py:659 do) "blocked the loop for 3.81 s; worst heartbeat gap 3.77 s".
- REPRODUCTION METHOD: the script (temp DB, no service touched).
- FAILURE MODE: lock holders exist INSIDE the process (executor threads running `save_ideas`, `_commit`, picks `_persist` which rewrites every picks row every 15 s, monitor sweeps) and outside it (batch/session_bundle writers on the same file). Each overlap stalls the loop for the length of the other transaction. Consequences: delayed alert delivery and dashboard answers, `/health` timeouts (watchdog curl timeout 10 s, 3 consecutive minutes needed to restart, so a single stall does not restart, but repeated ones compound with M-004), SSE decision events delayed. It does not corrupt state.
- DEPENDENT COMPONENTS: every Orchestrator endpoint; Tracker and Notifier have the same pattern in their own loops.
- USER IMPACT: UI "freezes" of sub-second to several seconds; the only direct decision effect is latency of alert delivery and of the decision cycle.
- CONFIDENCE: high that it happens; frequency on the live machine UNVERIFIED (needs transaction duration data).
- RECOMMENDED ACTION: wrap those calls in `asyncio.to_thread` (the pattern is already used elsewhere in the same file) or run `Repository` calls through one dedicated writer thread; set `busy_timeout` on loop-thread connections to a few hundred ms and treat BUSY as "retry next tick".
- ALTERNATIVES: a single in-process writer queue. TRADE-OFFS: ordering guarantees must be kept for the outbox pattern.
- TEST REQUIRED: a test that fails when any `async def` in orchestrator/ calls a store method synchronously (extend async_block_scan into a lint with an allow-list).
- STATUS: VERIFIED.

### M-004 | AGENT M | Load / CPU on the single event loop | MEDIUM | MEASURED (dev PC, order of magnitude)
- CLAIM: the cost of the polling UI and of the idea passes lands on ONE thread. /monitor is the heaviest and is polled TWICE per open tab.
- CURRENT IMPLEMENTATION: `build_monitor` (ideas/monitor.py:539-715) is `async def` but does only synchronous work: sweep + lapse (UPDATE statements), `store.links()`, `store.ideas(limit=5000)`, `inbox.select(limit=100000)` ×3, JSON decode of every row, `annotate_positions` (early_exit.ensure_schema runs `executescript` on every call, history reads), a fresh `httpx.AsyncClient` to the Tracker. Pollers: alerts-fx.js:424 and ideas-view.js:2261 (`monitoring.poll_seconds: 15`), i.e. 8 calls/min per visible tab.
- EVIDENCE: `tools/M/monitor_cost.py`: 100 pending/200 alerts: 59-471 ms per call (first call includes warm-up); 600 pending/3000 alert rows (a heavy day): 254-804 ms per call; at 8 calls/min that is about 1.2 to 3.2 s of loop time per minute per tab. `tools/M/loop_cpu_staged.py`: `simulate_staged` 2.1 ms (quiet day) to 4.9 ms (breakout) per symbol on a full 375-bar day: 0.4 to 1.0 s of loop CPU per fast pass (about every 15 s), chunked in slices of at most about 60 ms. `tools/M/loop_cpu_daily.py`: `daily_contexts` 5.8 ms per call, called for about 200 F&O symbols in a loop without an `await` (ideas/service.py:490): about 1.2 s contiguous stall per slow pass (every 5 min), plus `simulate_equity`/`simulate_options` loops (service.py:469-520) not measured.
- ARITHMETIC: three clients (desktop dashboard, phone, the 3000 embed) at the heavy-day cost is about 10 s of loop time per minute (about 16 percent), plus passes and decision cycles: no saturation predicted, but stalls of 0.25-0.8 s per /monitor and 1+ s per slow pass, and the stalls are serial (each /monitor blocks every other request). This does NOT explain a machine crash by CPU saturation; it explains choppy UI and delayed alerts.
- REFERENCE EXPECTATION: principle 4; poll cost should be O(changed), not O(day).
- FAILURE MODE: latency spikes compounding M-003; no loss of data.
- CONFIDENCE: medium (timings from this PC, synthetic rows; the shape, not the numbers, transfers).
- RECOMMENDED ACTION: one server-side snapshot of the monitor read model refreshed by a worker every N seconds and served to all clients (single-flight), instead of recomputing per request; drop one of the two /monitor pollers (they share the same payload); cap `inbox.select(limit=100000)`.
- TRADE-OFFS: freshness bound equals the snapshot interval (the UI already tolerates 15 s).
- STATUS: VERIFIED (measurement), numbers machine-specific.

### M-005 | AGENT M | Rate limits / retry amplification | HIGH | CODE-TRACED + OFFICIAL LIMIT VERIFIED
- CLAIM: there is no shared request budget for Kite's quote endpoint, which is limited to 1 request/s per key (opened: kite.trade/docs/connect/v3/exceptions). The Trade Tracker alone issues one uncached Kite /quote call per tracked setup every 2 seconds, and nothing bounds how many setups are tracked or for how long.
- CURRENT IMPLEMENTATION: trade_tracker/api.py:39-56 (`monitor_quotes`: sequential loop, `await asyncio.sleep(2)`), trade_tracker/monitor.py:11-39 (`poll_equity_once`, one `/equity-quote` per non-terminal equity idea) and :42-62 (`poll_once`, one `/tracker-quote` per non-terminal trade); orchestrator/tracker_quotes.py:12-70 -> `manager.fetch_zerodha_quotes` (providers.py:460-476) -> one Kite `/quote` per call, no cache, no limiter. Equity setups have no expiry: terminal states are only TARGET_HIT/STOP_HIT/CLOSED (trade_tracker/storage.py:103-177; market_contracts/trades.py EquityIdea has no expiry), and `tracked_equity_setups()` reads the whole table every 2 s.
- OTHER QUOTE CONSUMERS: decision cycle (NIFTY quote + NIFTY-50 breadth batch: 2 per 30 s, pipeline.py:~136), ideas quote screen (own limiter 1/s, one per fast pass), browser `/api/market/quotes` (api.py:920-969, uncached, 12 per min per tab with a related chart open: related-charts.js:36,89), Insight data chain snapshots (1/min), Athena market feed.
- ARITHMETIC: one tracked item = about 1 request per (2 s + latency) = 0.45/s; 2 items = 0.87/s; 3 items = 1.2/s, above the official 1/s before counting the other consumers (decision 0.07/s, one browser tab with related charts 0.2/s, Insight/Athena). Historical: ideas limiter 2/s, decision 0.07/s, engine REST backfill and Athena charts share the 3/s key budget with no coordination.
- REFERENCE EXPECTATION: principle 3 and 6.
- FAILURE MODE: 429 -> `ProviderError(DELAYED)` -> HTTP 503 from /tracker-quote -> Tracker marks the setup `DATA_DEGRADED` (monitor.py:38-39,61-62) exactly when positions are open. Feedback loops: a failed quote screen makes every symbol "hot" (ideas/service.py:588-600), breadth falls back silently to NEUTRAL when the batch quote fails (candles.py `fetch_zerodha_batch_quotes` returns [] on any HTTPError; pipeline.py breadth fallback), and ideas passes skip symbols on failed history calls. Retries come from the next scheduled loop, not back-off, so there is no storm control.
- USER IMPACT: monitored-idea lifecycle events (target/stop) are delayed or marked data-degraded under load; decision inputs degrade silently (breadth NEUTRAL).
- CONFIDENCE: high for the call graph and arithmetic; whether the live machine currently tracks 3+ items is UNVERIFIED. Note the committed SHADOW mode creates no option handoffs; approved EQUITY idea handoffs are active in SHADOW.
- RECOMMENDED ACTION (decision item): one process-wide token bucket per Kite endpoint family (quote 1/s with 0.7/s target; history 3/s with 2/s target) behind `ProviderManager`, with a coalescing cache (TTL 1-2 s) for quote reads, so Tracker polling, browser quotes and the quote screen share a result; expiry for equity setups; make breadth failure visible ("breadth: unavailable") instead of NEUTRAL.
- ALTERNATIVES: subscribe to tracked instruments on the KiteTicker the engine already holds. TRADE-OFFS: coalescing makes a quote up to TTL old (acceptable against the 60 s freshness window already enforced).
- TEST REQUIRED: load test with 5 tracked items asserting aggregate quote rate at most 1/s.
- STATUS: OPEN (code-traced; no live run).

### M-006 | AGENT M | Signal gateway durability | MEDIUM (latent: committed gateway mode is observe) | VERIFIED
- CLAIM: in submit mode the gateway commits `engine_signals(status='accepted')` and the idea in two separate transactions, and a transient evaluation failure is stored as a permanent block for that signal_id.
- CURRENT IMPLEMENTATION: orchestrator/signal_router.py:349-351 (`record(... "accepted" ...)` then `live.save_ideas` in separate `to_thread` calls), :337-338 (`EVALUATION_ERROR`, `NO_PREMIUM`, `NO_CONTRACT` recorded via `record` and never re-evaluated), :327-332 (an existing signal_id returns `duplicate`); engine side signal_engine/gateway.py:114-136 (retries only inside one `deliver`; a FAILED/STALE delivery is stored once and never re-sent: no redelivery loop; `has_signal` is true after any outcome) and service.py:716 (`state_store.has_signal` check happens before delivery completes, so a spool replay can start a second delivery task; the Orchestrator dedupes it correctly).
- EVIDENCE: `python tools/M/gateway_crash_window.py <mia dir>`: after a failure between the two transactions, the retry returns `duplicate` with an `idea_id` while `ideas in store: 0`, `inbox: 0`, and `accepted: 1` counts against `max_ideas_per_session`; a transient `NO_PREMIUM` is `blocked` and the same signal_id retried later is `duplicate`.
- REFERENCE EXPECTATION: principle 1 (one transaction for marker + effect); principle 2 (a transient dependency failure must not become a permanent verdict, or must be visibly final).
- FAILURE MODE: lost signal plus a consumed daily slot after a crash or a Kite hiccup; also a phantom idea_id reference. Fail-safe direction (no idea created), but silent. Observe mode (default) is unaffected: it records `observed` and nothing else.
- RECOMMENDED ACTION: write the idea and the `engine_signals` row in one transaction; distinguish `blocked(final)` from `deferred(retryable)` so the engine's STALE bound (5 min) is the only expiry; show deferred counts on the engine strip.
- STATUS: VERIFIED. Becomes HIGH if the user switches the gateway to submit.

### M-007 | AGENT M | Scheduling / restart recovery | MEDIUM | CODE-TRACED
- CLAIM: the batch catch-up guard only defers `kite_heavy` jobs at the moment a job STARTS inside 09:15-15:30; a heavy job started earlier keeps running into the session, and the non-heavy jobs have no in-session deferral at all. `mia-batches.timer` has `OnBootSec=5min` and `Persistent=true`, so a relaunch after a crash (or a morning boot) triggers catch-up.
- CURRENT IMPLEMENTATION: batch_scheduler/runner.py:184-196 (`in_live_window(started)` evaluated once per job start, `job.kite_heavy` only); config/batches.yaml: `kite_heavy: true` only for minute_history (timeout 5400 s), session_options (3600), replay_universe (5400), backtest_fetch (5400); NOT marked: replay_catalogue (Kite NFO instrument download), market_events, insight_archive, scoreboard, backtest_run (timeout 7200 s, CPU heavy, writes the gate cache the Orchestrator reads), backtest_certify; deploy/systemd/mia-batches.timer (OnBootSec=5min, Persistent=true), service TimeoutStartSec=20h.
- REFERENCE EXPECTATION: principle 7: background catch-up must not compete with the live session for the shared Kite budget or CPU, and a long job must yield at the window start.
- FAILURE MODE: boot at 08:45-09:10 (laptop opened in the morning) with a missed evening run: up to 5400 s of Kite history requests overlap the open (09:15-10:30) at exactly the time the idea passes and the engine warm-up need the 3/s historical budget; a relaunch at 10:00 after a crash with an unfinished prior session runs `backtest_run` (hours of CPU) beside the live stack. Condition: a due-and-not-succeeded job exists for a recent session (UNVERIFIED how often on the live machine; `state.json` would show it).
- RECOMMENDED ACTION (decision item): re-check the window while the job runs (abort heavy jobs at 09:15), and mark every job that touches Kite or exceeds a CPU bound as `kite_heavy` or add a separate `live_defer: true` flag.
- STATUS: OPEN.

### M-008 | AGENT M | Watchdog / health coupling | MEDIUM | CODE-TRACED
- CLAIM: the Orchestrator's readiness endpoint does real outbound work and a write-lock probe on every call, and the watchdog restarts the Orchestrator in-session after three consecutive failed minutes with no freeze-window check; each restart discards the in-memory live state (inventory in M-009).
- CURRENT IMPLEMENTATION: api.py:682-806 `/health`: 3-4 outbound HTTP probes (Athena, Tracker, Insight data, remote Insight; 3 s timeouts each, gathered), plus `repo.writable()` (storage.py:418-427: `BEGIN IMMEDIATE` with a 1 s timeout), plus `latest_decision`; it is also called by the dashboard every 30 s (dashboard.js:62,435), by Next/launchers and by the watchdog every minute. scripts/watchdog.sh: `READY_FAIL_LIMIT=3`, probe `curl -m 10`, `probe()` converts `ready:false` to code 599, `heal()` restarts with budget 3/h and back-off 0/120/600 s (deploy/ops.conf) and has no trading-hours exception (the freeze rule applies to manual updates only: scripts/Update-MarketMind.ps1, ops.conf FREEZE_*). A false `ready:false` arises from a held write lock longer than 1 s, a STALE `decision_scheduler` heartbeat (max_silence 300 s, api.py:271), or any required worker FAILED.
- REFERENCE EXPECTATION: principle 8.
- FAILURE MODE: M-003 stalls and a slow remote Insight (plain HTTP to 137.23.42.11, a non-loopback dependency) make `/health` slow; slow health plus heavy /monitor stalls could produce three bad minutes and a restart at the worst time. Probability low (needs three consecutive minutes) but the consequence is a mid-session restart, and then a second one 120 s later is allowed.
- RECOMMENDED ACTION: make `/health` a pure in-memory readiness read (cached probe results refreshed by a background task); do not include a write-lock probe in the liveness path; require a longer window or an in-session hold for restarts of the Orchestrator.
- STATUS: OPEN.

### M-009 | AGENT M | Restart recovery inventory | OBSERVATION (partially MEDIUM)
What survives an Orchestrator restart (durable) vs what is lost (verified by reading each store):
| item | restart behaviour | evidence |
|---|---|---|
| decisions, evidence, outbox, tracker handoffs | durable, written in one transaction (outbox pattern); redelivery idempotent (inbox PK event_id, Tracker `accept_setup` is idempotent and compares payload) | storage.py:290-337, trade_tracker/storage.py:179-185 |
| inbox / approval state | durable; approve is compare-and-swap in one transaction with the equity hand-off row | inbox.py `decide` (BEGIN IMMEDIATE) |
| early-exit ledger, alert acks, forwarding guard, picks board rows/freeze, picks events, engine_signals | durable | early_exit.py:38, alert_acks.py:77, picks.py PicksStore |
| risk-day counters | durable in the Tracker; the gate fails closed when the Tracker is unreachable | pipeline.py `_tracker_day_state`, risk_gate.py:day_state_from_tracker |
| BarCache (1m/5m/15m bars of every symbol and option) | LOST. First fast pass refetches 1m bars from 09:15 for NIFTY + armed + hot symbols at at most 2 req/s shared (fast budget 75 s => about 150 requests per pass) so full recovery takes about 2-3 passes (about 3 min); ideas are re-simulated deterministically from full-day bars so no idea is lost, but entries detected late are stamped with a later `detected_at` and the latency counters show it | ideas/service.py:_reset_day, _prefetch, staged_pass |
| early-exit bar source | LOST until the slow pass repopulates 5m bars (up to 5 min + budget): bar-based causes report "no bars" | early_exit.py:cache_bars_source |
| `_staged_seen`, `_slow_seen`, members cache | LOST: cold symbols are re-checked only after 900 s unless the quote screen shows them near/beyond the level | service.py:588-600 |
| decision-scheduler cadence, SSE listeners | lost; clients reconnect; trade-alarm.js recovers via /history/latest | events.py, trade-alarm.js |
| CycleRunner `last_result`, rate limiter state | lost (harmless) | decision_scheduler.py |
| in-flight AIAD validations | dropped by design (rows stay PENDING) | aiad_validation.py:65-105 |
| Signal engine forming 5m bars / state machine | rebuilt from the tick spool; spool replay is sequence-deduplicated, signals are idempotent by signal_id; delivery older than 5 min is STAMPED STALE and never sent | spool.py:replay_spool_seq, service.py:668 |
Duplicate-alert paths checked and found safe: outbox -> inbox (PK), Tracker outbox (per-event attempts, outage does not dead-letter), personal events (event_id = leg + type + level, written with the position save in one transaction), engine signal_id, inbox `decide` CAS. Not safe: M-002(b), M-006.

### M-010 | AGENT M | Notifier (latent: unit not installed, forwarding OFF) | LOW (becomes MEDIUM at enable) | CODE-TRACED
- CLAIM: Telegram delivery is at-most-once with no recovery of an orphaned state: `claim()` moves a row to `SENDING` (telegram_bot/storage.py:`claim`), and `claim` only selects `PENDING`/`FAILED_RETRYABLE`; a crash during send leaves `SENDING` forever; a network failure before Telegram accepted the message becomes `DELIVERY_UNKNOWN` and is never retried (telegram_bot/api.py:128-132).
- REFERENCE EXPECTATION: connect-time failures (no bytes sent) are safe to retry; unknown outcomes need a sweeper or a visible "check manually" state.
- RECOMMENDED ACTION: before forwarding is enabled, retry `httpx.ConnectError`, sweep `SENDING` older than a timeout into `DELIVERY_UNKNOWN`, and show the count in Operations. Also in `forward_approved` (api.py:161-189) the POST then `mark_forward` pair is at-least-once; the notifier's PK on `event_id` makes it idempotent, which is correct.
- STATUS: OPEN (latent).

### M-011 | AGENT M | Backpressure | LOW | CODE-TRACED
- CLAIM: the collector's tick queue drops the OLDEST ticks when it exceeds 50,000 (collector.py:380-394), then spools and processes what is left; dropped ticks are not recoverable and the minute bars built from them are not marked as gaps, but the condition is surfaced (`QUEUE_OVERFLOW` in /health reasons, signal_engine/health.py:67). The drain runs `sink(t)` synchronously for every tick on the engine's event loop (collector.py:484-510), so a loop stall of about 200 s would be needed at 250 ticks/s: unlikely, UNMEASURED.
- RECOMMENDED ACTION: when `dropped` increments, mark the affected symbols as `gap_open` so REST back-fill repairs the minutes; measure per-tick CPU (not done here).
- STATUS: OPEN (low).

### M-012 | AGENT M | Unbounded growth | LOW to MEDIUM | CODE-TRACED
| store | growth | bound | note |
|---|---|---|---|
| decisions + decision_evidence + observations + forecasts (orchestrator.sqlite3) | one decision per 30 s cycle (about 750/day) plus 2-3 observations per cycle, payload JSON each | NONE by design ("research records", storage.py:315) | evidence is immutable by trigger; size per row UNMEASURED; the disk guard reports growth (deploy/ops.conf DISK_STORES) but nothing prunes or archives them |
| technical/regime/breadth snapshots | pruned to 200 rows each cycle (storage.py:489,524,554) | yes | a DELETE per 30 s cycle |
| operational_events | 14-day hot window, archive-before-prune hourly | yes | operations.py:148-173 |
| alert_acks | append-only, read with a 36 h look-back | none on the table | small |
| engine_signals, idea_events, notification_inbox | per day, not pruned | none | notification_inbox select uses `limit=100000` |
| tracker equity_setups / tracked_setups | read in full every 2 s | none; equity ideas never expire | see M-005 |
| liquidity CACHE (orchestrator/ideas/liquidity.py:29) | one full option chain per (symbol, expiry) forever within the process, overwritten not evicted | bounded by the F&O universe (about 200 x expiries), each value a full chain | memory, not tied to a day; no TTL eviction |
| WAL files | no `wal_checkpoint`/`journal_size_limit` anywhere; relies on auto-checkpoint | per SQLite docs, unbounded if there is always an active reader | readers here are short-lived; session_review/readers from other processes could hold one: UNVERIFIED on the live machine |
| spool | prune keeps 3 days, only after compaction marker; max_mb cap | yes | uncompacted days are never deleted by design |
| journald | 20 GB cap, 45-day guarantee | yes | per logging.yaml |
Memory caps: only the collector (`MemoryHigh=600M`, `MemoryMax=900M`). No cap or `OOMScoreAdjust` on Orchestrator, Athena, Tracker, Insight data, AIAD, the Next.js client or Node servers.

### M-013 | AGENT M | Alert latency budget for REAL positions | OBSERVATION | CODE-TRACED
Stop/target alerts for the user's own positions are produced by the Tracker personal worker polling every `PERSONAL_TRADES_POLL_SECONDS=60` (personal_trades.py:71,749), accepting a quote up to `PERSONAL_QUOTE_MAX_AGE_SECONDS=180` (personal_trades.py:83,586), delivered to the inbox by `deliver_pending`, then picked up by alerts-fx.js on a 15 s /monitor poll. Worst case before the user hears a stop breach: about 60 s poll + up to 180 s quote age (accepted as fresh) + about 15 s dashboard poll = over 4 minutes; typical 30-75 s. This is a design number to decide, not a defect, but the user should know it (an option premium can move through a stop in that time). A just-restarted Tracker catches up on the next poll (the breach is detected late, not lost).

### M-014 | AGENT M | UI state across devices | LOW | CODE-TRACED
trade-alarm.js keeps its acknowledgements in `localStorage` (trade-alarm.js:`acknowledged-trade-events`) while alerts-fx/alert_acks use a server-side ack (alert_acks.py): acknowledging a trade alarm on the desktop does not silence the phone; the same ALERT_CE/PE event alarms on every device. Alert-fx plays an event only when `ageS <= fresh_seconds (600)` and per-device `fired` set, so a cleared browser store re-plays events younger than 10 min. (ALERT_CE/PE are unreachable in SHADOW; relevant when mode changes.)

### M-015 | AGENT M | Cycle cadence under upstream slowness | LOW | CODE-TRACED
`CycleRunner` has no overall timeout; each stage has its own 3-5 s httpx timeout, so a degraded network gives a cycle of about 20-30 s, and `wait = max(1.0, interval - elapsed)` (decision_scheduler.py:141) then re-runs almost immediately: the cadence degrades to back-to-back cycles (Kite candle, quote and breadth calls repeated every few seconds) exactly when upstream is slow. A hung joiner of `CycleRunner.run` (manual refresh) waits for the same future. The heartbeat (max_silence 300 s) catches a true hang only as STALE, which the supervisor reports but does not restart (restart is by watchdog, M-008). Recommendation: minimum spacing equal to the interval measured from cycle start to next start with a floor of interval/2, and `asyncio.wait_for` on the cycle.

### M-016 | AGENT M | Picks board | LOW | CODE-TRACED
`PicksService.evaluate` holds `self.lock` across up to `indicator_lookups_max: 15` sequential 3 s engine GETs (picks.py:`_lookups`, config/picks.yaml:26-27), so with a slow engine one evaluation can hold the lock 45 s; all /picks readers queue behind it (browser aborts at 8 s: picks-panel.js:669, the server handlers continue). Board state itself is persisted per session (formed_at, rows, events) and reloaded after restart; every evaluation rewrites every row (`PicksStore.save`, one UPSERT per row every 15 s). The liquidity loopback client (ideas/liquidity.py) is correct: TTL cache, one in-flight task per key via a shield, failures cached for one TTL (a recovered Insight is seen within 10 s; a down Insight yields NO_QUOTE, fail-safe).

### Positives (verified, so the lead can weigh trust)
- Supervisor: exceptions restart with exponential back-off, FAILED state and `ready()` feed /health (supervisor.py:96-139); `deliver_*` loops are idempotent with the outbox pattern.
- Inbox approval is a proper compare-and-swap in one transaction with the hand-off row (inbox.py `decide`).
- Early-exit ledger, alert acks, picks state, forwarding guard are durable and idempotent (except M-002b).
- Spool: sequence numbers, truncated-line isolation, ack, corrupt-line counting, caps that never delete uncompacted days.
- Every SQLite connection found sets WAL and busy_timeout (athena wealth_db, signal_engine, insight_data, tracker, orchestrator, telegram): no non-WAL writer found. Read-only uri connections without busy_timeout (replay_lab session_review.py:33) are readers only. (`athena/.../platform_service.py:23` is a docstring, not a connection.)
- The watchdog restart budget (3/h, back-off) and maintenance flag are sound; the Windows watchdog never runs `wsl --shutdown` in the freeze window.

## 4 The two 5070 Ti crashes: hypotheses derived from the code (none can be confirmed from here)

Resource profile of the stack in session (static): about 8 Python services (Athena with a 120 s ticker-intelligence scan thread, news ingestion thread, fill-capture thread and market-feed thread; Orchestrator; Tracker; Insight data; collector (cap 900 MB); AIAD API plus the `claude`/`codex` CLI subprocesses when providers say so; Ollama with qwen3:14b kept resident 08:55-16:00, `AIAD_SESSION_KEEP_ALIVE=-1`), 4-5 Node servers (Next client :3000, AIAD web :3100, Insight :4173 and :4174, LAN gateway :3001), 12 timers, plus the browser. Unit comment says "32 GB machine"; WSL default is about half of RAM. Only the collector has a memory limit.

Ranked by what the CODE supports (the T-350 list is the right frame; here are the code-side contributions and the evidence that would decide):
1. **Memory pressure in the WSL VM / Windows (consistent with T-350 cause 1).** Contributors visible in code: unbounded in-process caches (liquidity CACHE, BarCache growing during the day for hundreds of symbols x 1m bars + option bars, `store.ideas(limit=5000)` full-event loads every pass), no per-unit memory cap except the collector, a 14B model whose weights are also in page cache, Node/Next processes, and `ai-diagnose.sh` invoking AIAD/Ollama on every watchdog incident (it reuses a resident model by design). Decides: `dmesg`/journal `Out of memory`, `vmmem` peak, `free -m` history; the missing breadcrumb is a per-minute RSS/MemAvailable log.
2. **Self-inflicted restart loop (code-visible, M-003/M-004/M-008).** Event-loop stalls plus the heavy `/health` can make the watchdog restart the Orchestrator three minutes after a bad spell; each restart loses BarCache and early-exit sources. To the user this looks like "it crashed". Decides: `/var/lib/marketmind/watchdog/*.restarts`, incident files `*-auto-restart.md`, `NRestarts`.
3. **Batch catch-up at boot (M-007).** After a crash the relaunch triggers the 5-minute on-boot batch run; heavy jobs then compete with the live session, a plausible reason for a SECOND crash soon after the first. Decides: `journalctl -u mia-batches` start time vs session, `state.json`.
4. **GPU/VRAM or driver reset, sleep, Windows Update, thermal** (T-350 causes 2-5): not decidable from code; note that the stack adds GPU load only through Ollama (the collector hides the GPU with `DevicePolicy=closed`).
5. **Dashboard tab load.** A visible tab costs about 70 requests/min (table below) and the 3000 embed adds the same; hidden tabs about 28/min. Not a crash cause for the machine; it contributes to M-004.

Request load per open browser tab (from the JS; Orchestrator dashboard :8001, all panels mounted; per minute):
| source | rate | req/min |
|---|---|---|
| dashboard.js fetchAll (status, history, signals, market/nifty) + /health | 30 s | 10 |
| /monitor from alerts-fx.js (not gated on hidden) | 15 s | 4 |
| /monitor from ideas-view.js (gated) | 15 s | 4 |
| ideas-view refresh (ideas, ideas/top, inbox) | 60 s | 3 |
| alert-acks (/alerts/acks 15 s, /session/mode 30 s) | | 6 |
| picks panel / observed panel | 10 s each | 12 |
| scanner panel (+ indicators when a row is selected) | 15 s | 4 (+4) |
| engine strip, market context, outcomes | 30 s each | 6 |
| operations (batch-health, summary, events) | 15 s | 12 |
| release-ui (not gated) | 15 s | 4 |
| option-alerts (history 200, personal positions; not gated) | 60 s | 2 |
| trade-alarm (/history/latest) + one SSE connection | 30 s | 2 |
| plan panel | 60 s | 1 |
| related-charts quotes (only with a related chart open; goes to Kite uncached) | 5 s | (12) |
| TOTAL visible tab | | about 70 (about 1.2/s); about 74 with indicators; +12 Kite quote calls with a related chart |
| hidden tab (ungated pollers: fetchAll, alerts-fx, alert-acks, release, option-alerts, trade-alarm) | | about 28 |
A phone tab on the LAN/Tailscale gateway adds the same load and two proxy hops (Next rewrite, LAN gateway). Two tabs plus the :3000 page: about 3 x 70 = 210 req/min, of which /monitor is 24/min at 0.25-0.8 s of loop time each on a heavy day (M-004).

Questions for the user to settle the crash cause: Did Windows reboot (Event 41/1074/6008) or did only WSL/vmmem vanish? Was the laptop on AC with Sleep/Hibernate off? What is `.wslconfig`? `Crash-Report.cmd` output.

## 5 Cross-examination questions for other agents (what would prove me wrong)

- Agent L/I: does any code path other than GET /monitor evaluate early exit (a scheduled job outside the Orchestrator, the recorder at :8001)? I grepped the tree for `annotate_positions`, `build_monitor`, `early_exit.record` and found none. A counter-example refutes M-002(a).
- Agent E (market data): is the `/quote` batch limit of 500 symbols and the 1 req/s per key (opened) still the live account's limit (tier, `X-Kite-Version`)? If the account is exempt, M-005 weakens.
- Anyone with the live machine: transaction durations from `PRAGMA`-level tracing or `.timer` output; the median and p99 of `BEGIN IMMEDIATE` holders would size M-003. `journalctl -u mia-orchestrator | grep -i locked`.
- Agent H (engine): measured per-tick CPU of `service._on_tick` at 250 ticks/s; if under 20 percent of one core, M-011 closes.
- Agent S/I: is it acceptable that ALERT-tier STOP alerts for real positions can be about 4 minutes late (M-013)? Product decision.

## 6 Component trust table (levels per AUDIT-RULES: T0..T7)

| component | purpose | implementation (file) | reference principle | evidence | tests | replay | failure modes | severity | trust | action |
|---|---|---|---|---|---|---|---|---|---|---|
| Supervisor / worker restart | keep background loops alive | orchestrator/supervisor.py | fail visible, back-off | read + existing tests | yes (repo) | n/a | STALE not self-healed (watchdog does it) | LOW | T2 | none |
| Decision scheduler / CycleRunner | 30 s NIFTY cycle, single flight | decision_scheduler.py | bounded cadence | read | yes | n/a | M-015 cadence collapse | LOW | T2 | add floor and wait_for |
| Outbox -> inbox -> Tracker handoff | durable alert/trade path | storage.py, api.py:138-250, tracker/outbox.py | transactional outbox | read + idempotency traced | yes | n/a | M-003 loop stalls | LOW | T2 | none |
| Inbox approve (CAS) | exactly-once approval | inbox.py `decide` | compare-and-swap | read | yes | n/a | none found | LOW | T2 | none |
| Early-exit alerts | exit prompts for open positions | ideas/early_exit.py, monitor.py | M-002 | repro | yes (not this path) | study only | browser-driven; lost-alert window | HIGH | T2 (fails principle 1 and 2) | decision item M-002 |
| Signal gateway (observe/submit) | engine -> Orchestrator, idempotent | signal_router.py, signal_engine/gateway.py | idempotent, one transaction | repro | yes | n/a | M-006 (submit only) | MEDIUM latent | T2 | before submit mode |
| Tick spool / replay | crash-safe ticks | signal_engine/spool.py | durable, dedupe | read | yes | yes | M-011 queue drop | LOW | T2 | mark gaps on drop |
| Telemetry client / Operations | evidence of failures | market_observability/client.py, operations.py | principle 9 | repro | no test for poison | n/a | M-001 | HIGH | T2 | decision item M-001 |
| SQLite usage (WAL/busy_timeout) | shared state | all stores | WAL docs | grep of every connect | partial | n/a | M-003 (loop thread), WAL growth unmeasured | MEDIUM | T2 | to_thread; checkpoint policy |
| Kite request budget | stay inside 1/s, 3/s | providers.py, ideas/service.py RateLimiter, tracker_quotes.py | principle 6 | arithmetic, docs | no | n/a | M-005 | HIGH | T1/T2 | decision item M-005 |
| Idea passes + BarCache | live idea detection | ideas/service.py, barcache.py | bounded, restartable | read + timing | yes | yes | M-004 CPU on loop; M-009 restart cost | MEDIUM | T2 | chunk CPU work |
| /monitor read model | UI state | ideas/monitor.py | O(changed) | measured | yes | n/a | M-004 | MEDIUM | T4 (functionally) / T2 (load) | snapshot worker |
| Picks board | frozen board state | ideas/picks.py | durable state | read | yes | n/a | M-016 lock pile-up | LOW | T2 | none urgent |
| Liquidity loopback client | in-flight dedupe, TTL | ideas/liquidity.py | request coalescing | read | yes | n/a | memory-only cache | LOW | T2 | none |
| Alert acks | server-side ack/snooze | alert_acks.py, router | idempotent append | read | yes | n/a | trade-alarm uses localStorage (M-014) | LOW | T2 | unify |
| Batch scheduler / timers | catch-up jobs | batch_scheduler/runner.py, timers | principle 7 | code trace | yes | n/a | M-007 | MEDIUM | T2 | re-check window during run |
| Watchdog / health | self-heal | scripts/watchdog.sh, api.py /health | principle 8 | code trace | drills exist | n/a | M-008 | MEDIUM | T2 | cheap readiness |
| Notifier | Telegram delivery | telegram_bot/api.py, storage.py | at-least-once vs unknown | code trace | yes | n/a | M-010 (latent) | LOW now | T2 | before enabling |
| Resource limits | bounded footprint | systemd units | principle 3 | unit files | none | n/a | no caps except collector; WSL cap unknown | MEDIUM | T0 for caps | memory breadcrumb + `.wslconfig` |
