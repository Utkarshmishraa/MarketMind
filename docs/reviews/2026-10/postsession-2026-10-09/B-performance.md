# B - Performance review after the 9 Oct 2026 live session ("it's too laggy")

Reviewer: Claude (senior performance engineer), read-only. No code changed, no service restarted.
Measured on the live machine (LAPTOP-33V4IGM1, WSL Ubuntu-22.04) on 9 Oct 2026, 15:40-16:00 IST, after the close.
Sources:
- the session's request telemetry: `operational_events` (event `http_request`, `data.duration_ms` / `response_bytes`, 03:30-10:05 UTC = 09:00-15:35 IST);
- `journalctl -u mia-orchestrator` from 07:00;
- the DB, opened read-only (`file:...?mode=ro`);
- timed `curl` runs (8 per endpoint, post-close);
- the desk in the in-app browser (`MIA_DESK_POLL.stats()`, resource timing).

Probe scripts are in the session scratchpad (`timing.sh`, `ops3.py`, `lat2.py`, `dbstat.py`, `st4.py`, `comp.py`).

## Summary: why the desk feels laggy

1. **The Orchestrator event loop froze for 30 s at a time, back to back, from 15:00 to 15:31.** That is after the T-530 fix (deployed 13:45).
   - 59 `event_loop_blocked` events and 58 `event_loop_lag` events of 29.5-30.5 s each (two of 60 s).
   - Each freeze is exactly the 30 s `busy_timeout`: a synchronous SQLite call on the loop thread waits for a lock that another writer holds.
   - The freezes stopped only with the 15:31:40 restart.
   - The watchdog did NOT name the blocking call. The stack is cut before the innermost frames (see section 4).
2. **The two endpoints the desk depends on were slow all day, even outside the stalls.**

   | Endpoint (session) | p50 | p95 | Average body |
   |---|---|---|---|
   | `/monitor` | 5.8 s | 40.7 s | 1.6 MB |
   | `/inbox` | 4.3 s | 35.8 s | 1.6 MB |

   After the 13:45 fix (08:00-09:59 UTC) `/monitor` p50 was still 6.8-7.9 s and `/inbox` p50 4.5-5.3 s.
   - The cost is `annotate_gate`. For every row it runs a serial chain of thread hops, network calls and a synchronous daily-bars read (section 1).
   - 74 % of the inbox bytes are the `backtest` block, recomputed for rows that are already LAPSED.
3. **Every desk page load waits for `/monitor`.**
   - The desk renders "Loading..." until `/monitor` answers (`loading: !data.monitor`). With a 5.8 s p50 and a 40 s p95, that explains T-529 D9 (more than 12 s).
   - On load the desk also fires 22 data sources and about 38 static revalidations at once into one uvicorn worker. Even a 4 ms endpoint (`/test-mode`) took 1.35 s in that burst.
4. **The hot SQLite file does far more writing than the trading data needs.** `orchestrator.sqlite3` is 714 MB now (640 MB this morning, +74 MB today).
   - **Telemetry.** Every HTTP request of every service, about 105,000 per day, is one connection plus one INSERT plus one fsync'd commit into this file.
   - **Decision evidence.** `decision_evidence` is append-only, 112 KB per decision and about 700 decisions per day, so about 80 MB per day with no retention.
   - **WAL handling.** No connection is held open, so SQLite checkpoints and deletes the WAL on every last close (verified: no `-wal` file exists between calls).
5. **Equity idea latency comes from pass budgeting, not from the inbox.**
   - Bar close to detection: equity NEW_IDEA p50 459 s, p90 1,055 s, max 4,059 s. The target is 90 s.
   - Detection to inbox row: 0 s (same transaction).
   - The slow pass has a 150 s budget, but 678 symbols at the 2/s history limiter need 339 s. Each equity symbol is therefore reached only every 2-3 five-minute passes.

## 1. API latency

### 1a. Session p50 / p95 (request telemetry, 09:00-15:35 IST)

These are server-side durations (RequestTelemetry, inside gzip) and uncompressed response sizes. They are sorted by impact: p95 × count. Streams (`/events` SSE) are left out.

