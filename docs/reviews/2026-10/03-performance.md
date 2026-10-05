# 03 — Performance review (T-232, Performance track)

Reviewer role: Performance Tester (Claude session, read-only). Date: 5 Oct 2026, 17:40–18:15 IST, market closed.
This is a measurement report. Nothing here is built until the PMO go-ahead is on the board.

## 0. Scope, machine and caveats

| Item | Value |
|---|---|
| Machine | Windows 11 + WSL2 Ubuntu-22.04, RTX 2060 dev/study machine; `.wslconfig`: memory 6 GB, 4 processors, swap 2 GB, mirrored networking |
| Deployed code | `/opt/marketmind` at `e5ca6aa` (deployed 17:34:07 IST). Review branch `product-review-2026-10` is at `26d1e91`; file:line references below are from the branch checkout |
| Services measured | mia-athena :8000, mia-orchestrator :8001, mia-tracker :8002, mia-client :3000, mia-insight-data :8004, aiad-api :8766, aiad-web :3100 (all started 17:34:03–17:34:17) |
| Method limits | GET only against live services; every non-GET the pages tried to send in the browser runs was answered inside the test browser and never reached a service; DBs opened `mode=ro`; no restarts, no Kite calls of my own |

Caveats that affect the numbers:

1. **Not the live machine.** The live session ran on the RTX 5070 Ti. Absolute latencies there will be lower; ratios, payload sizes, request counts and growth rates carry over.
2. **Background load during the tests.** `mia-batches` was running `replay_lab.backtest.cli fetch` (about 10 % of one core, 2 Kite requests/s) and the user's own browser tabs were polling the Orchestrator (116 requests/min before I started, §2.3).
3. **Market closed.** Quote and option-chain paths were not under live load. Session-time latencies are taken from the Operations table of this machine (03:45–10:00 UTC on 5 Oct), not re-measured.
4. Loopback numbers are from inside WSL (`127.0.0.1`). Windows-side `localhost` adds a connection penalty measured separately (§1.4).
5. The gate-cache build (`backtest_run --gate`) has never completed on this machine, so its duration is not measured (§6).

Scripts used (scratch, not committed): `bench.py` (latency), `conc.py` (bursts), `pages.cjs` (Playwright/Chromium 1194, CDP), `restarts.py` (journald), `dbq*.py` (read-only SQLite), `wbench.py` (offline insert benchmark).

---

## 1. API latency

Method: `python3 bench.py` inside WSL, stdlib `urllib`, one new connection per request, `Accept-Encoding: identity`. Per endpoint: 30 sequential requests, then one burst of 10 concurrent. All 40 requests returned HTTP 200 for every row. Flags: **L** = sequential p95 > 300 ms, **S** = payload > 500 KB.

### 1.1 Orchestrator :8001

| Endpoint | seq p50 ms | seq p95 ms | seq max ms | burst-10 p50 ms | burst-10 max ms | Payload KB | Flag |
|---|---:|---:|---:|---:|---:|---:|---|
| `/api/orchestrator/monitor?mode=live` | 228 | 325 | 423 | 2,065 | 2,068 | 15 | **L** |
| `/inbox?mode=live&view=queue&limit=1` | 41 | 62 | 74 | 358 | 360 | 0.2 | |
| `/inbox?mode=live&view=queue` | 39 | 170 | 337 | 427 | 429 | 0.2 | |
| `/inbox?mode=live&limit=200&segment=FNO` (what the UI sends) | 665 | 2,069 | 2,515 | 6,689 | 6,827 | 624 | **L S** |
| `/inbox?mode=live&limit=200&segment=STOCK` | 841 | 1,117 | 1,267 | 9,064 | 9,077 | 471 | **L** |
| `/ideas?mode=live&limit=400&notified_only=true` | 909 | 1,740 | 2,079 | 7,813 | 8,002 | 577 | **L S** |
| `/ideas?mode=live&limit=400&notified_only=false` | 1,142 | 1,784 | 2,127 | 9,589 | 9,666 | 1,842 | **L S** |
| `/ideas/top?n=10` | 414 | 1,064 | 1,655 | 3,397 | 3,409 | 38 | **L** |
| `/api/orchestrator/status` | 5 | 12 | 132 | 50 | 55 | 3.6 | |
| `/health` | 43 | 102 | 106 | 167 | 176 | 0.8 | |
| `/history?limit=200` | 22 | 69 | 211 | 304 | 307 | 530 | **S** |
| `/history?limit=50` | 10 | 53 | 279 | 220 | 278 | 129 | |
| `/api/operations/summary` | 108 | 850 | 935 | 7,414 | 7,417 | 1.8 | **L** |
| `/api/operations/events` | 10 | 942 | 1,435 | 104 | 182 | 48 | **L** |
| `/batch-health` | 29 | 304 | 1,407 | 285 | 287 | 13 | **L** |
| `/release` | 17 | 58 | 73 | 214 | 218 | 1.4 | |
| `/test-mode` | 7 | 63 | 117 | 56 | 57 | 0.5 | |
| `/personal/positions` | 45 | 94 | 148 | 328 | 340 | 1.5 | |
| `/market/nifty` | 8 | 25 | 87 | 80 | 93 | 6.4 | |
| `/signals` | 6 | 18 | 158 | 33 | 34 | 1.3 | |
| `/replay/ideas/report` | 25 | 37 | 78 | 215 | 218 | 93 | |
| `/watch/catalogue` | 22 | 33 | 62 | 245 | 255 | 53 | |
| `/api/market/indices` | 9 | 189 | 311 | 38 | 44 | 1.3 | |
| `/dashboard` (HTML) | 4 | 7 | 8 | 29 | 31 | 14 | |
| `/api/runtime` | 2 | 4 | 5 | 9 | 13 | 0.1 | |

The burst column shows the service is effectively single-lane: ten concurrent `/ideas` calls take 9.6 s for the last one, close to 10 × the single-call time. Cause in §7.

Same endpoints during the live session on this machine (Operations table, 03:45–10:00 UTC, server-side duration):

| Path | n | p50 ms | p95 ms | p99 ms | max ms |
|---|---:|---:|---:|---:|---:|
| `/api/orchestrator/inbox` | 752 | 656 | 835 | 1,652 | 2,619 |
| `/api/orchestrator/ideas` | 566 | 1,044 | 1,176 | 2,232 | 2,764 |
| `POST /api/orchestrator/refresh` | 749 | 860 | 1,511 | 2,266 | 6,113 |
| `/api/orchestrator/history` | 13,434 | 20 | 71 | 183 | 2,701 |
| `/health` | 1,501 | 39 | 120 | 267 | 3,049 |

