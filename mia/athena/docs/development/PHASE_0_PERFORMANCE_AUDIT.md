# Phase 0 — Performance and Resource-Utilization Audit

Date: 2026-08-03 · Status: In Progress

This audit records current resource hot spots without changing runtime behavior.
Findings are limited to concrete code paths visible in the working tree.

---

## 1. Findings

### P-01 — Full-universe ticker scans can monopolize the GIL

**Severity:** High

`app/ai/src/services/ticker_intelligence_service.py` runs the ticker scan in a
`ThreadPoolExecutor` over the active symbol list. The code explicitly notes that
the scan is CPU-bound and that the previous 8-worker configuration starved the
FastAPI/uvicorn event loop long enough to cause unrelated endpoints such as
`/settings` and `/tickers/alerts` to return 502/503 while the scan was active.

**Evidence:**

- `_MAX_SCAN_WORKERS` is capped to 4, but the scan still fans out all symbols
  through a thread pool.
- The scan loop waits on worker futures while the process is still serving HTTP.
- The source comment documents prior event-loop starvation from higher worker
  counts.

**Runtime impact:**

- Long ticker scans compete with request handling for the GIL.
- Users can see degraded latency or transient failures on unrelated endpoints
  while scans are in progress.

**Confidence:** High

**Type:** Observed from source comments and control flow

**Status:** Confirmed

**Follow-up:** move the scan workload behind a bounded background job model or
split work into smaller cooperative batches so request handling cannot be starved
by a single long scan cycle.

### P-02 — Ticker scanner starts eagerly at app boot

**Severity:** Medium

`app/ai/src/app_factory.py` starts the background ticker scanner during app
startup whenever `ENABLE_TICKER_SCANNER=1` and the process is not running under
pytest.

**Evidence:**

- `create_app()` calls `start_background_scanner()` directly during startup.
- The scanner is enabled by default through an environment flag.
- Startup also performs schema bootstrap before the app is considered ready.

**Runtime impact:**

- Every backend process pays scanner startup cost even if the user never opens
  ticker-related features.
- On constrained machines, background scan activity competes with boot-time
  initialization and can delay perceived readiness.

**Confidence:** Medium

**Type:** Inferred from startup path and background-work placement

**Status:** Confirmed

**Follow-up:** defer scanner startup until the first ticker-related request, or
gate it behind an explicit scheduler/health-state transition instead of booting
it unconditionally.

---

## 2. Positive controls preserved

- `market_feed.refresh_cache()` already serves stale data immediately and refreshes
  in the background instead of blocking the request thread on cold network fetches.
- The ticker scanner batches SQLite writes and issues passive WAL checkpoints to
  reduce WAL growth.
- Shared SQLite connections use WAL + busy timeout defaults in `wealth_db.py`.

### P-03 — Signal calibration opens 30 s-timeout connections on every cache miss

**Severity:** Low

`signal_calibration_service._connect_db()` opens a new SQLite connection with a
30 s timeout and 30 000 ms busy\_timeout. An in-process LRU cache (`_PARAM_CACHE`,
5-min TTL) mitigates hot-path frequency, but cache misses on startup or after
invalidation land directly on the WAL-locked DB path.

**Evidence:**

- `signal_calibration_service.py` lines 161–167: `shared_connect_db(path, timeout=30)`.
- Cache miss rate is bounded by 300 s TTL per `(profile, regime)` key tuple.

**Runtime impact:**

- On the first request after a cache expiry, any concurrent scanner write causes
  up to 30 s wait before the calibration read succeeds.
- User-facing latency is hidden by the cache for the common case.

**Confidence:** High · **Type:** Observed · **Status:** Confirmed

**Follow-up:** Phase 2 — add a read-only connection pool or short-timeout
fallback so a calibration miss never waits 30 s.

---

### P-04 — Process-lifetime `_FUND_CACHE` has no eviction

**Severity:** Medium

`holding_analysis_service._FUND_CACHE` is a plain `dict[str, dict]` populated
on the first yfinance `.info` call for each `symbol:exchange` key. It has no TTL,
no maximum size, and no invalidation hook.

**Evidence:**

- `holding_analysis_service.py` lines 148–176: `_FUND_CACHE: dict[str, dict] = {}`;
  populated inside `_load_fundamentals()`, never cleared.