| Endpoint | n | p50 ms | p95 ms | p99 ms | max ms | avg KB | Who calls it |
|---|---|---|---|---|---|---|---|
| GET /api/orchestrator/monitor | 1146 | 5,821 | 40,664 | 321,152 | 533,494 | 1,595 | desk 15 s, alerts-fx 15 s, dashboard v2 60 s |
| GET /health | 390 | 75 | 60,450 | 90,416 | 90,531 | 4 | watchdog / keep-alive |
| GET /api/orchestrator/inbox | 457 | 4,262 | 35,811 | 312,260 | 525,160 | 1,613 | desk (history 60 s, forwarding 60 s), ideas view |
| GET /api/orchestrator/ideas | 127 | 150 | 85,264 | 419,059 | 510,873 | 581 | desk 60 s, review |
| GET /api/orchestrator/equity-quote | 2552 | 1,669 | 3,013 | 24,491 | 34,502 | 0.2 | Trade Tracker monitor (531 × 503) |
| GET /api/orchestrator/risk-budget | 151 | 194 | 30,258 | 60,375 | 90,335 | 2 | desk 60 s, dashboard v2 |
| GET /api/market/indices (orch) | 699 | 2,662 | 5,065 | 24,484 | 61,160 | 1.1 | dashboard.js header, dashboard v2 |
| GET /api/orchestrator/desk/watch | 410 | 3,764 | 7,119 | 9,377 | 31,179 | 11.7 | desk 15 s |
| GET /api/orchestrator/market-context | 778 | 3,040 | 3,170 | 3,492 | 31,307 | 0.3 | desk context card |
| GET /api/orchestrator/nifty-context | 266 | 3,055 | 3,440 | 3,944 | 31,997 | 3 | desk 30 s |
| GET /api/orchestrator/premarket-plan | 173 | 3,239 | 5,183 | 5,257 | 5,312 | 8.9 | desk 60 s |
| GET /api/orchestrator/desk/ai/explain | 113 | 6,294 | 20,824 | 103,776 | 111,590 | 1 | desk AI (on demand) |
| GET /api/orchestrator/risk-day | 162 | 205 | 1,070 | 24,214 | 30,848 | 1.2 | desk 30 s, dashboard v2, personal |
| GET /api/orchestrator/observed-signals | 167 | 250 | 999 | 3,462 | 30,367 | 12 | desk 10 s |
| GET /api/orchestrator/history | 156 | 27 | 245 | 30,325 | 60,327 | 624 | option-alerts 60 s, legacy |
| GET /api/orchestrator/alerts/history | 48 | 98 | 669 | 30,769 | 30,769 | 194 | desk 60 s |
| GET /api/orchestrator/personal/prices | 1624 | 34 | 119 | 227 | 4,356 | 1 | desk (1 s with an open position) |
| GET /api/orchestrator/picks | 195 | 18 | 67 | 876 | 60,864 | 23 | desk 10 s |
| GET /api/orchestrator/session/mode | 330 | 3 | 70 | 23,768 | 60,203 | 1 | desk 30 s |
| GET /api/tracker/personal/positions | 913 | 35 | 94 | 166 | 3,708 | 24 | Personal trades v2 5 s |
| GET /api/tracker/personal/prices | 1628 | 2 | 3 | 48 | 2,681 | 1 | Personal trades v2 1 s |
| Insight GET /api/market/option-chain/NIFTY | 1540 | 4,699 | 13,104 | 16,272 | 19,214 | 31 | market-context, F&O pages |
| Insight GET /api/oi/analytics/NIFTY | 957 | 4,936 | 13,695 | 16,793 | 19,957 | 39 | market-context |
| Insight GET /api/confluence/NIFTY | 967 | 4,696 | 13,861 | 16,566 | 19,325 | 15 | market-context |
| Insight GET /api/market/indices | 2036 | 2,549 | 7,587 | 9,648 | 13,411 | 1.1 | Orchestrator, dashboards |

The tail values of 24-90 s on cheap endpoints (`session/mode`, `picks`, `risk-day`, `/health`) are the loop freezes. A 3 ms handler waits behind a 30 s SQLite wait on the loop.

Hourly, key paths (UTC; 08:15 UTC = 13:45 IST, when T-530 was deployed):

| Path | 04Z p50 / p95 | 06Z p50 / p95 | 08Z p50 / p95 | 09Z p50 / p95 |
|---|---|---|---|---|
| /monitor | 4.6 s / 23.5 s | 6.2 s / 290 s | 7.9 s / 15.0 s | 6.8 s / 11.9 s |
| /inbox | 3.8 s / 166 s | 5.8 s / 106 s | 5.3 s / 9.2 s | 4.5 s / 8.6 s |

T-530 removed the multi-minute tails in the 08Z hour. The 4.5-8 s floor stayed, and the 15:00 stall came back (section 4).

### 1b. Measured now (post-close, sequential, 8 runs)