### 1.2 Charts (`/api/orchestrator/watch/chart`, 60 s server cache warm)

| Token / timeframe | seq p50 ms | seq p95 ms | seq max ms | burst-10 p50 ms | Payload KB |
|---|---:|---:|---:|---:|---:|
| NIFTY 50 (256265) 1m | 48 | 148 | 257 | 434 | 261 |
| NIFTY 50 5m | 66 | 247 | 1,358 | 422 | 261 |
| NIFTY 50 15m | 39 | 117 | 235 | 406 | 247 |
| NIFTY 50 60m | 27 | 65 | 110 | 212 | 142 |
| NIFTY option (10418434) 1m | 50 | 240 | 476 | 432 | 281 |
| NIFTY option 5m | 48 | 172 | 226 | 517 | 281 |
| NIFTY option 15m | 28 | 107 | 670 | 374 | 147 |
| NIFTY option 60m | 10 | 13 | 167 | 111 | 35 |

These are cache hits (40–65 ms is only re-serialising 250 KB of JSON). Cold cost is in §3.

### 1.3 Tracker, Athena, Insight data, client proxy

| Endpoint | seq p50 ms | seq p95 ms | seq max ms | burst-10 max ms | Payload KB | Flag |
|---|---:|---:|---:|---:|---:|---|
| tracker `/api/tracker/personal/positions` | 14 | 16 | 37 | 154 | 51 | |
| tracker `/api/tracker/status` | 1.2 | 1.7 | 2.3 | 6 | 0.04 | |
| tracker `/api/tracker/risk-day` | 1.8 | 2.2 | 2.4 | 9 | 0.2 | |
| athena `/health` | 1.5 | 2.1 | 2.3 | 14 | 0.02 | |
| athena `/news` | 2.5 | 6.6 | 9.0 | 19 | 1.5 | |
| athena `/news/consolidated` | 1.9 | 2.9 | 3.0 | 14 | 0.02 | |
| athena `/settings` | 15 | 20 | 31 | 115 | 0.8 | |
| athena `/broker/kite/status` | 1.9 | 3.2 | 6.6 | 14 | 0.2 | |
| athena `/development/board` | 7 | 16 | 18 | 101 | 114 | |
| athena `/session/today` | 406 | 1,046 | 2,177 | 4,533 | 0.7 | **L** |
| athena `/operations/batches` | 53 | 68 | 78 | 587 | 4.2 | |
| insight-data `/api/sources` | 1.5 | 2.5 | 69 | 9 | 1.2 | |
| insight-data `/api/market/indices` | 1.3 | 2.3 | 45 | 9 | 1.1 | |
| insight-data `/health` | 1.4 | 2.4 | 6.1 | 6 | 0.2 | |
| client `:3000/api/settings` (proxy) | 20 | 27 | 34 | 199 | 0.8 | |
| client `:3000/mia-backend/tracker/.../personal/positions` | 16 | 19 | 22 | 124 | 51 | |

Tracker, Insight data and most of Athena are well inside any reasonable budget. Slow paths outside the request list, from today's Operations table: athena `/finance/forecast` avg 1,407 ms (max 15.6 s, n=93), `/broker/kite/diagnostics` avg 1,137 ms, insight-data `/api/market/option-chain/NIFTY` avg 441 ms (max 1.35 s, n=266).

### 1.4 Windows-side `localhost` penalty

Method: `curl` from Windows (Git Bash), 20 requests per URL, new connection each.

| URL | p50 ms | p95 ms |
|---|---:|---:|
| `http://localhost:8001/api/orchestrator/status` | 213 | 245 |
| `http://127.0.0.1:8001/api/orchestrator/status` | 4.9 | 29 |
| `http://localhost:8001/api/orchestrator/monitor?mode=live` | 425 | 517 |
| `http://localhost:3000/dashboard` | 213 | 226 |

`curl -4 localhost` connects in 19 ms; `curl -6 localhost` never connects (21 s timeout); default `curl localhost` spends 211 ms in connect. Every service binds `127.0.0.1` only, so `localhost` first tries `::1` and falls back. A second request on the same kept-alive connection took 3.6 ms. In a browser the cost is paid per new connection, not per request; uvicorn's default keep-alive is 5 s, so every poll slower than 5 s (15 s, 30 s, 60 s timers) may reconnect. I measured this with curl only; the size of the effect inside Chrome is not measured.

---

## 2. Page weight and load

Method: `node pages.cjs` — Playwright Chromium (headless, 1440×900), one fresh context per page, CDP `Network.*` for transfer bytes, Navigation Timing + `largest-contentful-paint` observer, `HeapProfiler.collectGarbage` + `Runtime.getHeapUsage`. Load phase = navigation + 10 s. Then all ten pages idle together for 120 s. Then the two Orchestrator pages stayed open another 601 s.

### 2.1 Load

| Page | Requests (first 10 s) | Transfer total | HTML | JS | CSS | XHR/fetch | DCL ms | load ms | LCP ms |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Orchestrator `:8001/dashboard` | 48 | 6.95 MB | 14 KB | 477 KB (10 files) | 47 KB | 35 req / 6.42 MB | 152–1,426 | 161–1,429 | 2,144–3,136 |
| Orchestrator, Markets tab clicked | 51 | 6.95 MB | 14 KB | 477 KB | 47 KB | 38 req / 6.42 MB | 113–211 | 128–224 | 152–232 |
| Athena `/dashboard` | 59 | 291 KB | 5 KB | 220 KB (25 chunks) | 24 KB | 30 req / 41 KB | 33 | 105 | 588 |
| Athena `/session` | 54 | 288 KB | 6 KB | 220 KB | 22 KB | 26 req / 40 KB | 30 | 95 | 108 |
| Athena `/personal-trades` | 46 | 278 KB | 4 KB | 220 KB | 22 KB | 17 req / 31 KB | 27 | 94 | 304 |
| Athena `/orchestrator` (iframe of the dashboard) | 87 | 6.69 MB | 17 KB | 696 KB (34) | 69 KB | 47 req / 5.91 MB | 42 | 196 | 68 (shell only) |
| Athena `/news` | 44 | 274 KB | 4 KB | 220 KB | 24 KB | 15 req / 26 KB | 49 | 89 | 156 |
| Athena `/settings` | 50 | 274 KB | 6 KB | 220 KB | 22 KB | 22 req / 26 KB | 63 | 163 | 164 |
| Athena `/batches` | 48 | 274 KB | 3 KB | 220 KB | 24 KB | 19 req / 26 KB | 32 | 83 | 232 |
| Athena `/development` | 44 | 299 KB | 4 KB | 220 KB | 24 KB | 15 req / 51 KB | 37 | 94 | 296 |