- In a long-running process scanning 3 000+ symbols the dict grows to ≈ 3 000 entries
  of ~100-field yfinance info dicts (~10-50 KB each) → potentially 30–150 MB RSS growth.

**Runtime impact:**

- RSS grows monotonically with unique symbol count throughout a process lifetime.
- Stale fundamentals (PE, ROE) remain cached until restart even after corporate
  actions or major price moves.

**Confidence:** High · **Type:** Observed · **Status:** Confirmed

**Follow-up:** Phase 13 — bound the cache size (e.g., `lru_cache` or explicit
`functools.lru_cache(maxsize=500)`) and set a TTL of 15–30 min so stale
fundamental data is regularly refreshed.

---

### P-05 — News scheduler spawns fresh `ThreadPoolExecutor` on every cycle

**Severity:** Low

`market_feed.refresh_cache()` creates a new `ThreadPoolExecutor(max_workers=N)` on
every invocation (every 120 s). Executor creation is cheap but each cycle spawns
and tears down threads proportional to the source list size (≈15 sources, 4 workers).

**Evidence:**

- `market_feed.py` lines 846–862: `ThreadPoolExecutor` and `as_completed` inside
  `refresh_cache()`.
- The executor exits via context manager at the end of each cycle.
- Overall cycle timeout: `per_source_timeout * ceil(sources/workers) + 10` ≈ 30 s.
  If the executor overall timeout fires, uncompleted futures are abandoned silently.

**Runtime impact:**

- Abandoned futures on slow sources leave partial news in the local DB for that
  cycle; the next cycle re-fetches successfully.
- Thread churn every 120 s adds minor scheduler overhead.

**Confidence:** High · **Type:** Observed · **Status:** Confirmed

**Follow-up:** Phase 6 — reuse a persistent thread pool across cycles and surface
partial-fetch failures in the scheduler telemetry so operators know which sources
are consistently slow.

---

## 3. Startup cost baseline (static analysis)

`create_app()` performs the following sequential work before the first request is
served:

| Step | Estimated latency | Source |
|---|---|---|
| `.env.local` load | < 5 ms | `load_local_env()` |
| `start_background_scanner()` | < 1 ms (thread spawn) | `app_factory.py` L106–108 |
| `start_news_ingestion_scheduler()` | < 1 ms (thread spawn) | `app_factory.py` L109 |
| `ensure_wealth_schema()` | 10–150 ms (DDL + WAL) | `wealth_db.py` |
| `ensure_knowledge_schema()` | 5–50 ms | `knowledge_repository.py` |
| `ensure_research_schema()` | 5–50 ms | `company_research_service.py` |
| `ensure_rag_schema()` (5 s timeout) | 5–50 ms | `rag_repository.py` |

Total estimated startup overhead: **25–350 ms** under a cold WAL, scaling with
existing DB size. Schema bootstrap is the only blocking component; the scanner
and news threads begin work in the background while the app reports ready.

Peak RSS at startup (no scan active): dominated by Python interpreter + all
imported modules. Estimated ≈ 120–180 MB without GPU dependencies; ≈ 200–300 MB
with `numpy`/`pandas`/`yfinance` imported. No measurement from a live process is
available; runtime instrumentation is tracked under Phase 15 (Observability).

---

## 4. Positive controls preserved

- `market_feed.refresh_cache()` already serves stale data immediately and refreshes
  in the background instead of blocking the request thread on cold network fetches.
- The ticker scanner batches SQLite writes and issues passive WAL checkpoints to
  reduce WAL growth.
- Shared SQLite connections use WAL + busy timeout defaults in `wealth_db.py`.
- Scanner stats path (`_db_scanner_stats`) already uses a dedicated 3 s fast-fail
  connection so `/ai/metrics` is not blocked by a scanner write.
- `market_data_service` has a 5-min in-process `_CACHE` that prevents repeated
  yfinance calls for the same symbol across parallel scan workers.

---

## 5. Status

Date completed: 2026-08-05 · All items from the initial "Next checks" list are addressed.
Deferred measurement items (wall-clock profiling, live RSS sampling, latency histograms)
are tracked as Phase 13 and Phase 15 deliverables.