| Endpoint | p50 ms | p95 ms | raw KB | gzip KB |
|---|---|---|---|---|
| **inbox?mode=replay&view=queue&limit=500** (TEST queue, 15 s while TEST is on) | **13,388** | **13,787** | **4,340** | 406 |
| inbox?mode=live&limit=200 (desk `history`, 60 s) | 529 | 1,012 | 2,484 | 218 |
| ideas?mode=live&limit=400&notified_only=true (60 s) | 348 | 871 | 869 | 89 |
| history?limit=200 (option-alerts 60 s) | 34 | 94 | 1,089 | 33 |
| alerts/history?date=... (60 s) | 96 | 141 | 462 | 39 |
| premarket-plan | 3 | 2,837 | 9 | 3 |
| nifty-context | 14 | 2,272 | 3 | 2 |
| risk-day | 153 | 194 | 1 | 1 |
| monitor (empty queue after the close) | 2 | 212 | 23 | 5 |

The same 22 desk sources fired together (as on page load) took 4.5 s, post-close:

| Endpoint | Duration in the burst |
|---|---|
| desk/watch | 4.5 s |
| premarket-plan | 3.9 s |
| nifty-context | 3.9 s |
| inbox | 2.0 s |
| ideas | 1.5 s |
| test-mode (4 ms alone) | 1.35 s |
| monitor | 1.3 s |

### 1c. Why they are slow (code paths)

**`/inbox` and `/monitor`: `annotate_gate` (`mia/orchestrator/ideas/router.py:490-610`).** The work runs per item, in sequence. Every row of a `limit=200` history read is annotated, including LAPSED and ALERT_ONLY rows.
- Before annotation: `run_sweep` runs on every live inbox read. It opens a write transaction (`ideas/monitor.py:262-273`), so every GET is also a potential writer.
- **Per item, up to 4 `asyncio.to_thread` hops in sequence**:
  - `store.ideas(limit=5000, session=day)` (once per day);
  - `idea_backtest`;
  - `ban_status`. That is `ban_gate.status`, which runs `ban_list._schema`, an `executescript(_DDL)` of `CREATE ... IF NOT EXISTS` on every call;
  - `risk_gate.evaluate`.
- **Per pending entry card, more inline work**:
  - `liquidity.option_quote` (T-526 batch, 3 s cap);
  - `_sizing_budget`, which calls `current_budget` → `rb.load_config()`. That is a **YAML parse on the loop** plus the Athena margins HTTP call;
  - `card_risk.card_facts`:
    - `indicators()`: an HTTP GET to the signal engine with a **3 s timeout, one card after another**;
    - **`daily_series()`: `service.store.daily_bars()`, a synchronous SQLite read plus the ATR calculation, ON THE LOOP** (`ideas/card_risk.py:47-60`);
  - `personal_positions_today`, cached 30 s.
- `_attach_rr`, `_flag_invalid_levels` and `approval_decision` run on the loop (CPU).

With 10-30 pending cards in session, this chain gives the 5-8 s p50 and the 1.6 MB bodies. The 2 s `MONITOR_REUSE_SECONDS` single-flight cannot hide an 8 s build.

**Payload composition (now, `comp.py`).**
- `inbox?mode=live&limit=200`: 2,484 KB.
  - `backtest` 1,826 KB (74 %), `risk_gate` 278 KB, `payload` 271 KB, `message` 136 KB.
  - Rows: 190 of 200 are LAPSED, 9 ALERT_ONLY, 1 APPROVED.
  - The desk `history` subscriber keeps only today's decided entries. It reads `status`, `decided_at` and `category` and never the backtest.
- `ideas?...limit=400`: 869 KB, of which `events` (the full event list with `detail_json`) is 653 KB.
- `history?limit=200`: 1,089 KB, of which `nifty_context` is 523 KB. That is a full context copy per decision row, for a list view.
- `alerts/history`: 462 KB for 776 rows. That one is fine.

**3 s floor on `market-context` / `nifty-context` / `premarket-plan` / `desk/watch`.** `market_context.py:39` sets `timeout_seconds: 3.0` for 4 parallel Insight calls. The Insight endpoints it calls had session p50 4.7-6.5 s:
- option-chain/NIFTY 4.7 s;
- oi/analytics 4.9 s;
- confluence 4.7 s;
- BANKNIFTY variants 6.3-6.6 s.

So those calls time out at about 3 s on most reads (p50 3,040 ms, p95 3,170 ms) and return "unavailable" after a 3 s wait. The underlying cause is in Insight data (:8004). Its chain and OI analytics are recomputed per request under the Kite budget. That service is out of scope here and becomes its own ticket.