Ranges are the two runs (a 5-second smoke run and the full run). The 1,426 ms DCL on the Orchestrator page was a 1,233 ms time-to-first-byte: the HTML request waited behind another request on the blocked event loop (§7).

Findings:

- **The Athena client is light and fast**: about 280 KB gzip per page, DCL under 65 ms, LCP under 600 ms. Reload cost is identical (no gain from cache was visible in headless contexts).
- **The Orchestrator dashboard downloads 6.4 MB of JSON in its first 10 seconds**: five `/history?limit=200` responses (527 KB each) plus `/ideas` (577 KB), charts and inbox. Static assets are only 538 KB.
- **The Orchestrator serves nothing compressed.** No `Content-Encoding` on any response (no gzip middleware in `orchestrator/api.py`). Measured with `gzip -6`:

| Response | Raw | gzip | Ratio |
|---|---:|---:|---:|
| `/history?limit=200` | 534.6 KB | 19.7 KB | 3 % |
| `/ideas?limit=400&notified_only=true` | 590.4 KB | 54.4 KB | 9 % |
| `/inbox?limit=200&segment=FNO` | 638.6 KB | 42.5 KB | 6 % |
| `/watch/chart` (5m) | 267.2 KB | 57.0 KB | 21 % |
| `chart-library.js` | 318.4 KB | 62.0 KB | 19 % |
| `ideas-view.js` | 98.7 KB | 27.9 KB | 28 % |

- Largest responses on load: `/ideas` 577 KB, `/history` 527 KB (×5), `/inbox` up to 624 KB, `/watch/chart` 237–281 KB each, `chart-library.js` 318 KB.
- Dashboard assets are sent `Cache-Control: no-cache` with an ETag (`api.py:285`), so each reload revalidates 12 files; that is cheap and correct.

### 2.2 Requests per minute while idle (measured, 120 s window, then 601 s for the Orchestrator)

| Page | Requests/min | Transfer/min | What dominates |
|---|---:|---:|---|
| Orchestrator dashboard (default tab) | 73–75 | **18.0–19.1 MB** | `/history` 31.5–33/min × 494 KB = 15.6–16.3 MB/min |
| Orchestrator, Markets tab | 76–78 | **17.3–18.4 MB** | same, plus `/api/market/quotes` 12/min |
| Athena `/orchestrator` | 72 | 17.7 MB | the iframe: same as the dashboard |
| Athena `/dashboard` | 21 (10.5 are telemetry POSTs) | 18 KB | scan status 3/min, quotes 2/min |
| Athena `/session` | 15 (7 telemetry POSTs) | 27 KB | personal positions/trades 2/min each |
| Athena `/batches` | 12 (6 telemetry POSTs) | 9 KB | three 30 s polls |
| Athena `/personal-trades` | 6 (4 telemetry POSTs) | 12 KB | positions 2/min |
| Athena `/development` | 4 (2 telemetry POSTs) | 59 KB | board 2/min × 29 KB |
| Athena `/news` | 2 (1 telemetry POST) | 4 KB | news 1/min |
| Athena `/settings` | 0 | 0 | — |

Telemetry POST counts are what the page tried to send; my harness answered them locally, so production counts may differ slightly.

Orchestrator dashboard, measured per path against the poll interval in code:

| Path | Measured /min | Code interval | Source |
|---|---:|---|---|
| `GET /history?limit=200` | 31.5–33 | 2 s + 60 s | `dashboard/trade-alarm.js:55` (`setInterval(poll,2000)`, no hidden check), `option-alerts.js:207` |
| `GET /watch/chart` | 6.0 | 60 s × 4 timeframes per open panel (+ related charts) | `option-alerts.js:207`, `related-charts.js:90` |
| `GET /api/market/quotes` (Markets tab) | 12 | 5 s | `related-charts.js:89` |
| `GET /monitor?mode=live` | 3.5–3.9 | 15 s (`monitoring.poll_seconds`) | `ideas-view.js:1405` |
| `GET /api/operations/summary`, `/events`, `/batch-health` | 4.0 each | 15 s | `operations.js:35` |
| `GET /release` | 4.0 | 15 s | `release-ui.js:41` |
| `POST /api/orchestrator/refresh` | 2.0 | 30 s | `dashboard.js:4`, `dashboard.js:420` |
| `GET /status`, `/signals`, `/market/nifty`, `/health` | 2.0 each | 30 s (after each refresh) | `dashboard.js` `fetchAll` |
| `GET /ideas`, `/ideas/top`, `/inbox` | 1.0 each | 60 s | `ideas-view.js:1557` |

### 2.3 Cross-check against the Operations table

- 10 minutes before my tests started, with only the user's own tabs open: Orchestrator received 1,164 requests (116/min), of which `/history` 485 (48.5/min, avg 24.9 ms) and `/watch/chart` 136 (avg 355 ms).
- 5 Oct session on this machine (03:45–10:00 UTC): 13,434 `/history` requests = 35.8/min at 482 KB average = **17.3 MB/min, about 6.5 GB over the session** for one open dashboard, all uncompressed JSON parsed and discarded (all 200 rows are `NO_TRADE` decisions; the client filters for `ALERT_CE`/`ALERT_PE`, and an SSE stream `/api/orchestrator/events` already delivers new decisions, `trade-alarm.js:45`).
- All day (UTC 5 Oct): `/history` 29,919 requests, the most-called path in the system.

### 2.4 JS heap and main-thread cost (leak check)

| Page | Heap after load | after 2 min idle | after +10 min | DOM nodes | Listeners | Canvases |
|---|---:|---:|---:|---:|---:|---:|
| Orchestrator dashboard | 4.77 MB | 4.60 MB | 4.69 MB | 18,787 (constant) | 278 (constant) | 14 |
| Orchestrator, Markets tab, charts open | 5.94 MB | 6.24 MB | 6.39 MB | 18,786 (constant) | 291 (constant) | 14 |
| Athena pages | 2.7–4.0 MB | 2.9–4.7 MB | not run | 308–4,604 | 315–462 | 0 |

No leak in 12 minutes: heap flat within 0.15 MB, node and listener counts unchanged, even though each page received about 190 MB of JSON in the 10-minute window. Main-thread time while idle: 0.67–0.74 s per minute (about 1.2 % of one core), script time 0.04–0.05 s per minute. Client render cost is not a problem; the waste is network and server side. A longer soak (a full 6-hour session, with positions opening and closing) was not run.

---

## 3. Chart cost

