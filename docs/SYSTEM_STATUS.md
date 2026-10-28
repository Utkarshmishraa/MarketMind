# Platform health read model: `GET /api/system/status` (T-491)

Server slice built 10 Oct 2026 (T-491, 01 ADR-13 / P1-2). It gives the shell's system strip one cheap, cached answer
in place of a fan-out on every poll. The shell UI change is Codex's lane (see "Client change needed" below).

Code: `mia/orchestrator/system_status.py` (cache, sources, wiring). The route is mounted from
`Operations.router()` in `mia/orchestrator/operations.py`, which the Orchestrator app already includes.
Tests: `mia/orchestrator/tests/test_t491_system_status.py`.

## Endpoint

`GET /api/system/status` on the Orchestrator (:8001). From the Next.js client use
`${orchestratorBaseUrl()}/api/system/status` (the `/mia-backend/orchestrator/*` rewrite). It is read-only: no
broker call, no order and no secret.

- **Cache.** The answer is computed at most once every `SYSTEM_STATUS_CACHE_SECONDS` (default 5 s).
  - Concurrent polls share one computation.
  - While a refresh is running, a caller gets the previous snapshot with `refreshing: true` and never waits.
- **Event loop.** The event loop is never blocked.
  - Blocking sources (SQLite, files) run in a worker thread.
  - Each source has a timeout, `SYSTEM_STATUS_SOURCE_TIMEOUT_SECONDS` (default 2 s).
  - If a source's thread is still stuck from an earlier refresh, it is not started again.
- **Failure handling.** Failures are isolated per source.
  - An exception, a timeout or a malformed answer makes that source `UNAVAILABLE` with a `reason`.
  - Nothing reads `OK` without evidence.
  - Any `UNAVAILABLE` source keeps `overall` off `OK`.
- **Always HTTP 200.** The state is in the body. A failing platform is reported, not turned into an error.

## Body (`schema: "mm.system_status.v1"`)

| Field | Type | Meaning |
|---|---|---|
| `schema` | string | `mm.system_status.v1`. A breaking change gets a new version. |
| `overall` | `OK` \| `DEGRADED` \| `FAULT` | `FAULT` if any source is FAULT. Otherwise `DEGRADED` if any source is WARN or UNAVAILABLE. Otherwise `OK`. |
| `alarms` | list of `{source, code, message}` | Conditions that should sound (ADR-13). Codes are listed below. |
| `unavailable_sources` | list of string | Sources with no usable evidence. |
| `market_session` | string \| null | Exchange-calendar session (`ACTIVE`, `CLOSED`, `UNKNOWN`, ...). |
| `market_open` | bool \| null | True while some followed instrument trades (`MarketSessionEngine.is_trading_active`). |
| `computed_at` | ISO UTC | When the snapshot was computed. |
| `served_at` | ISO UTC | When this answer was served. |
| `cache_ttl_seconds` | number | Lifetime of the cached snapshot. |
| `cache_age_seconds` | number | Age of the snapshot at serve time. |
| `refreshing` | bool | True when this is the previous snapshot served during a refresh. |
| `sources` | object | One entry per source, described below. |
| `read_only` | true | Always true. |

Every `sources.<name>` has these fields:

- `status`: `OK`, `WARN`, `FAULT` or `UNAVAILABLE`.
- `observed_at`: the ISO time of the underlying evidence, or null.
- `age_seconds`: the age of that evidence at serve time, or null.
- `reason`: a string or null.
- `alarms`: optional.

The source-specific fields are listed in the table below.