**N+1.**
- The per-item `ban_status` / `idea_backtest` / `evaluate` hops in `annotate_gate` are the N+1.
- `daily_series` per card and `_prev_context` per symbol (below) are N+1 synchronous DB reads.
- `store.ideas(limit=5000)` is read once per day per call. That is fine.

## 2. Frontend

### 2a. Desk v2 (`mia/orchestrator/dashboard/desk-v2.js` + the panels index.html still loads)

All shared-poller sources, from `MIA_DESK_POLL.stats()` on the live desk page, 22 sources:

| Source | Every | req/min | KB now (session) |
|---|---|---|---|
| monitor?mode=live (desk + alerts-fx, shared) | 15 s | 4 | 23 (**1,595**) |
| picks | 10 s | 6 | 36 |
| observed-signals | 10 s | 6 | 16 |
| alerts/acks | 15 s | 4 | 31 |
| desk/watch | 15 s | 4 | 1.4 (11.7) |
| personal/positions | 15 s | 4 | 0.1 |
| personal/prices | 15 s idle, **1 s with an open position** | 4 / **60** | 0.4 |
| session/mode, risk-day, nifty-context, signal-engine | 30 s | 2 each | 1-45 |
| ideas (limit 400) | 60 s | 1 | **869** |
| inbox?limit=200 (history) | 60 s | 1 | **2,484** |
| inbox view=queue limit=1 (forwarding flag) | 60 s | 1 | 0.2 (full sweep + annotate) |
| history?limit=200 (option-alerts) | 60 s | 1 | **1,089** |
| alerts/history | 60 s | 1 | 462 |
| premarket-plan, risk-budget, test-mode, ui-prefs/alert-cap | 60 s | 1 each | <10 |
| ideas/config, desk/day-policy | 300 s | 0.2 each | <6 |
| (not shared) trade-alarm history/latest | 30 s | 2 | 0.1 |
| (TEST only, never in market hours) inbox replay queue | 15 s | 4 | **4,340, 13.4 s** |

Totals for one desk tab:
- **Requests:** about 51 per minute with no open position, about 107 per minute with one.
- **JSON parsed on the browser main thread:** about 5.5 MB per minute now. In session it is about 12 MB per minute, because `/monitor` carried 1.6 MB × 4 per minute. That is 0.5-1.2 MB per minute gzipped on the wire.
- Every arriving source calls `schedule()`, then a full `M.buildDesk(...)` model rebuild and a list diff.

**Re-render vs diff (T-527).**
- The list is patched in place (`putRow`; "a changed age label rewrites that text only").
- The **case file is rebuilt from scratch** (`caseCol.replaceChildren(...)`, `desk-v2.js:879`) whenever its signature changes. The signature is a `JSON.stringify` of `steps`, which include live prices and P&L (`desk-v2.js:803`).
- With an open position, `personal/prices` ticks every 1 s. The case file of a selected position is therefore torn down and rebuilt every second. T-527 restores the scroll position afterwards, but the rebuild cost and the flicker remain.
- The strip also re-renders every 1 s (`desk-v2.js:1456`).
- A forced render measured 1-8 ms in a hidden tab with 181 rows (`stats.parts`). The real cost is the case rebuild in a visible tab, which this hidden-pane measurement could not exercise.
- **The page holds 11,993 DOM nodes**, because the legacy panels are still mounted (ideas-view, picks-, scanner-, plan-, observed-, outcomes-panel, related-charts).

**First paint (T-529 D9).**
- The page itself is fast: `/` 3-5 ms, DOMContentLoaded about 1.0 s. That includes 38 script and CSS files, 1,360 KB raw / 380 KB gzipped, with `Cache-Control: no-cache` plus ETag, so each load sends 38 conditional requests.
- The desk shows "Loading..." until `/monitor` answers, at a session p50 of 5.8 s and a p95 of 40.7 s.
- At the same moment it launches all 22 sources. The single uvicorn worker and the default thread pool serialise them, so the 15:4x burst took 4.5 s even with an empty queue.

### 2b. Dashboard v2 (`components/dashboard-v2/useDashV2.js`)

| Source | Every | Notes |
|---|---|---|
| monitor | 60 s | session p50 5.8 s; the 8 s client abort in `getJson` fires often in session |
| risk-budget, risk-day | 60 s | |
| premarket-plan | 300 s | before the open only |
| alerts/acks | 60 s | |
| session/today (Athena) | 300 s | p50 2.1 s |
| Insight indices and quotes | | 2.3-2.6 s p50 |