| Measure | Value | Source |
|---|---|---|
| Payload per chart response | 35–281 KB raw (500 candles, 5 EMAs, supertrend, VWAP, volume, RSI, signals); 57 KB if gzipped | §1.2, §2.1 |
| Server time, cache hit | 10–66 ms p50 | §1.2 |
| Server time, all requests today (n=8,333) | p50 93 ms, p90 1,166 ms, p95 1,298 ms, p99 2,187 ms, max 9,568 ms | Operations table |
| Share slower than 300 ms / 1 s | 25.6 % / 12.3 % | Operations table |
| 5xx | 197 (2.4 %) | Operations table |
| Requests per open panel | 4 timeframes (1m, 5m, 15m, 60m) every 60 s = 4/min, about 1 MB/min | `option-alerts.js:5`, `:207` |
| Chart instances per open panel | 12 (price + volume + RSI for each of 4 timeframes); each refresh calls `setData` on 10 series with the full 500 bars | `option-alerts.js` `loadFrame` |
| Server cache | 60 s TTL, 50 entries, `Semaphore(2)` around hit and miss alike | `orchestrator/api.py:316-317`, `:407-429` |

Findings:

1. **Cache TTL equals the client refresh interval (60 s), so most scheduled refreshes miss** and go to Kite: the p90 of 1.17 s is the cold path. Each open panel costs about 4 Kite historical calls per minute, on the same key the nightly fetch paces at 2 req/s against a 3 req/s limit.
2. The cache check sits inside the 2-slot semaphore, so cache hits queue behind two slow Kite fetches.
3. Every refresh re-sends and re-renders all 500 bars; only the last one or two bars changed.
4. Refresh timers in `option-alerts.js:207` and `trade-alarm.js:55` do not check `document.hidden` (other modules do: `operations.js:35`, `related-charts.js:90`, `ideas-view.js:1410`).

---

## 4. Server resources

### 4.1 Processes (38 minutes after the 17:34 restart; method: `/proc/<pid>/status`, `ps`)

| Service | RSS MB | Peak RSS MB | Threads | Open fds | CPU s in 2,223 s | Avg CPU of one core |
|---|---:|---:|---:|---:|---:|---:|
| mia-orchestrator | 365 | 366 | 15–20 | 22–55 | 736 | 33 % (13 % in the first 10 min, before my load) |
| mia-athena | 320 | 324 | 16 | 32–35 | 119 | 5.3 % |
| aiad-api | 184 | 202 | 5 | 43 | 18 | 0.8 % |
| mia-insight-data | 119 | 120 | 8 | 16 | 9.7 | 0.4 % |
| mia-client (Next.js) | 117 | 153 | 11 | 19 | 12.6 | 0.6 % |
| aiad-web | 95 | 143 | 15 | 25 | 2.0 | 0.1 % |
| mia-tracker | 65 | 66 | 14 | 14 | 22 | 1.0 % |
| mia-insight (node) | 38 | 53 | 11 | 20 | 0.5 | 0 % |

- Whole VM: 5,929 MB total, 1.6–1.9 GB used, 3.8–4.0 GB available, 600–650 MB in swap. No OOM kills since 2 Oct. PSI memory `some avg300` 0.03 %; CPU `some avg300` 3.06 %.
- **Orchestrator RSS grew from 234 MB (10 min after start) to 366 MB (38 min)** while I was benchmarking the list endpoints; it stayed at 365–374 MB for the last 10 minutes. No unit has `MemoryMax`/`MemoryHigh` (all `infinity`). I cannot say from 38 minutes whether this is a leak or allocator high-water; there is no RSS history because `/api/runtime` reports `working_set_bytes` only on Windows (`market_observability/client.py:130-145`).
- Even with a single open dashboard the Orchestrator used 13 % of a core at rest, most of it serialising `/history`.

### 4.2 Databases (method: `dbstat`, read-only)

| Database | Size | Largest tables | Journal mode |
|---|---:|---|---|
| `orchestrator/data/orchestrator.sqlite3` | 634 MB at 17:44 → 653 MB at 18:10 | `decision_evidence` 341 MB (3,333 rows), `operational_events` 210 MB + 34 MB indexes (362,377 rows), `idea_daily_bars` 20 MB, `decisions` 13 MB, `operational_reports` 6.5 MB | WAL, autocheckpoint 1000, `auto_vacuum=0` |
| `athena/data/news.db` | 236 MB | `news_history` 145 MB (95,920 rows), RAG tables 53 MB, `ticker_universe` 16 MB | WAL |
| `/var/lib/aiad/AIAD/knowledge.sqlite3` | 115 MB (+3.7 MB WAL) | not inspected (AIAD) | WAL |
| `/var/lib/mia/insight-data/snapshots.db` | 5.4 MB (one session) | `chain_rows` 3.8 MB | WAL |
| `replay_lab/data/replay.sqlite3` | 3.1 MB | — | — |
| `trade_tracker/data/tracker.sqlite3` | 0.33 MB | `personal_events` 99 rows, `personal_positions` 20 | WAL |

No `-wal` file was present for the Orchestrator, Tracker or Athena databases at inspection: every access opens and closes its own connection (`orchestrator/storage.py:28-42`, `ideas/store.py:60-70`), so the WAL is checkpointed and removed each time the last connection closes.

### 4.3 Growth per day

| Store | Measured per day | Pruning | 30 days | 90 days | 365 days |
|---|---|---|---:|---:|---:|
| `decision_evidence` | 6.6 MB (3 Oct), 65 MB (4 Oct), 93 MB (2 Oct), **180 MB (5 Oct, 1,726 decisions × 104 KB)** | **None; `BEFORE DELETE` trigger forbids it** (`storage.py:99-104`) | 1.8–4 GB | 5–12 GB | 20–45 GB |
| `operational_events` | 39k–150k rows, 25–95 MB (2–5 Oct here); the live laptop logged 42.9k rows on 5 Oct | Rows older than 14 days deleted every 60 s (`operations.py:112`); file never shrinks (no VACUUM) | 0.4–1.3 GB steady | same | same |
| `news_history` | 15k–33k rows, 16–36 MB | none found in `athena/app/ai/src` | 0.8 GB | 2.3 GB | 9.5 GB |
| ideas + idea_events + inbox | about 133 ideas, 476 events, 138–387 inbox rows; under 1 MB | none | 30 MB | 90 MB | 0.3 GB |
| `operational_reports` | 720–1,415 rows, about 1.5 MB | 14 days | 20 MB steady | same | same |
| Insight snapshots + archive | 5.4 MB + 1.9 MB per session | `INSIGHT_SNAPSHOT_DAYS`, archive kept | 0.1 GB | 0.2 GB | 0.5 GB (archive) |
| Tracker | 99 events, 0.33 MB total | none | 10 MB | 30 MB | 0.1 GB |
| Backtest bar cache | 558 MB with 300 of 746 symbols' 5-minute bars fetched | none (cache) | about 1.5–3.5 GB once complete (estimate) | — | — |
| journald | 17–50 MB on normal days, **361 MB on 3 Oct** | `SystemMaxUse=500M`, `MaxRetentionSec=30day` (`/etc/systemd/journald.conf.d/mia.conf`) | capped at 500 MB | same | same |