| Source | Evidence | Status rules | Extra fields |
|---|---|---|---|
| `workers` | Orchestrator supervisor heartbeats (in memory). | FAULT if a required loop is failed or stale (alarm `WORKER_NOT_READY`). WARN if an optional loop is failed or stale, any loop is restarting, or a loop is degraded (alive but its passes keep failing or stopped completing, e.g. `ideas_fast_pass`; alarm `WORKER_DEGRADED`). UNAVAILABLE if no loop is registered. | `workers[]` with `name`, `state`, `required`, `restarts`, `seconds_since_heartbeat`, `max_silence`, `last_error` (redacted) and `last_error_at`. Also `required_failing`, `optional_failing`, `restarting` and `degraded[]` (`name`, `reason`). |
| `services` | The Operations collector's latest 60 s probe report (`operational_reports`). No new probe is made. | FAULT if ORCHESTRATOR, SERVER or TRACKER is not answering (alarm `SERVICE_DOWN`). WARN if an optional service is not answering. UNAVAILABLE if there is no report, or the report is older than 3 probe intervals. | `services[]` with `service`, `status`, `http_status`, `probe_ms` and `error_type`. Also `down` and `required`. |
| `kite` | Kite session **state** only, the same rules as `/health` (`kite_token_state`). When the Orchestrator's own last call cannot judge the token, the Insight data service's `/health` is asked as a witness. | `connected` is OK. `unverified` and `unconfigured` are WARN (the dev machine is unconfigured by design). `expired` is FAULT (alarm `KITE_EXPIRED`). If the state cannot be read, the source is UNAVAILABLE. | `state`, `detail` (redacted), `judged_by` (`orchestrator` or `insight_data`). The key and token are never returned. |
| `data` | Last success of the canonical providers (`provider_health`: ZERODHA, FYERS) and the latest decision time. | WARN while the market trades and a configured provider is older than `ORCHESTRATOR_FRESHNESS_SECONDS`. Outside trading hours, OK is labelled "market not trading". UNAVAILABLE if no provider row exists or no provider has ever succeeded. | `providers[]` with `source`, `provider_status`, `last_success_at`, `age_seconds`, `budget_seconds` and `stale`. Also `market_trading`, `latest_decision_at` and `latest_decision_age_seconds`. |
| `incidents` | Watchdog incident reports in `$SESSION_LOG_DIR/incidents` (default `/var/log/marketmind/incidents`) written today (IST). | FAULT if any report today is `needs-human` (alarm `INCIDENT_NEEDS_HUMAN`). WARN if there are other reports today. UNAVAILABLE if the folder is missing. | `count_today`, `needs_human_today`, `latest[]` (up to 5: `file`, `title`, `needs_human`, `at`), `newest_at` and `window`. |
| `watchdog` | `$MARKETMIND_STATE_DIR/status.json` (default `/var/lib/marketmind/status.json`), written by every watchdog run. The timer runs every 60 s. | FAULT if the last check is older than 180 s, which is 3 missed runs (alarm `WATCHDOG_STALE`). WARN if the watchdog reports the platform as degraded. UNAVAILABLE if the file is missing. | `platform`, `required_failing[]`, `stale_after_seconds`, `maintenance` (the maintenance flag is present). |
| `http_5xx` | Operations summary: `http_request` records over the last hour (internally cached for 10 s). | WARN if there was any 5xx in the window. UNAVAILABLE if no request was recorded. | `window`, `requests`, `errors_5xx`, `rate_5xx`, and per service `services[]` (`service`, `requests` (sample-weighted: fast successful GETs are recorded at a fraction), `errors_5xx` (server faults only), `unavailable_answers` (5xx answers the service tagged as an expected state, e.g. market-data while Kite is logged out: `X-MarketMind-Unavailable`), `rate_5xx`). |

Incident report files carry no open or closed state, so "open incidents" means **reports written today (IST)**.

Alarm codes: `WORKER_NOT_READY`, `WORKER_DEGRADED`, `SERVICE_DOWN`, `KITE_EXPIRED`, `INCIDENT_NEEDS_HUMAN` and `WATCHDOG_STALE`.

## Client change needed (Codex lane: `mia/web`)

1. In `lib/use-shell-status.js`, add `fetchSystemStatus(fetcher)`.
   - It GETs `${orchestratorBaseUrl()}/api/system/status` and returns null unless `body.schema === 'mm.system_status.v1'`.
   - Poll it with the existing 15 s shell poll. The server cache makes extra polls cheap.
   - If the call fails, the strip shows "status unavailable". It must never fall back to green.
2. In `components/shell-v2/model.js`, map `overall` and each `sources.<name>.status` to pill states:
   - OK is green.
   - WARN is amber.
   - FAULT is red.
   - UNAVAILABLE is grey and must read "unknown", never OK.
   - Show `age_seconds` on every pill so a trader can tell fresh evidence from stale. Example: "Kite connected · checked 40 s ago".
   - If `refreshing` is true or `cache_age_seconds` is above 15, mark the strip as stale.
3. In `components/shell-v2/Strip.jsx`, add the platform pill (overall) and a drill-down listing each source with its
   `status`, `reason` and age. Show `incidents.latest[].title` and `watchdog.maintenance`.
4. Sound (ADR-13) plays only while `market_open === true`, on a **new** alarm code (one not in the previous poll), once
   per code until it clears. Use the existing global alert sound policy, and do not sound outside market hours.
   Platform alarms are operational: they never go through the approval inbox.