The client telemetry shows `/mia-backend/orchestrator/api/market/indices`: 135 of 532 requests ended with status 0 (aborted).

### 2c. Personal trades v2

| Source | Every | Session p50 / p95 |
|---|---|---|
| Tracker `/personal/positions?status=all` | 5 s (15 s idle) | 35 / 94 ms |
| Tracker `/personal/prices` | 1 s with an open position | 2 / 3 ms |
| risk-day | 60 s | |

The server side is fast. Personal trades lags only when the Orchestrator loop is frozen (risk-day) or when the Kite stream is down.

## 3. Idea pipeline latency (today, LIVE; `bar_time` = the trigger bar's CLOSE, `ideas/service.py:498`)

| Kind / event | n | close → detected p50 | p90 | max |
|---|---|---|---|---|
| EQUITY NEW_IDEA | 12 | **459 s** | 1,055 s | 4,059 s |
| OPTION IDEA | 83 | 92 s | 289 s | 2,966 s |
| OPTION ACTIVATED | 52 | 43 s | 259 s | 2,006 s |
| OPTION WATCHLIST | 74 | 114 s | 309 s | 3,279 s |
| OPTION APPROACHING | 48 | 162 s | 2,749 s | 4,709 s |

The same latency (bar close → detected) by bar hour, IST:

| Kind | 09 | 10 | 11 | 12 | 13 | 14 |
|---|---|---|---|---|---|---|
| Option p50 | 80 s | 125 s | 51 s | 160 s | 162 s | **1,766 s** |
| Equity p50 | 459 s (159-459 s) | | 4,059 s (JUBLFOOD 11:15 bar) | | 1,055 s | |

Afternoon backlog: APLAPOLLO's 13:35 bar was detected at 14:53, and NYKAA/DRREDDY's 13:50 bars at 14:50. That backlog comes from the 14:34-14:41 WSL bounce (T-549). The Orchestrator restarted 4 times in 7 minutes and caught up afterwards.

Where the time goes:
- **Detected → inbox row: 0 s** (267 of 267 matched rows; written in the same commit).
- **Inbox row → desk alert:** the desk next polls `/monitor` within 0-15 s, and that response takes 5.8 s p50 / 40 s p95. So the alert usually lands about 10-20 s after the row is written, and minutes later during a stall. Telegram forwarding is OFF.
- **Bar close → detection (equity), the dominant cost.**
  - `slow_pass` runs on the 5-minute grid with a 150 s budget (`PassTuning.slow_budget_s`).
  - It fetches 15m history through the shared history limiter at `IDEAS_KITE_HISTORY_RPS` = 2/s, with concurrency 4 for round trips only.
  - 678 equity symbols need about 339 s of limiter time. In a 150 s budget, about 44 % of the universe is reached per pass, so a given symbol is re-checked only every 2-3 passes (10-15 min).
  - The post-close scan today took 6 min 13 s for 741 symbols (10:05:05-10:11:18 UTC), about 0.5 s per symbol. That is the same limiter-bound rate.
  - The option fast lane already uses a single batch quote to arm hot symbols (`_hot_symbols`, quote limiter 1/s). Equities do not.
- **The backtest gate** adds nothing measurable to detection. It runs in the commit, and `backtest_gate_verdict` was logged 494 times. All of today's verdicts were HOLD / `CONFIG_VERSION_MISMATCH` (cache 9739335c1f27 vs live 433da5579525). That is a correctness item, not a latency one.
- **The 1/s Kite quote limiter** is not on the equity path. It limits only the fast-lane screen and option quotes.

## 4. Stalls after 13:45

**Yes, the watchdog fired.**
- 61 `event_loop_blocked` events and 60 `event_loop_lag` events in total.
  - Two isolated ones: 14:04:14 (2.4 s) and 14:41:42 (2.0 s, while the services came back after the WSL bounce).
  - **59 in a row, 15:00:23 → 15:31:09**, each lag 29.5-30.5 s (60 s at 15:06:55 and 15:22:34).
- At the same time "database is locked" was logged 4-15 times per minute by:
  - `decision_scheduler` (`decision_cycle_failed`, 27);
  - `ideas.picks` (`picks_evaluate_failed`, 22);
  - `ideas.store` (`t365_config_registry_failed`, 15);
  - `operations_probe` (supervisor restarts 1→9).
- There were also 40-66 `RuntimeError: No response returned` per minute: clients gave up during the freeze.
- It ended only with the restart at 15:31:40.