Projections assume 22 trading days per 30 and 250 per year; the evidence range is "one dashboard tab during market hours" (78 MB) to "today's observed" (180 MB).

Three points matter more than the totals:

1. **`decision_evidence` grows with the number of open browser tabs.** Decisions are created by `POST /api/orchestrator/refresh` (`api.py:976`), and the only caller is the dashboard's 30-second timer (`dashboard.js:420`). 5 Oct: 1,680 refresh POSTs, 1,726 decisions. One tab = 2 decisions/min = 12.5 MB/hour of undeletable evidence; a second tab doubles it; no open tab means the NIFTY pipeline does not run at all. This is also an architecture finding (pipeline cadence should not depend on a browser) and is passed to the Architecture track.
2. **The journald cap is too small for "all logs kept".** At 500 MB the journal currently reaches back only to 3 Oct 03:11 (the oldest entry), and a single noisy day (3 Oct: 118,707 entries, 361 MB) can push out a week. 42 % of today's entries are systemd start/stop lines from the every-minute watchdog and the every-2-minutes AIAD intake.
3. **Disk is not a constraint today**: WSL root 15 GB used of 1,007 GB (virtual), C: 511 GB free, D: 221 GB free. `/opt/marketmind` 4.2 GB, `/var/lib/mia` 483 MB, `/var/lib/aiad` 138 MB.

### 4.4 What the Operations telemetry itself costs

| Measure | Value | Method |
|---|---|---|
| Events per minute, session hours (04–09 UTC) | 95–111 | Operations table, per hour |
| Events per minute, busiest hour | 508 (00 UTC, repeated deploys) | same |
| Events today by type | `http_request` 93k (ORCHESTRATOR 62,005; ATHENA 13,493; TRACKER 12,393; CLIENT 3,320), `application_log` 43k | same |
| Row cost | 405–578 bytes payload, about 630 bytes on disk with both indexes | `dbstat` |
| Write latency | p50 3.5 ms, p95 5.4 ms, max 15 ms per event with the service's connect → 3 PRAGMAs → insert → commit → close pattern; 0.5 ms p50 on a persistent connection; `synchronous=FULL` | `wbench.py`, 2,000 inserts on a throwaway DB on the same ext4 volume |
| Transport | one HTTP POST per event, one event per request, from every service and from the browser (`market_observability/client.py:67-87`, `athena/app/client/lib/telemetry.js:17-28`) | code |
| Read cost | `/api/operations/summary` loads and `json.loads` up to 10,000 payloads per call: 108 ms p50, 850 ms p95, polled every 15 s per open dashboard | §1.1, `operations.py:66-70` |

Findings:

- Write cost is small (about 0.4–1.8 s of writer time per minute). The cost is in volume and in the read side.
- **34,306 of today's rows are `application_log` events from logger `athena.app` with no fields at all** (INFO, empty `fields`): 23 % of the table for zero information.
- The dashboard's own 2-second `/history` poll is 48 % of all `http_request` rows from the Orchestrator (29,919 of 62,005).
- Events from Orchestrator loggers (`orchestrator.ideas.monitor`, `orchestrator.ideas.backtest_gate`) are stored under service `NOTIFIER`, and Tracker loggers under `ATHENA`/`TRACKER` inconsistently; per-service counts in reports are therefore not reliable. Not a performance defect; noted for the Architecture track.
- Under event-loop stalls the telemetry POST (2 s client timeout, `client.py:78`) is abandoned mid-request and the Orchestrator logs an unhandled `starlette.requests.ClientDisconnect` with a 60-line traceback (`operations.py:132`): 29 today, 11 of them caused by my bursts.

---

## 5. Startup, update and restart

Method: `journalctl -o json` since 2 Oct, pairing systemd `Started`/`Stopping`/`Stopped` with each service's "listening" line (`restarts.py`).

| Unit | Stops | Start → listening p50 / p95 / max (s) | Stop p50 / p95 / max (s) | `stop-sigterm` timeouts | SIGKILL lines |
|---|---:|---|---|---:|---:|
| mia-athena | 77 | 1.04 / 4.28 / 18.81 | 0.18 / 0.38 / 1.89 | 0 | 0 |
| mia-orchestrator | 90 | 0.73 / 1.62 / 5.20 | **20.03 / 90.07 / 90.21** | **49** | 607 |
| mia-tracker | 73 | 0.62 / 1.28 / 2.48 | 0.17 / 0.21 / 0.28 | 0 | 0 |
| mia-client | 82 | 0.29 / 0.76 / 0.91 | 0.02 / **20.16 / 20.24** | **13** | 92 |
| mia-insight-data | 54 | 0.64 / 0.89 / 0.93 | 0.18 / 4.66 / 4.69 | 0 | 0 |
| aiad-web | 60 | 0.22 / 0.27 / 0.65 | 0.01 / 0.03 / 6.35 | 0 | 0 |
| aiad-api | 64 | not logged | 0.16 / 0.80 / 2.01 | 0 | 0 |

- **Start is fast everywhere**: after the 17:34:03 deploy every MIA service was listening within 0.55–1.05 s.
- **The SIGKILL stops are real and were the norm until this afternoon.** Orchestrator timeouts per day: 11 (3 Oct), 4 (4 Oct), 34 of 48 stops (5 Oct); mia-client 1 and 12. The last ones were at 15:38:31 for both units, which cost 20 s of downtime in that update (stop 15:38:11 → start 15:38:31).
- **The T-223 fix appears to work**: the three restarts since then (16:17, 17:29, 17:34) stopped the Orchestrator in 0.16 s and mia-client in 0.02 s, with no timeout. Three clean stops is a small sample; the earlier pattern was intermittent. All units have `TimeoutStopSec=20`, `KillMode=control-group`, `Restart=on-failure`, `RestartSec=5`.
- Other failures since 2 Oct: aiad-web `exit-code` 59, mia-insight `exit-code` 32, mia-client `exit-code` 8, mia-athena and mia-tracker `resources` 6 each.

