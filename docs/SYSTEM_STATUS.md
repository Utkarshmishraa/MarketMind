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