**Blocking stack named:**
- **14:04:13 (named).** `ideas/service.py:988 worker → 691 fast_pass → 818 staged_pass → 750 _hot_symbols → 430 _prev_context → self.store.daily_bars(...)`.
  - That is a synchronous SQLite read per symbol on the loop.
  - The cache `self._prev` is per day and in memory, so it is re-read after every restart (15 Orchestrator restarts today).
- **15:00-15:31 (NOT named).** The loop thread was inside a request handler: `anyio _run_coro → BaseHTTPMiddleware → RequestTelemetry (client.py:294) → CORS → ExceptionMiddleware → ...`. Then the message is cut.
  - In the journal: `... [truncated 16-19 k chars]`, from the logger's message cap, which keeps the head.
  - In `operational_events`: `sanitize()` cuts every field to 500 chars. Only 5 of 61 records reached the store at all, because the telemetry writer was blocked too.
  - The outermost frames (click / uvicorn) fill the kept part, so neither the innermost loop frame nor the lock holder survived.
  - The one surviving other-thread tail shows a telemetry writer waiting on `operations.py:86 with self._write_lock`.
  - Conclusion: a request path does a synchronous SQLite call with the 30 s `busy_timeout` while some connection held a write lock for 31 minutes. Which call, and which holder, cannot be proven from today's logs.

**Synchronous DB calls still on the loop** (code read plus an AST scan of `async def` bodies):

| Where | Call | Hit by |
|---|---|---|
| `ideas/service.py:427-434` `_prev_context` (from `_hot_symbols` :750, every fast pass) | `store.daily_bars` per symbol | **named stall 14:04** |
| `ideas/service.py:583, 613, 622` `slow_pass`; `:677` `fast_pass`; `:983` `worker`; `:270` `members`; `:375` `scan` | `store.latest_scan()`, `store.daily_bars()` | every pass |
| `ideas/card_risk.py:47-60` `daily_series` (from `card_facts`, inside `annotate_gate`) | `service.store.daily_bars` per pending card | every `/monitor` and `/inbox` read |
| `ideas/levels.py:261` `gather` | `service.store.daily_bars` | POST /levels |
| `ideas/router.py:793` `_equity_handoff_payload` | `store.ideas` | approve |
| `ideas/router.py:965-981` `link_or_404` / `link_transition` (sync helpers called from `async def link_enter/skip/unlink`) | `live.link`, `live.transition_link` (**write**) | link actions |
| `universe.py:37-58` `async def snapshot` | `self.repo.connect()` read (+ write on refresh) | api.py:525 |
| `risk_budget_router.py:57` `current_budget` | `rb.load_config()` (YAML parse, not DB) | every risk-day / risk-budget / sizing |

Still in threads but heavy (each takes a write lock or runs DDL per call):
- `ban_list._schema`: an `executescript(_DDL)` on every read, called per inbox item through `ban_status`.
- `capital_snapshot._get`: an `executescript(_SCHEMA)` on every read.
- `config_snapshot._ensure`: guarded by `_ready`. That one is fine.

`executescript` first COMMITs any open transaction and parses DDL. It is cheap alone, but it runs for every row on every poll.

Note also `storage.py:34-37`: `sqlite3.connect(timeout=min(10, busy_ms/1000))` is followed by `PRAGMA busy_timeout = 30000`, so writers wait 30 s, not 10 s. The default thread pool (`asyncio.to_thread`) has min(32, CPU+4) = 20 workers. During a lock hold, 20 queued DB calls waiting 30 s each exhaust it, and then everything that uses `to_thread` queues behind them, even with the loop free.

**DB size, indexes and retention** (`dbstat`, read-only).
- Database totals: 174,238 pages × 4 KB = **714 MB**, freelist 0, `journal_mode=wal`, `synchronous=FULL` (2), `wal_autocheckpoint` 1000.

| Table | MB | Rows | Growth / retention |
|---|---|---|---|
| decision_evidence | **340.4** | 3,117 | 582-766 rows/day × 112 KB = **~80 MB/day**. Append-only; a trigger blocks DELETE. No retention. |
| operational_events (+ timestamp index 17.9, PK 17.5) | **257.9 (+35)** | 381,384 | **105,123 rows / 53 MB today**. Retention 14 days (`config/logging.yaml`), so at steady state about 1.4 M rows / about 750 MB in this file. |
| decisions | 13.9 | 3,117 | |
| idea_daily_bars (+ PK index 6.8) | 13.7 | 225,555 | |
| operational_reports | 12.3 | 6,587 | 14 days |
| idea_events | 9.7 | 4,263 | |
| notification_inbox | 4.0 | 1,846 | index `(status, received_at)` |