| Operation | Duration | Evidence |
|---|---|---|
| `marketmind update` (MIA code only), 17:28:32 → verify report written 17:29:30.9 | **58 s**; MIA service downtime about 1 s | journald `runuser` lines, `/var/log/mia-deploy.log`, verify report mtime |
| `marketmind update` with AIAD pip + web rebuild, 17:33:33 → 17:34:36.4 | **63 s** | same |
| `marketmind update` at 15:37:35 → 15:39:12 (old stop behaviour) | 97 s, of which 20 s was the stop timeout | same |
| `marketmind verify` alone | 16–19 s | report name vs mtime |
| Watchdog run (every minute) | 0.8–1.8 s | `marketmind-watchdog` Starting → Finished |
| Release gate, `scripts/release-gate.sh HEAD` on `26d1e91` | **115 s** wall (user 58 s, sys 11 s): orchestrator+replay 702 tests 47 s, AIAD 695 tests 28 s, Athena 354 tests 19 s, tracker 77 tests 3 s, insight_data 48 tests 2 s, vitest 190 tests, type check, JS syntax — all PASS | run 18:05:49–18:07:44 with `MARKET_TELEMETRY_URL` pointed at a closed port so no test could post to the live collector |

There were 30 suite installs between 02:21 and 17:34 on 5 Oct, 8 of them between 06:22 and 08:36 before the open. Each restart drops in-memory state (chart cache, tracker cache) and, until 15:38, risked a 20-second SIGKILL stop.

---

## 6. Batches and the T-225 fetch

Method: `orchestrator/data/batch_scheduler/state.json`, `journalctl -u mia-batches`, Operations events.

| Job | Session | Result | Duration |
|---|---|---|---:|
| `minute_history` | 28 Sep – 1 Oct (4 runs) | SUCCESS | 3.9–4.4 s each (incremental) |
| `market_events` | 1 Oct | FAILED, 3 attempts, exit 2 | 426.8 s |
| `replay_universe` | 1 Oct | SUCCESS | 0.7 s |
| `insight_archive` | 1 Oct | SUCCESS | 0.2 s |
| `scoreboard` | 1 Oct | SUCCESS | 0.2 s |
| `backtest_fetch` | 1 Oct | attempt 1 started 16:00:17 IST, killed by its 5,400 s timeout at about 17:30; attempt 2 started 17:31:18, still running at 18:10 | ≥ 5,400 s + running |
| `backtest_run --gate`, `backtest_certify` | — | never run on this machine | not measured |

Observed fetch rates (journal progress lines):

| Phase | Observation | Rate |
|---|---|---|
| Day bars, first pass | 746 symbols, 2,175 requests per 725 symbols | 3 requests/symbol; about 13 min |
| Day bars, resume | 746 symbols in 6 min 13 s, 1 request each | 2.0 req/s |
| 5-minute bars, first pass | 25 symbols per 502–504 s, 1,000 requests per 25 symbols | **40 requests/symbol, 20 s/symbol, 1.98 req/s** |
| 5-minute bars after 1 h 30 min of attempt 1 | 200 of 746 symbols | 27 % |
| 5-minute bars, attempt 2 at 18:07 | 300 of 746 | 40 % |

Estimate for the full T-225 backfill (`fetch.intervals`: day 3,800 days, 5minute 3,650 days, minute 730 days; design doc §"Schedule" and line 373):

| Interval | Requests/symbol | × 746 symbols | Time at 1.98 req/s |
|---|---:|---:|---:|
| day | 3 (observed) | 2,238 | 0.3 h |
| 5minute | 40 (observed) | 29,840 | 4.2 h |
| minute (730 days ÷ 60-day span) | 13 (computed, not observed) | 9,698 | 1.4 h |
| **Total** | 56 | **41,776** | **about 5.9 h**, plus live option contracts |

Against the window:

- The blackout is 08:45–15:45 IST, so the nightly window is 17 hours. The backfill fits in one night by clock time.
- **It does not fit the configured limits.** `backtest_fetch` has `timeout_seconds: 5400`, `max_retries: 1` (`config/batches.yaml`), so at most 3 h per night: the first backfill needs two to three nights. It is resumable, so nothing is lost.
- **`mia-batches.service` has `TimeoutStartSec=3h`** (oneshot). The run that started at 16:00:17 will be stopped by systemd at about 19:00, the moment `backtest_fetch` attempt 2 ends. `backtest_run` (17:05, timeout 7,200 s) and `backtest_certify` (19:15, timeout 3,600 s) cannot run inside the same 3-hour unit run on a backfill night; the job timeouts in `batches.yaml` add up to well over 3 hours even without retries. This is inferred from the unit properties and config; I did not wait to observe the 19:00 stop.
- Steady state after the backfill: about 746 × 3 incremental requests, 19 minutes at 2 req/s (day pass observed at 6 min).
- The fetch shares Kite's 3 req/s historical limit with the dashboards: each open chart panel adds about 4 historical calls/min (§3).
- Gate-cache build: the design allows "more than an hour" and a 2-hour timeout; there is no measurement. The scheduler state stores `started_at`/`finished_at`, so the first successful run will give the number; no per-job duration is reported anywhere today.

---

## 7. Write-on-read endpoints under concurrency

Method: `python3 conc.py` — bursts of concurrent GETs repeated 5 times, with a 20 Hz probe of `/api/runtime` (answered in the ASGI middleware, so it measures event-loop availability). Two Orchestrator dashboards were open in the test browser at the same time, plus the user's own tabs and the Tracker's 60 s poll.

| Scenario | n | p50 ms | p95 ms | max ms | Non-200 | Loop probe p95 / max ms |
|---|---:|---:|---:|---:|---:|---|
| baseline probe, no burst | 50 | 1.5 | 1.8 | 5.8 | 0 | — |
| 1 × `/monitor`, sequential | 10 | 216 | 1,545 | 1,545 | 0 | 157 / 1,204 |
| 2 × `/monitor` (two browsers) | 20 | 450 | 1,587 | 1,587 | 0 | 348 / 1,330 |
| 10 × `/monitor` | 50 | 2,106 | 2,343 | 2,345 | 0 | 1,120 / 1,353 |
| 10 × `/inbox?view=queue` | 50 | 422 | 468 | 471 | 0 | 340 / 391 |
| 5 × `/monitor` + 5 × `/inbox?view=queue` | 50 | 1,149 | 1,700 | 1,722 | 0 | 893 / 989 |
| 4 `/monitor` + 3 `/inbox?limit=200` + 3 tracker positions | 50 | 2,665 | 4,473 | 4,518 | 0 | 2,294 / 3,539 |
| 20 × `/monitor` (upper bound) | 40 | 3,959 | 5,042 | 5,044 | 0 | 3,708 / 3,708 |

Results:

1. **No SQLite contention.** 310 requests, zero errors, zero `database is locked`. Since 2 Oct the journal has 2 "locked" lines from the Orchestrator (an older process) and none from the Tracker. WAL plus `busy_timeout=30000` is doing its job. Note the pending queue was empty, so the lapse sweep had nothing to write; a sweep that actually lapses rows during a burst was not exercised.
2. **The contention is the event loop, not the database.** `/monitor`, `/inbox`, `/ideas`, `/ideas/top` and `/history` run synchronous SQLite reads and JSON decoding directly inside `async def` handlers:
   - `monitor.build_monitor` calls `sweep`, `lapse_waiting`, `store.links()` and `store.ideas(limit=5000, session=today)` inline (`orchestrator/ideas/monitor.py:495-515`);
   - `/ideas` calls `store.ideas(limit=5000)` whenever `notified_only` or `segment` is set, which the UI always does (`ideas/router.py:139-141`);
   - `store.ideas` runs one extra query per idea plus a `PRAGMA table_info` per call (`ideas/store.py:420-432`): 641 queries for today's 640 ideas;
   - `annotate_gate` loads up to 5,000 ideas once per distinct event day in the inbox page (`ideas/router.py:344`);
   - `/ideas/top` loads 300 ideas inline (`ideas/router.py:108`); `/history` reads and decodes 200 rows inline (`api.py:1221-1230`).
   While one of these runs, nothing else is served: `/health`, quotes, SSE, telemetry, the Tracker's event POSTs. A 20 Hz probe that normally answers in 1.5 ms waited up to 3.5 s.
3. **Two browsers already double the monitor latency** (216 → 450 ms p50) with a 1.6 s tail.
4. **`/ideas` cost grows with history.** It is 0.9–1.1 s for 640 ideas because there is no session filter, and the `limit=5000` cap is reached after about 38 sessions at 133 ideas/day. Linear extrapolation gives about 7 s per call at the cap; this is an estimate, not a measurement.
5. Side effect seen during the bursts: telemetry clients timed out and the Orchestrator logged `ClientDisconnect` tracebacks (§4.4). `/health` reached 3.0 s during the live session (§1.1), inside the watchdog's and the Orchestrator's own 3 s probe timeouts.

---

## 8. Budgets and violations

### 8.1 Proposed budgets

| # | Budget | Proposed limit | Basis |
|---|---|---|---|
| B1 | API latency, polled endpoints (server side, live session) | p95 ≤ 300 ms, p99 ≤ 1 s | the brief's flag threshold; shorter than the fastest poll |
| B2 | API latency, health/status/runtime | p95 ≤ 50 ms, max ≤ 1 s | watchdog and probes use 3 s timeouts |
| B3 | Event-loop stall (Orchestrator) | ≤ 100 ms p99 | SSE, quotes and telemetry share the loop |
| B4 | Response payload | ≤ 100 KB compressed for polled endpoints, ≤ 500 KB raw for any | 2-second to 60-second polls |
| B5 | Idle requests per open page | ≤ 20/min and ≤ 1 MB/min (Orchestrator dashboard); ≤ 10/min (other pages) | measured Athena pages already meet it |
| B6 | Page load (loopback) | DCL ≤ 500 ms, LCP ≤ 2.5 s, first-10-s transfer ≤ 1 MB | web-vitals "good" LCP; Athena pages meet it |
| B7 | Chart | cold server time p95 ≤ 800 ms; ≤ 1 upstream call per instrument-timeframe per bar interval; incremental update ≤ 20 KB | Kite 3 req/s shared with the nightly fetch |
| B8 | Memory per service (RSS) | Orchestrator ≤ 400 MB, Athena ≤ 400 MB, others ≤ 200 MB; total MIA+AIAD ≤ 1.6 GB; enforce with `MemoryHigh` | 5.8 GB VM shared with VS Code and the batch |
| B9 | Database growth per trading day | Orchestrator DB ≤ 25 MB/day total (evidence ≤ 15 MB, operations ≤ 10 MB); news ≤ 5 MB/day | keeps a year under 10 GB |
| B10 | Operations telemetry | ≤ 60 events/min at rest; no event without fields; collector write p95 ≤ 5 ms | measured write cost is fine; volume is not |
| B11 | Log retention | ≥ 30 days of journald for `mia-*`, `aiad-*`, `marketmind-*`, verified | priority 1 of the brief: all logs kept |
| B12 | Start / stop / update | start → listening ≤ 5 s p95; stop ≤ 5 s, zero SIGKILL; `marketmind update` ≤ 90 s with ≤ 5 s downtime; release gate ≤ 180 s | T-223 target; today's measurements |
| B13 | Batches | every job reports its duration; nightly chain finishes before 08:45 IST; unit `TimeoutStartSec` ≥ sum of job timeouts | §6 |
| B14 | Concurrency | 2 browsers + Tracker: no error, monitor p95 ≤ 500 ms | §7 |

### 8.2 Violations

Priority: P0 = fix before the next live session depends on it; P1 = next batch; P2 = planned; P3 = watch.