5. Tests:
   - A Playwright e2e test on mocked `/api/system/status` with a fixed clock. It must cover:
     - OK, DEGRADED with an UNAVAILABLE source shown as unknown, FAULT with `KITE_EXPIRED`;
     - the sound only in market hours;
     - the stale snapshot label.
   - A visual baseline of the strip from fixture data.

## Not in this slice (rest of T-491)

- A sound budget for data age. The `data` source warns but has no alarm until the performance budgets B1-B14 set the
  per-feed limits.
- The marketdata service's own feed ages (:8004) and AIAD's status.
- Disk-low and clock-off checks (ADR-13).
- Publishing `status` changes on the SSE stream (ADR step 3).
- The watchdog reading this endpoint.
- The middleware error items of the T-491 row (zero unhandled exceptions, MemoryHigh, logger names). The budget report
  is the `budget_report` evening jobs batch (`mia/orchestrator/budget_report.py`).

## Slow pages and APIs: `GET /api/operations/slow` (T-1661, dev perf capture)

Read-only, served by decisions (browser: `/mia-backend/orchestrator/api/operations/slow`; inside Docker
`http://decisions:8001/api/operations/slow`). Cached 30 s (the services' 24 h rows are re-read every 5 min; the 15-min
window, which decides an INCIDENT, is read fresh). The operations board (`GET /api/operations/board`) carries the same
answer as `slow`, and an INCIDENT adds a WARN cause `{"id": "slow", "label": "Slow pages and APIs"}` to
`header.causes` (and makes an OK `header.overall` WARN). The System › Health card "Slow pages and APIs" draws `slow`.

Three kinds of item, one rule (`market_observability/page_timing.py judge`):

- `page`: a page view's settled time, from the web app's beacon (`mia/web/lib/page-timing.js`, one `page_timing`
  event per view, service CLIENT): from the view's start until its last data read finished and none started for 1 s.
- `read`: one `/api/*` or `/mia-backend/*` read as the browser saw it (PerformanceResourceTiming; path only).
- Never an item (T-2110): the long-lived streams (`perf-budget.json capture.streams`, one rule read by
  `mia/web/lib/stream-paths.cjs` and `page_timing.is_stream_path`: the price stream, the decisions event stream, any
  EventSource or `text/event-stream` answer). They are not reads and do not keep a page loading; the answer's
  `streams` list is their connection health (`opened`, `no_event`, `errors`, `first_event_p50_ms` / `first_event_p95_ms`,
  time from opening to the first event), information only, never judged against a read budget.
- `api`: one service route as the service answered it (the existing `http_request` rows: route template, caller class,
  sample weight). GET/HEAD only; streams, answers tagged as an expected unavailable state (Kite logged out, market
  closed) and `/health` probes are left out. Sampled fast rows weigh 1 / rate.

Over budget = p95 (sample-weighted nearest rank) above the budget with enough samples (`capture.minSamples` 3 page
views / reads, `capture.apiMinSamples` 20 requests) in a window; INCIDENT = over budget over the last 15 min with
`capture.incidentMinSamples` 5 / `capture.apiIncidentMinSamples` 20. Budgets: one file, `mia/config/ui/perf-budget.json`,
the same names the live probe (part B, `deploy/docker/perf_capture.py`, `scripts/post-deploy-smoke.cjs`) reads: a
page's settled time `pages[name].settledMs` / `defaults.settledMs` (3 s; `null` = not budgeted, never listed), a
browser read `reads[name]` / `reads.default` / `defaults.readMs` (500 ms; `name` = the probe's `readName`, the last path
segment), a service route its `apiReads` entry's `budgetMs` / `apiP95Ms[service]`.