- The hot trading tables are small and indexed (`inbox_status`, `idea_events_at`, `links_state`, `alert_history_session`). Index coverage is not the problem; the bulk is evidence and telemetry blobs sharing the file and lock with the trading data.
- Telemetry by source today: INSIGHT_DATA 40.9 k rows, ORCHESTRATOR 22.3 k, ATHENA 7.8 k, TRACKER 7.7 k, SIGNAL_ENGINE about 18 k glitch / volume events.
- Each telemetry event is `accept()` → `repo.connect()` → `INSERT` → commit (fsync under `synchronous=FULL`). A batch POST inserts row by row, one connection and one commit each (`operations.py:85-89, 233-238`).
- **WAL is created and deleted on every call.** No `orchestrator.sqlite3-wal` / `-shm` file was present across 6 one-second samples, and the process had 0 open SQLite fds between calls. When the last connection closes, SQLite checkpoints and deletes the WAL (https://sqlite.org/wal.html, read 9 Oct 2026). Every short-lived connection therefore pays WAL creation, a checkpoint copy into the 714 MB file with fsync, and file deletion, and the checkpoint competes for the same locks.

Other load seen today:
- `ollama.service` restarted **8,968 times** since 07:00. It crash-looped every 3 s with `bind: address already in use` until about 15:50, so the machine forked and exec'd it continuously through the session. It is stable now. This is part of T-518.
- The Orchestrator restarted 15 times between 07:26 and 15:31. Each restart drops the in-memory caches (`_prev`, barcache, monitor flights), and the re-warm happens on the loop.

## 5. Ranked fixes

Each fix becomes a board ticket first (ticket-first workflow); none is built here. The gains are expected values from the measurements above, not promises.

| # | Fix | Expected gain | Size | Risk |
|---|---|---|---|---|
| 1 | **Watchdog names the culprit.** Log the INNERMOST 25 frames of the loop thread first (e.g. `traceback.format_stack(frame)[-25:]`, newest first) in a dedicated field exempt from the 500-char `sanitize()` cut and the journal message cap; same for the holder threads. Add a per-request "slow SQLite" log (call site + wait ms) when a connection waits > 1 s. **[CODEX-OK]** (`orchestrator/loop_watchdog.py`, test: a held lock names the inner function) | The next stall is diagnosable in minutes instead of unknown | S | Very low (observer only) |
| 2 | **No synchronous SQLite on the loop.** Move to `asyncio.to_thread`: `service._prev_context`/`_hot_symbols` (batch-load all prev contexts in ONE thread call per day), `slow_pass`/`fast_pass`/`worker`/`members`/`scan` `latest_scan` + `daily_bars`, `card_risk.daily_series`, `levels.gather`, `_equity_handoff_payload`, `link_or_404`/`link_transition`, `universe.snapshot`; cache `rb.load_config()` by file mtime. Loop-callable reads use `READ_BUSY_MS` (500 ms) so a held lock gives a fast BUSY, never a 30 s freeze. Test per path: a held write lock does not stall the loop > 0.5 s (pattern of `tests/test_t530_loop_stall.py`). Split into small tickets per file, **[CODEX-OK]** each | Removes the 30 s freeze class (today: 31 min of 30 s freezes; tails of 24-90 s on 3 ms endpoints) | M | Low-medium (same calls in a thread; ordering inside one request unchanged) |
| 3 | **Take telemetry and evidence out of the hot DB.** `operational_events`/`operational_reports` to their own `operations.sqlite3`; `accept_many()` inserts a POSTed batch with one connection + `executemany` + one commit; `decision_evidence` to an `evidence.sqlite3` (or zlib-compressed payloads; JSON compresses about 5-10×; audit append-only kept). One-off migration + VACUUM of `orchestrator.sqlite3` outside the freeze | ~105 k commits/day and ~130 MB/day leave the file the trading writers lock; the DB drops from 714 MB to < 60 MB; fewer lock waits for `decision_scheduler`/`picks`/inbox writes | M | Medium (migration, archive/prune path in `market_observability/archive.py`, Operations UI reads) |
| 4 | **Keep the WAL alive and stop fsync per commit.** One process-lifetime idle connection per DB (stops the checkpoint + delete on every close); `PRAGMA synchronous=NORMAL` in WAL mode (SQLite docs: no corruption on power loss, the last transactions may roll back; needs a DECISIONS entry since alerts are persisted); stop running `PRAGMA journal_mode=WAL` on every connect (persistent per file) | Each short write goes from create-WAL + fsync + checkpoint + delete to one WAL append; expect a several-fold drop in write latency and lock hold time (re-measure with a write micro-benchmark on the live disk) | S | Low-medium (durability trade-off for NORMAL, needs a user / lead decision) |
| 5 | **Inbox / monitor diet.** (a) `annotate_gate` only for `PENDING_APPROVAL` rows; decided rows carry their stored `decision_snapshot`. (b) Backtest summary (`status`, `primary`, n, sign) in lists; full layers only in the case file / `GET /inbox/{id}`. (c) Desk `history` source uses a new `view=decided_today` (or `fields=lite`) instead of `limit=200` full rows. (d) `history?limit=200` drops `nifty_context` (523 KB) from list rows; `ideas?limit=400` returns `events="compact"`. (e) The forwarding flag moves into `/monitor` or `/session/mode` (it currently runs a sweep + annotate every 60 s for one boolean). Server params S, desk switch **[CODEX-OK]** | inbox 2.5 MB → ~0.3 MB and 0.5-5 s → < 0.3 s; desk JSON parse 5.5 → ~1.5 MB/min (12 → ~4 in session) | S-M | Low (read-only shapes; tests on desk-model inputs) |
| 6 | **Make `annotate_gate` concurrent and cached.** One thread call for all per-item store work (backtest lookups, ban status once per day, evaluate) instead of 3-4 hops per item; `card_facts` indicators per underlying gathered and cached 15 s (it now waits up to 3 s serially per card); backtest lookup cached per (symbol, family, side, session) | `/monitor` 6-8 s p50 → < 1 s with 20 pending cards; first paint follows | M | Medium (fail-closed semantics must stay: a missing quote is still NO_QUOTE) |
| 7 | **Desk load and render.** (a) Paint the list from the last `/monitor` kept in `sessionStorage` (labelled with its age) while the fresh one loads; stagger the 22 initial loads (monitor first, 60 s/300 s sources after 2-5 s). (b) Exclude live price/P&L from the case-file signature and patch those cells in place (T-527 follow-up), so a 1 s price tick never rebuilds the case file. (c) Drop picks/observed to 30 s outside 09:15-15:30. (d) Stop mounting legacy panels on the v2 desk (12 k DOM nodes). (b)/(c) **[CODEX-OK]** | "Loading..." gone on a warm reload; no 1 Hz rebuild; ~51 → ~35 req/min idle | S-M | Low (presentation only; honest-data label for the cached paint) |
| 8 | **Equity latency (T-523).** Equity fast lane: the existing batch-quote screen (`_hot_symbols`) also arms equity symbols within X ATR of their trigger for the next 15m close; the slow pass keeps the rest. Or split the history budget so the 15m equity pass covers the hot set within 90 s | equity close→detected p50 459 s → < 90 s for hot symbols | M | Medium (limiter budget shared with options; the Kite historical-data rate limit must hold; its value must be confirmed from Kite's own docs with URL and date under D-004, not taken from this review) |
| 9 | **Insight data 4.7-6.5 s p50** (option-chain / OI / confluence) vs the 3 s market-context timeout: cache per symbol in Insight for the bar interval, and align the Orchestrator timeout with an explicit "stale, age N s" answer | nifty-context / premarket / desk-watch 3 s → < 0.3 s, fewer "unavailable" cards | M | Low |
| 10 | **Ops hygiene.** Fix the Ollama crash loop (8,968 restarts; T-518); count Orchestrator restarts per session on the operations page | Less CPU/journal churn; fewer cold caches | S | Low |

Order of work: 1 → 2 → 4 → 5 → 3 → 6 → 7 → 8 → 9.
- Fixes 1, 2, 4 and 5 are each small or medium and attack the freezes and the 5-8 s floor directly.
- Fix 3 is the structural one for the DB size and lock contention.
- Re-measure after each fix with the same `ops3.py` aggregation of `http_request` telemetry (p50/p95 per path per hour).

## Appendix: how to reproduce

```bash
# session p50/p95 per path (read-only)
MSYS_NO_PATHCONV=1 wsl.exe -d Ubuntu-22.04 -u root -- /opt/mia/.venv/bin/python <scratchpad>/ops3.py
# loop stalls
wsl.exe -d Ubuntu-22.04 -u root -- journalctl -u mia-orchestrator --since "2026-10-09 13:45" | grep -E "event_loop_(lag|blocked)"
# idea latency
MSYS_NO_PATHCONV=1 wsl.exe -d Ubuntu-22.04 -u root -- /opt/mia/.venv/bin/python <scratchpad>/lat2.py
```