| # | Pri | Budget | Measured | Suspected cause (file:line) | Fix idea |
|---|---|---|---|---|---|
| V1 | **P0** | B4, B5 | `/history?limit=200` 530 KB every 2 s per tab: 31.5–33 req/min, 15.6–16.3 MB/min, about 6.5 GB per session; 48 % of Orchestrator request telemetry | `dashboard/trade-alarm.js:55` (2 s poll beside an existing SSE stream at `:45`); `api.py:1221` returns full payloads | Let SSE deliver new decisions; poll only as recovery (30–60 s, `limit≤20`, or a `since=` cursor with ETag/304); stop when `document.hidden` |
| V2 | **P0** | B3, B14, B1 | Loop stalls up to 3.5 s; 10 concurrent `/monitor` p50 2.1 s; `/health` max 3.0 s in session; HTML TTFB 1.2 s | Synchronous SQLite + JSON inside `async def`: `ideas/monitor.py:495-515`, `ideas/router.py:108`, `:139-141`, `:282`, `:344`, `api.py:1221-1230` | Move the store calls to `asyncio.to_thread` (as `/inbox` already does for the sweep, `router.py:282`) or make the handlers plain `def`; this alone removes the head-of-line blocking |
| V3 | **P0** | B9 | `decision_evidence` 180 MB on 5 Oct (104 KB × 1,726), undeletable; pipeline cadence = 2/min per open tab, zero with no tab | `dashboard/dashboard.js:4`, `:420` drives `POST /refresh`; `api.py:976`; `storage.py:99-104`, `:319` | Architecture decision needed: run the pipeline on one server-side schedule in market hours; store evidence deltas or compress the payload; the dashboard only reads |
| V4 | P1 | B1, B4 | `/ideas` p50 0.9–1.1 s, 577 KB–1.84 MB; `/inbox?limit=200` p50 0.67–0.84 s, 471–624 KB; `/ideas/top` p50 414 ms | `ideas/store.py:420-432` (N+1 queries, PRAGMA per call); `router.py:139-141` (`limit=5000`, no session filter); `router.py:344` | One joined query for events; default the live list to today's session; return summaries and fetch `events` on expand (events are 13 KB of each 4 KB-otherwise item) |
| V5 | P1 | B4, B6 | No compression on :8001: 6.4 MB JSON in the first 10 s; gzip would cut history to 3 %, ideas to 9 %, charts to 21 %, JS to 19–28 % | no gzip middleware in `orchestrator/api.py` (app setup near `:280`) | Add Starlette `GZipMiddleware(minimum_size=1024)`; confirm the SSE stream `/api/orchestrator/events` is not buffered by it |
| V6 | P1 | B7 | Chart p90 1.17 s, p95 1.30 s, 25.6 % over 300 ms, 2.4 % 5xx; 4 Kite calls/min per open panel | `api.py:409` TTL 60 s equals the 60 s client refresh (`option-alerts.js:207`); cache lookup inside `Semaphore(2)` (`api.py:407`) | TTL per timeframe (5m/15m/60m bars need not refetch every minute); check the cache before the semaphore; serve stale while refreshing; incremental "last N bars" responses |
| V7 | P1 | B1 | `/api/operations/summary` p95 850 ms, 7.4 s under burst, polled every 15 s per dashboard | `operations.py:66-70` decodes up to 10,000 JSON payloads per call; `dashboard/operations.js:35` | Cache the summary for 30–60 s; aggregate with `json_extract` in SQL or keep running counters; poll only when the Operations tab is visible |
| V8 | P1 | B11 | journald reaches back to 3 Oct only; one day used 361 MB of the 500 MB cap | `/etc/systemd/journald.conf.d/mia.conf` (`SystemMaxUse=500M`) | Raise to 4–8 GB (942 GB free) or export the daily journal with the session archive; quiet the per-minute unit start/stop lines |
| V9 | P1 | B13 | `mia-batches` unit limit 3 h; `backtest_fetch` alone can use 3 h; full backfill needs about 5.9 h; `backtest_run`/`certify` cannot follow in the same run | `mia/deploy/systemd/mia-batches.service.in:18` (`TimeoutStartSec=3h`); `config/batches.yaml` `backtest_fetch.timeout_seconds: 5400` | One-off backfill command outside the nightly chain; raise the unit limit above the sum of job timeouts; record per-job duration in Operations |
| V10 | P1 | B10 | 34,306 empty `athena.app` log events/day (23 % of rows); 95–508 events/min; ClientDisconnect tracebacks (29 today) | `market_observability/client.py:89-99` forwards every INFO record; `operations.py:132` | Drop records with no event name and no fields, or forward WARNING and above; sample or aggregate `http_request` for polled paths; catch `ClientDisconnect` in the collector |
| V11 | P1 | B1 | Windows `localhost` adds 211 ms per new connection | services bind `127.0.0.1` only; `::1` attempt falls back | Open the UIs at `http://127.0.0.1:…` (launcher, links, docs) or also bind `::1`; verify in Chrome before deciding |
| V12 | P2 | B5 | Orchestrator dashboard 73–78 requests/min even after V1 would still be about 42/min | 15 s polls for `/release`, `/batch-health`, `/operations/*` (`release-ui.js:41`, `operations.js:35`); timers without `document.hidden` (`option-alerts.js:207`, `trade-alarm.js:55`) | Poll per visible tab only; 60 s for release/batch health; one combined status endpoint |
| V13 | P2 | B9 | `news_history` 16–36 MB/day, no pruning found | Athena news ingestion (table `news_history` in `athena/data/news.db`) | Retention by `capture_date` (for example 30 days) or store deltas; Codex lane |
| V14 | P2 | B1 | athena `/session/today` p50 406 ms, p95 1,046 ms; `/finance/forecast` avg 1.4 s, max 15.6 s | Athena handlers (not profiled) | Profile; cache for the poll interval (60 s); Codex lane |
| V15 | P2 | B8 | Orchestrator RSS 234 → 366 MB in 28 minutes under list-endpoint load; no memory limits on any unit | large transient JSON lists (V2, V4); units have `MemoryMax=infinity` | Re-measure after V1/V4 over a full session; add `MemoryHigh`; report RSS from `/proc/self/statm` in `/api/runtime` (`client.py:130`) |
| V16 | P2 | B10 | Browser telemetry sends one POST per tracked request (Athena dashboard: 10.5 of 21 requests/min) | `athena/app/client/lib/telemetry.js:17-28` | Batch the queue into one POST per flush |
| V17 | P3 | B12 | 49 Orchestrator and 13 client stop timeouts since 2 Oct; none in the 3 restarts since the T-223 deploy | fixed by T-223 (`--timeout-graceful-shutdown 3`, SSE closed on SIGTERM) | Keep counting `stop-sigterm` timeouts in `marketmind verify`; close after a week at zero |
| V18 | P3 | B12 | 30 suite installs on a session day, 8 between 06:22 and 08:36 | process, not code | Freeze deploys from 08:30 on session days unless something is broken (PMO) |

Within budget today: Athena page weight and load (B6), Tracker and Insight-data latency (B1), service start time (B12), update duration 58–63 s, release gate 115 s, client heap (no leak in 12 minutes), SQLite locking (B14 error criterion), disk space.

### 8.3 Expected effect of the three P0 items (estimates, to be re-measured)

| Change | Expected |
|---|---|
| V1 (stop the 2 s history poll) | Idle dashboard from about 18 MB/min to under 2 MB/min; Orchestrator rest CPU from 13 % to a few percent; about 30k fewer telemetry rows per day |
| V2 (handlers off the event loop) | Probe/health tail from seconds to milliseconds; slow list calls stop delaying everything else (they stay slow themselves until V4) |
| V3 (server-side pipeline cadence, smaller evidence) | Evidence growth independent of open tabs; DB growth per day falls by the largest single term |

---

## 9. What was not measured

- A full-session soak of the dashboard heap and of Orchestrator RSS (12 and 38 minutes only).
- Live-hours quote/option-chain load on this machine, and anything on the RTX 5070 Ti.
- The gate-cache build and `backtest_certify` durations (never run here); the 1-minute fetch rate (computed from the documented 60-day span).
- The `localhost` penalty inside Chrome (measured with curl only).
- A lapse sweep that writes during a concurrent burst (queue was empty); Tracker event POSTs during the burst (GET-only rule).
- Phone access path (`mia-lan-gateway`, :3001) and AIAD pages.