```json
{
  "schema": "mm.operations_slow.v1", "enabled": true, "computed_at": "2026-10-24T06:00:00+00:00",
  "windows": {"short_minutes": 15, "long_hours": 24},
  "rule": {"over_budget": "...", "incident": "..."},
  "samples": {"page_views_recent": 5, "page_views_day": 40, "api_requests_day": 5200.0},
  "incidents": 3,
  "items": [
    {"kind": "page", "name": "/market-insight", "id": "/market-insight", "label": "Options",
     "ms": 6500.0, "p95_ms": 6500.0, "budget_ms": 3000.0, "incident": true,
     "over_since": "2026-10-24T05:45:00+00:00", "over_s": 900, "ratio": 2.17,
     "recent": {"n": 5, "requests": 5.0, "p50_ms": 6400.0, "p95_ms": 6500.0}, "day": {"n": 9, "requests": 9.0, "p50_ms": 5100.0, "p95_ms": 6500.0},
     "over_recent": true, "over_day": true,
     "slowest_read": {"id": "/api/market-insight/signals/atm-signals", "label": "ATM signals", "p95_ms": 1500.0, "n": 5},
     "text": "Options takes 6.5 s to finish (budget 3.0 s); slowest read: ATM signals 1.5 s · last 15 min, 5 page views"},
    {"kind": "read", "name": "atm-signals", "id": "/api/market-insight/signals/atm-signals", "label": "ATM signals", "...": "the same fields, no slowest_read"},
    {"kind": "api", "name": "market-data /api/market/quotes", "id": "INSIGHT_DATA /api/market/quotes",
     "service": "market-data", "route": "/api/market/quotes", "label": "Market data: Quotes",
     "ms": 1200.0, "p95_ms": 1200.0, "budget_ms": 500.0, "incident": true, "over_since": "...", "over_s": 900, "ratio": 2.4,
     "callers": {"service": {"requests": 15.0, "p95_ms": 1200.0}, "browser": {"requests": 10.0, "p95_ms": 900.0}},
     "text": "Market data: Quotes answers in 1.2 s (budget 500 ms) · last 15 min, 25 requests (service 15, browser 10)"}
  ]
}
```

Items: every page, read and route over budget in either window; INCIDENTs first, then by `ratio` (p95 / budget of the
window that is over). The part B fields: `kind`, `name` (page path; read name; api `"<service> <route template>"`),
`ms` = `p95_ms` (of the window that is over), `budget_ms`, `over_since` (ISO, the start of the 15-min window in which
the INCIDENT was first seen, kept while it lasts) and `over_s` (seconds since then; 0 when not an INCIDENT): so
`over_s >= 900` exactly when the item is an INCIDENT, and `kind` + `name` is the auto-ticket key ("[perf] <page>
settled", "[perf] read <name>", "[perf] api <service> <route>"). `callers` classes: an explicit `X-MarketMind-Caller`
tag, else `browser`, `web-server` (Next.js server), `service` (a Python HTTP client), `other`. No query value, cookie,
token, user agent or body is in any row or answer. Switch off: `{"schema": ..., "enabled": false, "items": [],
"incidents": 0, "reason": "..."}`.

### Retire the dev perf capture

One switch, shared with part B: `deploy/ops.conf` `PERF_CAPTURE_ENABLED` (missing or 0 = off). `Run-Docker.ps1`
passes it to the web and decisions containers as the environment variable of that name (compose); off =
the shell loads no beacon (`/api/shell/machine` `perfCapture` false), decisions keeps no `page_timing` row, the endpoint
answers `enabled: false`, no card, no board cause. Storage: the raw `page_timing` rows live in the operations log
(`orchestrator-observability.sqlite3`) under its existing retention (`logging.yaml retention.operations_events_days`,
archive-before-prune); the p50/p95 are computed in memory over at most 7 days and never stored (System › Storage,
"Operations log"). To remove part A, delete in one commit:

- `mia/web/lib/page-timing.js`, its loader effect in `mia/web/components/shell/Shell.jsx`, `perfCapture` in
  `mia/web/app/api/shell/machine/route.js` and `recordEvent` in `mia/web/lib/telemetry.js`
- `mia/web/components/system/SlowPages.jsx`, its lines in `SystemHealth.jsx` and the `.slowList` / `.slowRow` rules in
  `SystemScreens.module.css`
- `mia/market_observability/page_timing.py`; in `mia/orchestrator/operations.py` the page_timing drop in `accept`,
  `slow()`, `SLOW_*` and the `/slow` route; in `mia/orchestrator/ops_board.py` `slow_causes`, `_read_slow`, the `slow`
  argument and the `slow` key
- the `capture` section of `mia/config/ui/perf-budget.json` (then `python scripts/ui_tokens.py`), the T-1661
  sentence in `mia/config/storage_stores.json` operations-log `holds` (then `python scripts/architecture_diagrams.py`),
  and, once part B is retired too, `PERF_CAPTURE_ENABLED` in compose, `Run-Docker.ps1` and `run-docker.sh`
- tests: `mia/market_observability/tests/test_t1661_page_timing.py`, `mia/orchestrator/tests/test_t1661_slow_api.py`,
  `mia/web/tests/e2e/t1661-slow-pages.spec.ts`, and this section
- keep: the weighted `nearest_rank` (budget_report uses it), `ops_minutes.BUDGET_SERVICES`, the request telemetry's
  `route` / `caller` fields (`market_observability/client.py _route_and_caller`, general request metadata) and
  `defaults.settledMs` / `defaults.readMs` and the top-level `routes` page map (shared with the smoke and the probe)
