"""T-1216: ``GET /api/ideas/operations/board``, the AI admin board's one read model (decisions owns operations telemetry).

One cached (``OPS_BOARD_CACHE_SECONDS``, default 10 s; an older board is served while one background compute replaces
it, T-1678), single-flight aggregation of what the Orchestrator already
holds: the platform-health model (``/api/ideas/system/status``), the Operations collector's last-hour summary
(``/api/ideas/operations/summary``), the 60 s probe reports and the raw ``operational_events`` (7-day same-hour baseline,
24 h sparkline through ``shared.observability.ops_minutes.minute_stats``). Functions are called directly, never over
HTTP; the only network reads are AIAD's ``/v1/operations/summary`` (decisions' existing AIAD client token) and the
server's ``/ai/status`` usage counts, each with a bounded timeout and its own cache refreshed in the background, so
AI being off or slow never slows or fails the board: that section is ``UNAVAILABLE`` with a message that says which
(off, slow, not configured, error; T-1276).

DEGRADING (per card): the last-hour p95 or 5xx rate is more than ``DEGRADING_RATIO`` times the same clock hour over the
previous ``BASELINE_DAYS`` days, or the card's data is older than its freshness budget while the market trades. Both
sides need ``MIN_SAMPLES`` requests, so a quiet hour never flags. Read-only; no token, path or account in the answer.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import sqlite3
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Awaitable, Callable

import httpx
from fastapi import APIRouter, Request   # module level: with postponed annotations FastAPI resolves 'Request' from these globals

import ai_state
from shared.observability.ops_minutes import counts_as_server_error, minute_stats, request_weight
from shared.observability.percentile import nearest_rank
from shared.observability.redact import redact_text

from ideas.ideas import params

_log = logging.getLogger("ideas.ops_board")

SCHEMA = "mm.operations_board.v1"
OK, WARN, FAULT, UNAVAILABLE = "OK", "WARN", "FAULT", "UNAVAILABLE"
_RANK = {OK: 0, UNAVAILABLE: 1, WARN: 2, FAULT: 3}
AI_OFF_MESSAGE = "AI is off (on demand; trading never waits on it)"
# T-1276: the card says what was actually seen, not "off" for every failure.
AI_SLOW_MESSAGE = "AI is running but its status read was too slow (trading never waits on it)"
AI_DOWN_ALWAYS_MESSAGE = "AI should be on (this host runs it always) but did not answer (trading never waits on it)"
AI_NOT_CONFIGURED_MESSAGE = "AI is not configured for this service (no AI client token)"
AI_ERROR_MESSAGE = "AI answered with an error (trading never waits on it)"



def _env_float(name: str, default: float) -> float:
    try:
        value = float(os.getenv(name, "") or default)
    except ValueError:
        return default
    return value if value > 0 else default


# Named thresholds (env-overridable; defaults are the owner's 22 Oct spec).
CACHE_SECONDS = _env_float("OPS_BOARD_CACHE_SECONDS", 10.0)
HISTORY_CACHE_SECONDS = _env_float("OPS_BOARD_HISTORY_CACHE_SECONDS", 300.0)   # baseline/sparkline/restarts move slowly
DEGRADING_RATIO = _env_float("OPS_BOARD_DEGRADING_RATIO", 1.5)
BASELINE_DAYS = int(_env_float("OPS_BOARD_BASELINE_DAYS", 7))
MIN_SAMPLES = int(_env_float("OPS_BOARD_MIN_SAMPLES", 30))
ERROR_RATE_FLOOR = _env_float("OPS_BOARD_ERROR_RATE_FLOOR", 0.01)   # a zero-error baseline compares against 1 %
BASELINE_ROWS_PER_WINDOW = int(_env_float("OPS_BOARD_BASELINE_ROWS_PER_WINDOW", 10000))
DECISION_FRESHNESS_BUDGET_SECONDS = _env_float("OPS_BOARD_DECISION_FRESHNESS_SECONDS", 300.0)
# T-1276: AIAD's /v1/operations/summary is not a cheap ping: it samples CPU (0.2 s), runs nvidia-smi, asks Ollama for
# its inventory (3 calls to the Windows host) and reads the request and knowledge stores. 1.5 s cut that off on a
# healthy AI (live 22 Oct: "AIAD unreachable: ReadTimeout" while the ai container was healthy). The read is cached
# and refreshed in the background (_Timed), so a longer limit never slows the board after its first read.
AI_TIMEOUT_SECONDS = _env_float("OPS_BOARD_AI_TIMEOUT_SECONDS", 8.0)
AI_CACHE_SECONDS = _env_float("OPS_BOARD_AI_CACHE_SECONDS", 30.0)
SPARKLINE_HOURS = 24
# a service that starts after another one's health check (trades after decisions) shows its restart one probe report
# (~60 s) later: restart reports this close are one stack-wide event (restart_history)
STACK_RESTART_WINDOW_S = _env_float("OPS_BOARD_STACK_RESTART_WINDOW_SECONDS", 180.0)

# card id (the compose service name, T-2508) -> (label, telemetry service, probe name in the 60 s Operations report;
# telemetry / probe names are stored log values and keep their old spelling)
CARDS: tuple[tuple[str, str, str, str | None], ...] = (
    ("ideas", "Ideas", "ORCHESTRATOR", "ORCHESTRATOR"),
    ("collector", "Collector", "SIGNAL_ENGINE", "SIGNAL_ENGINE"),   # T-1285: liveness probe (/health)
    ("market-data", "Market data", "INSIGHT_DATA", "INSIGHT"),
    ("broker", "Broker", "SERVER", "SERVER"),
    ("trades", "Trades", "TRACKER", "TRACKER"),
    ("jobs", "Jobs", "BATCH_SCHEDULER", None),
    ("web", "Web", "CLIENT", "CLIENT"),
)
PROBE_HEALTH = {"UP": OK, "DEGRADED": WARN, "UNAVAILABLE": FAULT}
# T-1623: what each /api/ideas/system/status source is, in words, so header.causes names the part behind header.overall
# (live 24 Oct: overall FAULT came from the expired Kite login, which no card shows, and the tile blamed Market data)
SOURCE_LABELS = {"kite": "Kite login", "data": "Market data feed", "workers": "Background workers",
                 "services": "Service checks", "incidents": "Incidents", "watchdog": "Watchdog",
                 "http_5xx": "Server errors"}
BATCH_FAILURE_EVENTS = ("batch_job_failed",)


def overall_causes(status: dict[str, Any], cards: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """T-1623: every part that is not OK and so sets header.overall: the system-status sources (FAULT / WARN /
    UNAVAILABLE) and the service cards that FAULT (a card's FAULT also makes the overall FAULT). Worst first."""
    rank = {FAULT: 0, WARN: 1, UNAVAILABLE: 1}
    out: list[dict[str, Any]] = []
    for name, src in (status.get("sources") or {}).items():
        state = (src or {}).get("status")
        if state not in rank:
            continue
        alarms = [a for a in (src.get("alarms") or []) if isinstance(a, dict)]
        reason = (alarms[0].get("message") if alarms else None) or src.get("reason") or src.get("detail")
        out.append({"id": name, "label": SOURCE_LABELS.get(name, name.replace("_", " ").capitalize()),
                    "status": state, "reason": str(reason)[:200] if reason else None})   # the source's own words
    out += [{"id": c["id"], "label": c["label"], "status": FAULT, "reason": None}
            for c in cards if c["id"] != "ai" and c["health"] == FAULT]
    return sorted(out, key=lambda c: rank[c["status"]])


def slow_causes(slow: dict[str, Any] | None) -> list[dict[str, Any]]:
    """T-1661: an INCIDENT of the dev perf capture (a page or read over budget in the short window with enough
    samples; shared.observability.page_timing.judge, the one rule) is a WARN cause of the board's overall."""
    items = [i for i in ((slow or {}).get("items") or []) if i.get("incident")]
    if not items:
        return []
    more = f" (+{len(items) - 1} more)" if len(items) > 1 else ""
    return [{"id": "slow", "label": "Slow pages and APIs", "status": WARN, "reason": f"{items[0]['text']}{more}"[:200]}]


def _seconds_2sf(ms: float) -> str:
    """A latency in seconds to two significant figures (T-1533: '4.0 s', '0.10 s', '12 s'; never '3990.42 ms')."""
    s = float(ms) / 1000.0
    if s >= 99.5:   # 2 s.f. would print 1.0e+02
        return f"{round(s):d} s"
    return f"{f'{s:#.2g}'.rstrip('.')} s"


def _iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat()


def _stamp(value: datetime) -> str:
    """The comparison form of operational_events.timestamp (UTC ISO, lexically ordered)."""
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")


def _worst(*states: str | None) -> str:
    present = [s for s in states if s in _RANK]
    return max(present, key=_RANK.__getitem__) if present else UNAVAILABLE


# ── history (thread; cached HISTORY_CACHE_SECONDS) ─────────────────────────────────────────────────────────────

def _http_rows(conn: sqlite3.Connection, lo: str, hi: str) -> list[tuple]:
    sql = ("SELECT service, json_extract(payload,'$.data.duration_ms'), json_extract(payload,'$.data.status'), "
           "json_extract(payload,'$.data.sampled'), json_extract(payload,'$.data.unavailable') "
           "FROM operational_events{idx} WHERE event='http_request' AND timestamp >= ? AND timestamp < ? "
           "AND COALESCE(json_extract(payload,'$.data.streaming'),0)=0 LIMIT ?")
    args = (lo, hi, BASELINE_ROWS_PER_WINDOW)
    try:
        return conn.execute(sql.format(idx=" INDEXED BY operational_event_time"), args).fetchall()
    except sqlite3.OperationalError as exc:
        if "no such index" not in str(exc):
            raise
        return conn.execute(sql.format(idx=""), args).fetchall()


def baseline(conn: sqlite3.Connection, now: datetime) -> dict[str, dict[str, Any]]:
    """Per service: p95 and 5xx rate of the same one-hour window (now-1h .. now) on each of the previous
    BASELINE_DAYS days, pooled."""
    pooled: dict[str, dict[str, list]] = {}
    for day in range(1, BASELINE_DAYS + 1):
        hi = now - timedelta(days=day)
        for service, duration, status, sampled, unavailable in _http_rows(conn, _stamp(hi - timedelta(hours=1)),
                                                                          _stamp(hi)):
            row = pooled.setdefault(service, {"durations": [], "weights": [], "rows": 0, "requests": 0.0, "errors": 0})
            if isinstance(duration, (int, float)):
                row["durations"].append(float(duration))
                row["weights"].append(request_weight(sampled))   # T-3019: as the card's own p95 (Operations.summary)
            row["rows"] += 1
            row["requests"] += request_weight(sampled)          # the same reading as Operations.summary
            row["errors"] += counts_as_server_error(status, unavailable)
    out = {}
    for service, row in pooled.items():
        n, requests = row["rows"], row["requests"]
        out[service] = {"sample_size": n, "p95_ms": nearest_rank(row["durations"], 0.95, row["weights"]),
                        "rate_5xx": round(row["errors"] / requests, 4) if requests else None}
    return out


def sparklines(conn: sqlite3.Connection, now: datetime) -> dict[str, list[dict[str, Any]]]:
    """24 hourly points per service (requests, 5xx, mean ms) from the one-minute aggregates + raw rows."""
    end = now.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
    start = end - timedelta(hours=SPARKLINE_HOURS)
    hours = [(start + timedelta(hours=h)).strftime("%Y-%m-%dT%H") for h in range(SPARKLINE_HOURS)]
    acc: dict[str, dict[str, list[float]]] = {}
    for row in minute_stats(conn, start.strftime("%Y-%m-%dT%H:%M"), end.strftime("%Y-%m-%dT%H:%M")):
        if row["event"] != "http_request":
            continue
        point = acc.setdefault(row["service"], {}).setdefault(row["minute"][:13], [0, 0, 0, 0.0])
        point[0] += row["events"]
        point[1] += row["server_errors"]
        point[2] += row["duration_n"]
        point[3] += row["duration_sum_ms"]
    return {service: [{"hour": h, "requests": int(p[0]), "errors_5xx": int(p[1]),
                       "mean_ms": round(p[3] / p[2], 1) if p[2] else None}
                      for h in hours for p in [points.get(h, [0, 0, 0, 0.0])]]
            for service, points in acc.items()}


def restart_history(conn: sqlite3.Connection, now: datetime) -> tuple[dict[str, int], dict[str, int]]:
    """(own, stack) process restarts per probed service in the last 24 h. A restart is the pid changing, or the
    process's cpu_seconds going DOWN between consecutive probe reports (T-1333, 22 Oct: in Docker every service is pid 1,
    so pid alone never changed and the System card showed 'Restarts 0' after the decisions watchdog restart at 14:52).

    Live 23 Oct (System 'trades restarted 13 times in 24 h'): every one of the 13 was the whole stack restarting - three
    deploys, a rollback, compose recreations and Docker restarts - with Docker's RestartCount 0, no OOM kill and the
    process at ~80 MB of its 192 MiB limit. A restart seen by the same probe report for two or more services is a STACK
    restart (deploy / Docker), counted apart; ``own`` holds only the restarts of that service alone.

    Live 24 Oct (ops board 'trades restarts 9'): 8 of the 9 were deploys / compose recreations. trades starts after
    decisions is healthy (compose depends_on), so the report that saw the others restart saw trades UNAVAILABLE, and the
    NEXT report (~60 s later) showed trades' restart alone. Restart reports less than STACK_RESTART_WINDOW_S apart are
    therefore one event: two or more services restarting in it make it a STACK restart for every one of them."""
    names, events = restart_events(conn, now - timedelta(hours=24))
    own = {name: 0 for name in names}
    stack = {name: 0 for name in names}
    for event in events:
        bucket = stack if event["stack"] else own
        for name in event["services"]:
            bucket[name] += 1
    return own, stack


def restart_events(conn: sqlite3.Connection, since: datetime, until: datetime | None = None
                   ) -> tuple[set[str], list[dict[str, Any]]]:
    """(every probed service name, the restarts seen) in the probe reports from ``since`` (to ``until``). One entry
    per report that shows a restart: ``at`` (that report), ``previous_at`` (the report before it: the process started
    in between), ``services`` (the probe names that restarted) and ``stack`` (True when its event, the reports less
    than STACK_RESTART_WINDOW_S apart, restarted two or more services: a deploy / Docker restart). The one restart
    rule, shared by restart_history and the daily reliability numbers (T-2443).

    T-3337 (12 Nov, web hotfixes 09:21 / 09:32 / 09:40 IST): the web (CLIENT) serves no /api/runtime, so it never had a
    pid and its restarts opened no start window: browser reads during a web hotfix were judged over budget / 5xx. A
    service without a pid restarted when the build it reports (``build``, the probe's read of its build stamp) changed,
    or when it answers again after refusing connections (``ConnectError``: the container was being recreated; a timeout
    is a slow service, never a restart). Its ``previous_at`` is the last report that saw the old process answer."""
    sql = "SELECT captured_at, payload FROM operational_reports WHERE captured_at >= ?"
    args: tuple = (_iso(since),)
    if until is not None:
        sql, args = sql + " AND captured_at < ?", (*args, _iso(until))
    rows = conn.execute(sql + " ORDER BY captured_at", args).fetchall()
    last: dict[str, Any] = {}
    stamped: dict[str, dict[str, Any]] = {}   # pid-less services: build, last answering report, refused since then
    names: set[str] = set()
    seen: list[dict[str, Any]] = []   # per report: when, the report before, and the services whose restart it shows
    previous_at: datetime | None = None
    for row in rows:
        try:
            report = json.loads(row[1])
        except ValueError:
            continue
        at = _parse_iso(row[0])
        restarted: set[str] = set()
        started_after: list[datetime] = []
        for item in report.get("services") or []:
            runtime = item.get("runtime") or {}
            pid, cpu = runtime.get("pid"), runtime.get("cpu_seconds")
            name = item.get("service")
            if name is not None and pid is None and ("build" in item or name in stamped):
                seen_at = _stamped_restart(stamped.setdefault(name, {}), item, at)
                names.add(name)
                if seen_at is not False:
                    restarted.add(name)
                    if seen_at is not None:
                        started_after.append(seen_at)
                continue
            if pid is None or name is None:
                continue
            if name in last:
                was_pid, was_cpu = last[name]
                went_back = isinstance(cpu, (int, float)) and isinstance(was_cpu, (int, float)) and cpu < was_cpu
                if was_pid != pid or went_back:
                    restarted.add(name)
            last[name] = (pid, cpu)
            names.add(name)
        if restarted:
            before = min([previous_at, *started_after]) if previous_at else previous_at
            seen.append({"at": at, "previous_at": before, "services": restarted})
        previous_at = at
    groups: list[list[dict[str, Any]]] = []
    last_at: datetime | None = None
    for event in seen:   # reports closer than the window join the previous event (single linkage)
        at = event["at"]
        if groups and at is not None and last_at is not None and (at - last_at).total_seconds() <= STACK_RESTART_WINDOW_S:
            groups[-1].append(event)
        else:
            groups.append([event])
        last_at = at
    for group in groups:
        stack = len(set().union(*(e["services"] for e in group))) >= 2
        for event in group:
            event["stack"] = stack
    return names, seen


def _stamped_restart(state: dict[str, Any], item: dict[str, Any], at: datetime | None) -> datetime | None | bool:
    """T-3337, one probe report of a service without a pid (restart_events): False when it shows no restart; otherwise
    the last report that saw the old process answer (None when unknown). ``state`` carries build / up_at / refused."""
    if item.get("status") != "UP":
        if item.get("error_type") == "ConnectError":
            state["refused"] = True
        return False
    build, was_build, up_at = item.get("build"), state.get("build"), state.get("up_at")
    restarted = state.pop("refused", False) or (build is not None and was_build is not None and build != was_build)
    if build is not None:
        state["build"] = build
    state["up_at"] = at
    return up_at if restarted else False


def _parse_iso(value: Any) -> datetime | None:
    try:
        moment = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def restarts(conn: sqlite3.Connection, now: datetime) -> dict[str, int]:
    """The service's own restarts in the last 24 h (stack-wide deploy / Docker restarts excluded: restart_history)."""
    return restart_history(conn, now)[0]


def history(store: Any, now: datetime) -> dict[str, Any]:
    with store.connect() as conn:
        # T-1333: the GROUP BY / ORDER BY temp b-trees go to memory - the container's root filesystem is read-only, so
        # SQLite's default temp files failed with 'database or disk is full' and the whole history (baseline,
        # sparklines, restarts) was empty all day
        conn.execute("PRAGMA temp_store = MEMORY")
        own, stack = restart_history(conn, now)
        return {"baseline": baseline(conn, now), "sparklines": sparklines(conn, now), "restarts": own,
                "stack_restarts": stack,
                "computed_at": _iso(now)}


def latest_probe(store: Any, now: datetime) -> dict[str, Any]:
    """The newest probe report's per-service runtime (CPU %, RSS) and batch failures in the last 24 h."""
    with store.connect() as conn:
        row = conn.execute("SELECT payload FROM operational_reports ORDER BY captured_at DESC LIMIT 1").fetchone()
        try:
            failures = conn.execute(
                "SELECT COUNT(*) FROM operational_events INDEXED BY operational_event_time WHERE event IN "
                f"({','.join('?' * len(BATCH_FAILURE_EVENTS))}) AND timestamp >= ?",
                (*BATCH_FAILURE_EVENTS, _stamp(now - timedelta(hours=24)))).fetchone()[0]
        except sqlite3.OperationalError:
            failures = None
    report = json.loads(row[0]) if row else {}
    services = {s.get("service"): s for s in report.get("services") or []}
    return {"captured_at": report.get("captured_at"), "services": services, "batch_failures_24h": failures}


# ── jobs (T-1436) ─────────────────────────────────────────────────────────────────────────────────────────────

JOBS_NO_HTTP_NOTE = "a scheduler, not a web service: no request timings, CPU or memory probe"


def jobs_view(rows: list[dict], now: datetime, hold: tuple | None, trading_day: bool,
              advisory: set[str] | frozenset[str] = frozenset()) -> dict[str, Any]:
    """T-1436 (live 23 Oct 14:16: 'Jobs · UNAVAILABLE' with every metric '—' while the jobs container was healthy and
    Nightly jobs read 17/17 done): the jobs container runs the batch scheduler loop, which serves no HTTP and has no
    probe, so a card judged on request metrics alone could only ever say UNAVAILABLE. Its state comes from the
    scheduler's own per-job records (the rows batch_health shows): WARN when a job's latest round failed, otherwise OK,
    with a message saying what it is doing - idle by design inside the scheduler's weekday day hold (``hold`` =
    (loop.day_hold_start_ist, first batch slot), config/batches.yaml), or how many jobs are done. ``rows``: batch_health
    job rows (job, session, status): the latest round of each job, as the Nightly jobs count reads them."""
    from ideas.batch_health import FAILED_STATES
    from ideas.clock import IST
    total = len(rows)
    done = [r for r in rows if r.get("status") == "SUCCESS"]
    failed = [r for r in rows if r.get("status") in FAILED_STATES]
    sessions = sorted({r["session"] for r in rows if r.get("session")})
    latest = f", newest session {sessions[-1]}" if sessions else ""
    count = f"{len(done)} of {total} jobs done (latest run of each{latest})"
    waiting = trading_day and hold is not None and hold[0] <= now.astimezone(IST).time() < hold[1]
    if failed:
        names = ", ".join(r["job"] for r in failed[:5]) + (" ..." if len(failed) > 5 else "")
        blocking = [r for r in failed if r["job"] not in advisory]
        state = "FAILED"
        message = f"{len(failed)} job(s) failed ({names}){' - advisory only' if not blocking else ''}; {count}"
    elif waiting:
        state = "IDLE"
        message = (f"Idle by design in market hours: the jobs run after the close (first pass "
                   f"{hold[1].strftime('%H:%M')} IST) and overnight; {count}")
    elif total and len(done) < total:
        state = "PENDING"
        pending = ", ".join(r["job"] for r in rows if r not in done and r not in failed)
        message = f"{count}; not done yet: {pending}"
    else:
        state = "DONE" if total else "NONE"
        message = count if total else "no batch jobs are configured"
    return {"health": WARN if failed else OK, "state": state, "message": f"{message} ({JOBS_NO_HTTP_NOTE})",
            "done": len(done), "total": total, "failed": len(failed)}


def jobs_state(now: datetime) -> dict[str, Any]:
    """The jobs card's state from the deployed batch config and state file, read-only (never moves the file)."""
    try:
        from ideas.batch_health import scheduler_jobs
        return jobs_view(**scheduler_jobs(now))
    except Exception as exc:  # noqa: BLE001 - unreadable state is said, never shown as healthy
        return {"health": UNAVAILABLE, "state": "UNREADABLE",
                "message": f"nightly job state could not be read ({type(exc).__name__})"}


# ── degradation ───────────────────────────────────────────────────────────────────────────────────────────────

def _requests(current: dict[str, Any]) -> float:
    """The window's request count: sample-weighted (Operations.summary 'requests'), else the recorded rows."""
    value = current.get("requests")
    return float(value) if isinstance(value, (int, float)) else float(current.get("sample_size") or 0)


def degradation(current: dict[str, Any] | None, base: dict[str, Any] | None,
                freshness: dict[str, Any] | None = None) -> dict[str, Any]:
    reasons = []
    current, base = current or {}, base or {}
    n, bn = int(current.get("sample_size") or 0), int(base.get("sample_size") or 0)
    comparable = n >= MIN_SAMPLES and bn >= MIN_SAMPLES
    if comparable:
        p95, bp95 = current.get("p95_ms"), base.get("p95_ms")
        if isinstance(p95, (int, float)) and isinstance(bp95, (int, float)) and bp95 > 0 \
                and p95 > DEGRADING_RATIO * bp95:
            reasons.append(f"slow: p95 {_seconds_2sf(p95)} vs usual {_seconds_2sf(bp95)} (over {DEGRADING_RATIO:g}x "
                           f"the {BASELINE_DAYS}-day same-hour baseline)")
        requests = _requests(current)
        rate = (int(current.get("errors") or 0) / requests) if requests else 0.0
        brate = base.get("rate_5xx") or 0.0
        if rate > DEGRADING_RATIO * max(brate, ERROR_RATE_FLOOR):
            reasons.append(f"5xx rate {rate:.2%} is over {DEGRADING_RATIO:g}x the baseline "
                           f"({brate:.2%}, floor {ERROR_RATE_FLOOR:.0%})")
    if freshness and freshness.get("over_budget"):
        reasons.append(f"data is {freshness.get('age_seconds')} s old (budget {freshness.get('budget_seconds'):g} s)")
    return {"degrading": bool(reasons), "reasons": reasons, "baseline_comparable": comparable,
            "baseline": {"days": BASELINE_DAYS, "sample_size": bn, "p95_ms": base.get("p95_ms"),
                         "rate_5xx": base.get("rate_5xx")}}


def _freshness(card: str, sources: dict[str, Any]) -> dict[str, Any] | None:
    data = sources.get("data") or {}
    trading = bool(data.get("market_trading"))
    if card == "ideas":   # T-2144: the NIFTY context the decisions service records (the retired engine's decision)
        age = data.get("nifty_context_age_seconds")
        return {"age_seconds": age, "budget_seconds": DECISION_FRESHNESS_BUDGET_SECONDS, "market_trading": trading,
                "over_budget": bool(trading and isinstance(age, (int, float))
                                    and age > DECISION_FRESHNESS_BUDGET_SECONDS)}
    return None


def build_card(card: str, label: str, service: str, probe_name: str | None, *, status: dict, summary: dict,
               probe: dict, hist: dict, jobs: dict | None = None, starting: dict | None = None) -> dict[str, Any]:
    sources = status.get("sources") or {}
    current = (summary.get("request_metrics") or {}).get(service) or {}
    n = int(current.get("sample_size") or 0)
    probed = probe["services"].get(probe_name) if probe_name else None
    runtime = (probed or {}).get("runtime") or {}
    # T-2521: a probe that found the service not answering inside the start window (``starting``) is a start, not down
    start = starting if starting and (probed or {}).get("status") == "UNAVAILABLE" else None
    health_parts = [UNAVAILABLE if start else PROBE_HEALTH.get((probed or {}).get("status"))] if probed \
        else [OK if n else UNAVAILABLE]
    restarts_24h = hist.get("restarts", {}).get(probe_name) if probe_name else None
    stack_restarts_24h = hist.get("stack_restarts", {}).get(probe_name) if probe_name else None
    if card == "ideas":
        workers = sources.get("workers") or {}
        health_parts.append(workers.get("status"))
        worker_restarts = sum(int(w.get("restarts") or 0) for w in workers.get("workers") or [])
        restarts_24h = (restarts_24h or 0) + worker_restarts
    if card == "market-data":
        health_parts.append((sources.get("data") or {}).get("status"))
    if card == "jobs" and jobs is not None:   # T-1436: no HTTP and no probe; the scheduler's job records decide
        health_parts = [jobs.get("health")]
    if card == "jobs" and probe.get("batch_failures_24h"):
        health_parts.append(WARN)
    freshness = _freshness(card, sources)
    deg = degradation(current, hist.get("baseline", {}).get(service), freshness)
    health = _worst(*[h for h in health_parts if h]) if any(health_parts) else UNAVAILABLE
    return {
        "id": card, "label": label, "service": service,
        "health": health,
        **({"starting": True, "starting_since": start["since"], "starting_until": start["until"],
            "message": start["message"]} if start and health != FAULT else {}),
        "degrading": deg["degrading"], "degrading_reasons": deg["reasons"],
        "p50_ms": current.get("p50_ms"), "p95_ms": current.get("p95_ms"),
        "rate_5xx": round(int(current.get("errors") or 0) / _requests(current), 4) if _requests(current) else None,
        # answers the service tagged as an expected state (market-data: Kite not logged in), not counted as 5xx
        "unavailable_answers": int(current.get("unavailable") or 0),
        "throughput_per_min": round(_requests(current) / 60, 2) if n else 0.0,
        "freshness": freshness,
        "cpu_percent": (probed or {}).get("cpu_percent_one_core"),
        "rss_bytes": runtime.get("working_set_bytes"),
        "restarts_24h": restarts_24h,
        "stack_restarts_24h": stack_restarts_24h,   # deploys / Docker restarts of the whole stack, not this service's
        "batch_failures_24h": probe.get("batch_failures_24h") if card == "jobs" else None,
        **({"message": jobs.get("message"), "jobs_state": jobs.get("state")} if card == "jobs" and jobs else {}),
        # Hourly mean latency, oldest first; null = no request that hour. sparkline_detail has the counts too.
        "sparkline": ([p["mean_ms"] for p in hist["sparklines"][service]] if service in hist.get("sparklines", {})
                      else [None] * SPARKLINE_HOURS),
        "sparkline_metric": "mean_ms per hour, last 24 h",
        "sparkline_detail": hist.get("sparklines", {}).get(service, []),
        "baseline": deg["baseline"], "baseline_comparable": deg["baseline_comparable"],
        "window": "last hour",
    }


COLLECTOR_CARD = "collector"
COLLECTOR_REST_MESSAGE = "Resting until the morning start (it stops on purpose after its after-close work)"
REST_STATE_FILE = "state.json"   # the host watchdog's state (deploy/docker/watchdog.py), in the read-only watchdog folder


def _state_dir() -> Path:
    """The read-only watchdog folder decisions already mounts (MARKETMIND_STATE_DIR: status.json, restarts.json)."""
    return Path(os.getenv("MARKETMIND_STATE_DIR", "/var/lib/marketmind"))


def night_rest(now: datetime, *, state_dir: Path | None = None, schedule: Any = None) -> dict[str, Any]:
    """T-2474 (live 30 Oct 21:17: System > Health 'Act now · Down: Live signals' while the collector rested on purpose,
    and 'AI Ready' while the night rest had stopped Ollama). Is the collector / the whole stack resting by the rest
    cycle now? The rest cycle (deploy/docker/rest_cycle.py) records in the watchdog state the session whose rest has
    run: ``rest.collector_rested_session`` (the collector alone, after its own after-close work) and
    ``rest.rested_session`` (the whole night rest: both projects and the local model runtime). Time only through
    shared.session: from the earliest pre-open to the F&O close, or on a day the calendar does not verify
    (``quiet_since`` None), everything should run, so nothing reads as resting (fail closed: a down collector stays
    act now). Off-market, a marker for the session ``now`` belongs to (``session_of``) or later means resting until
    the morning start. A missing or unreadable state file is not resting."""
    import shared.session
    base = {"collector": False, "stack": False, "session": None, "should_run": True}
    sched = schedule or shared.session.load()
    session = shared.session.session_of(now, sched)
    if session is None or shared.session.quiet_since(now, sched) is None:
        return base
    day = session.isoformat()
    base.update(session=day, should_run=False)
    try:
        body = json.loads(((state_dir or _state_dir()) / REST_STATE_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return base
    rest = body.get("rest") if isinstance(body, dict) else None
    rest = rest if isinstance(rest, dict) else {}
    on_or_after = lambda key: isinstance(rest.get(key), str) and rest[key] >= day   # noqa: E731 - ISO dates
    stack = on_or_after("rested_session")
    return {**base, "stack": stack, "collector": stack or on_or_after("collector_rested_session")}


COLLECTOR_CLOSED_MESSAGE = "Collector not answering while the market is closed (nothing to capture until the next session)"


def collector_resting(now: datetime, *, state_dir: Path | None = None, schedule: Any = None) -> str | None:
    """T-3018 (live 6 Nov: System > Health 'the collector did not answer (ConnectTimeout)' while the night rest had
    stopped it). The plain words for a collector that does not answer off-market, or None while it must answer. Time
    only through shared.session: in session, in the pre-open or on a day the calendar does not verify (``quiet_since``
    None) a collector that does not answer stays an error (fail closed). Off-market the rest cycle's marker
    (``night_rest``) says it rests until the morning start; without the marker it is still off-market, nothing to
    capture, said as such (information, never an error)."""
    import shared.session
    sched = schedule or shared.session.load()
    if shared.session.quiet_since(now, sched) is None:
        return None
    if night_rest(now, state_dir=state_dir, schedule=sched)["collector"]:
        return "Collector resting until the morning start"
    return COLLECTOR_CLOSED_MESSAGE


def apply_rest(cards: list[dict[str, Any]], rest: dict[str, Any]) -> None:
    """A collector that is not answering while it rests by the rest cycle is resting (information), not down."""
    if not rest.get("collector"):
        return
    for c in cards:
        if c["id"] == COLLECTOR_CARD and c["health"] in (FAULT, UNAVAILABLE):
            c.update(health=UNAVAILABLE, resting=True, message=COLLECTOR_REST_MESSAGE)


# ── starting (T-2521) ─────────────────────────────────────────────────────────────────────────────────────────
# Live 31 Oct (after the cd68eab9f deploy): Broker, Trades, Web and Market data read FAULT for about 6 minutes while
# Docker had them healthy. A card's health is the newest 60 s probe report, and a deploy or the morning start restarts
# the stack in dependency order (broker and market-data, then ideas, then trades, then web, each healthy only after its
# start period): the probes taken while a service was being recreated or had not started yet said UNAVAILABLE, and that
# FAULT stood until a later probe found it answering. A service that does not answer inside the start window of a real
# restart signal now reads as starting; after the window it is down again.
DEPLOY_MARKS = ("maintenance", "last-deploy")   # Run-Docker.ps1: a deploy is recreating containers / its compose up ended


def restart_signal(now: datetime, *, state_dir: Path | None = None, process_started: Any = None) -> dict | None:
    """The newest restart signal at or before ``now``, or None: this service's own start (``process_started``, the
    process start ``GET /version`` reports; a deploy or the morning start recreates ideas with the stack, and trades and
    web start only once it is healthy) and the deploy marks Run-Docker.ps1 leaves in the read-only watchdog folder
    (``maintenance`` while a deploy recreates containers, ``last-deploy`` when its compose up ended; watchdog.py
    DEPLOY_MARK). A signal after ``now`` (another clock) is not used, so a down service is never hidden by it."""
    if process_started is None:
        from shared.observability.version import build_info
        process_started = build_info("ideas")["started_at"]
    signals = [(at, "this service started") for at in [_parse_iso(process_started)] if at]
    folder = state_dir or _state_dir()
    for name in DEPLOY_MARKS:
        path = folder / name
        if path.is_file():   # no mark = no deploy signal
            signals.append((datetime.fromtimestamp(path.stat().st_mtime, timezone.utc), "a deploy"))
    past = [s for s in signals if s[0] <= now]
    if not past:
        return None
    at, why = max(past, key=lambda s: s[0])
    return {"at": at, "why": why}


def start_window(signal: dict | None, now: datetime, grace_seconds: float | None) -> dict | None:
    """{since, until, message} while ``now`` is within ``grace_seconds`` (config/logging.yaml
    operations.startup_grace_seconds) of the restart ``signal``; None otherwise (a service still not answering is down)."""
    if signal is None or grace_seconds is None:
        return None
    from ideas.clock import ist_hhmm
    since, until = signal["at"], signal["at"] + timedelta(seconds=grace_seconds)
    if now > until:
        return None
    return {"since": _iso(since), "until": _iso(until),
            "message": f"Starting after a restart at {ist_hhmm(since)} IST ({signal['why']}); shown as down if it "
                       f"still does not answer by {ist_hhmm(until)} IST"}


def startup_grace_seconds() -> float:
    """config/logging.yaml operations.startup_grace_seconds (settings registry ops.startup_grace). Raises when missing."""
    from shared.observability.settings import get as get_setting
    value = float(get_setting("operations", "startup_grace_seconds"))
    if value <= 0:
        raise ValueError(f"operations.startup_grace_seconds must be > 0, got {value:g}")
    return value


def start_windows(conn: sqlite3.Connection, since: datetime, now: datetime, grace_seconds: float,
                  signal: dict | None = None) -> list[tuple[datetime, datetime]]:
    """Every start window from ``since`` to ``now`` for the slow list (GET /api/ideas/operations/slow): each restart the
    probe reports show (restart_events, the one restart rule; the process started between the report before and the
    report that saw it, so the window runs from ``previous_at`` to ``at`` + ``grace_seconds``) and the newest restart
    ``signal`` (restart_signal: this process's own start or a deploy mark) + ``grace_seconds``, the same length as
    start_window. A window that begins after ``now`` (another clock) is not used."""
    grace = timedelta(seconds=grace_seconds)
    _names, events = restart_events(conn, since - grace)
    out = [(event["previous_at"] or event["at"] - grace, event["at"] + grace) for event in events if event["at"]]
    if signal is not None:
        out.append((signal["at"], signal["at"] + grace))
    return [(begin, end) for begin, end in out if begin <= now and end >= since]


def ai_card(ai: dict[str, Any]) -> dict[str, Any]:
    if ai.get("state") != OK:
        return {"id": "ai", "label": "AI", "service": "AI service", "health": UNAVAILABLE, "degrading": False,
                "degrading_reasons": [], "message": ai.get("message") or AI_OFF_MESSAGE, "sparkline": []}
    body = ai.get("summary") or {}
    latency, errors = body.get("latency") or {}, body.get("errors") or {}
    runtime = body.get("runtime") or {}
    seconds = lambda v: round(v * 1000, 1) if isinstance(v, (int, float)) else None   # noqa: E731
    # T-2474: an AIAD that answers while its model runtime (Ollama) does not is not ready (NO_RUNTIME)
    health = {"READY": OK, "BLOCKED": WARN, "NO_MODEL": WARN, "NO_RUNTIME": WARN}.get(runtime.get("state"), UNAVAILABLE)
    return {"id": "ai", "label": "AI", "service": "AI service", "health": health, "degrading": False,
            "degrading_reasons": [], "baseline_comparable": False,
            "baseline": {"note": "The AI service keeps no hourly history; no same-hour baseline"},
            "p50_ms": seconds(latency.get("p50_seconds")), "p95_ms": seconds(latency.get("p95_seconds")),
            "error_rate": errors.get("error_rate"), "requests_24h": errors.get("requests"),
            "throughput_per_min": round((errors.get("requests") or 0) / (24 * 60), 3),
            "loaded_models": runtime.get("loaded") or [], "queue": body.get("queue"),
            "gpus": runtime.get("gpus") or [], "sparkline": [], "window": "last 24 hours"}


# ── network reads (short timeout, own cache) ──────────────────────────────────────────────────────────────────

async def _http_get(url: str, headers: dict[str, str], timeout: float) -> tuple[int, Any]:
    from ideas.loopback_url import service_client, within

    async def call():   # T-1381: shared TLS context (no CA-bundle load on the loop) + a total deadline
        async with service_client(timeout) as client:
            return await client.get(url, headers=headers, timeout=timeout)
    response = await within(call(), timeout)
    return response.status_code, (response.json() if response.status_code == 200 else None)


class _Timed:
    """A cached async read with its own TTL and single flight; a failure is cached too (AI off stays cheap).
    T-1276: once a value is held, an expired one is served while ONE background read refreshes it, so a slow AIAD
    summary delays only the very first board, never a later one."""

    def __init__(self, fn: Callable[[], Awaitable[dict]], ttl: float, monotonic: Callable[[], float]):
        self.fn, self.ttl, self._monotonic = fn, ttl, monotonic
        self._cached: tuple[float, dict] | None = None
        self._lock = asyncio.Lock()
        self._refresh: asyncio.Task | None = None

    async def _refresh_now(self) -> None:
        async with self._lock:
            try:
                value = await self.fn()
            except Exception as exc:  # noqa: BLE001 - the held value stays (its age says how old); the next read retries
                _log.warning("ops_board_refresh_failed error=%s", type(exc).__name__)
                return
            self._cached = (self._monotonic(), value)

    @property
    def refreshing(self) -> bool:
        return self._refresh is not None and not self._refresh.done()

    async def get(self) -> dict:
        if self._cached and self._monotonic() - self._cached[0] < self.ttl:
            return self._cached[1]
        if self._cached:
            if not self._lock.locked() and (self._refresh is None or self._refresh.done()):
                self._refresh = asyncio.create_task(self._refresh_now())
            return self._cached[1]
        async with self._lock:
            if self._cached and self._monotonic() - self._cached[0] < self.ttl:
                return self._cached[1]
            value = await self.fn()
            self._cached = (self._monotonic(), value)
            return value


def _unavailable(reason: str, message: str | None = None) -> dict[str, Any]:
    return {"state": UNAVAILABLE, "message": message or AI_OFF_MESSAGE, "reason": redact_text(reason, 200),
            "ai_mode": ai_state.ai_mode()}


def _down_message() -> str:
    return AI_DOWN_ALWAYS_MESSAGE if ai_state.ai_mode() == "always" else AI_OFF_MESSAGE


class OpsBoard:
    def __init__(self, *, status_get: Callable[[], Awaitable[dict]], summary: Callable[[], dict], store: Any,
                 aiad_cfg: Callable[[], tuple[str, str]],
                 http_get: Callable[[str, dict, float], Awaitable[tuple[int, Any]]] = _http_get,
                 ttl: float | None = None, monotonic: Callable[[], float] = time.monotonic,
                 now: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
                 jobs: Callable[[datetime], dict] = jobs_state, slow: Callable[[], dict] | None = None,
                 rest: Callable[[datetime], dict] = night_rest,
                 collection: Callable[[], Awaitable[dict]] | None = None, ban: Callable[[], dict] | None = None,
                 schedule: Callable[[], Any] | None = None, quote_stale: Callable[[], float] | None = None,
                 machine: Callable[[], str | None] | None = None, cash: Callable[[datetime], dict] | None = None,
                 recorder: Callable[[], Awaitable[dict]] | None = None, contracts: Callable[[], dict] | None = None,
                 facts: Callable[[], dict] | None = None, restart: Callable[[datetime], dict | None] = restart_signal,
                 startup_grace: Callable[[], float] = startup_grace_seconds):
        self.status_get, self.summary, self.store = status_get, summary, store
        # T-2521: the newest restart signal and the start window's length (config/logging.yaml)
        self.restart, self.startup_grace = restart, startup_grace
        self.slow = slow        # T-1661: the dev perf capture (Operations.slow); None = not wired
        self.jobs = jobs
        self.rest = rest        # T-2474: the rest cycle's state (collector / night rest) at the board's time
        # T-2509: header.readiness / header.data inputs: the data-collection view, today's ban-list state, the one
        # session schedule and the one quote stale limit (None = not wired: said as not read, never as fine)
        self.collection, self.ban = collection, ban
        self.schedule = schedule or _schedule
        self.quote_stale = quote_stale or params.quote_stale_seconds   # T-2520: the one reader
        # T-2514: the machine role (shared/machine_role.py), the start-of-day cash read state (when, never the figure),
        # the broker's session checks (the recorder), the contract facts and config_context's facts (ban slots,
        # misToday); None = not wired, said as such
        self.machine, self.cash, self.recorder, self.contracts, self.facts = machine, cash, recorder, contracts, facts
        self.aiad_cfg, self.http_get = aiad_cfg, http_get
        self.ttl = ttl if ttl is not None else CACHE_SECONDS
        self._monotonic, self._now = monotonic, now
        self._history: tuple[float, dict] | None = None
        self.computations = 0
        # T-1678 (live 24 Oct: board 0.36-2 s; the System page polls every 15 s, past the 10 s cache, so every poll
        # waited for a full recompute): the board is a _Timed read like the AI sections. Only the very first read
        # waits; after it an expired board is served at once (refreshing: true, cache_age_seconds says how old) while
        # ONE background compute replaces it.
        self.board = _Timed(self._compute, self.ttl, monotonic)
        self.ai = _Timed(self._read_ai, AI_CACHE_SECONDS, monotonic)

    async def get(self) -> dict[str, Any]:
        await self.board.get()
        return self._serve(self.board._cached, refreshing=self.board.refreshing)

    def _serve(self, cached: tuple[float, dict], *, refreshing: bool) -> dict[str, Any]:
        mark, board = cached
        return {**board, "cache_ttl_seconds": self.ttl, "refreshing": refreshing,
                "cache_age_seconds": round(max(0.0, self._monotonic() - mark), 1)}

    async def _read_ai(self) -> dict[str, Any]:
        base, token = self.aiad_cfg()
        if not token:
            return _unavailable("AI client token is not configured", AI_NOT_CONFIGURED_MESSAGE)
        slow = f"AI service did not answer within {AI_TIMEOUT_SECONDS:g} s"
        try:
            code, body = await asyncio.wait_for(
                self.http_get(f"{base}/v1/operations/summary", {"Authorization": f"Bearer {token}"},
                              AI_TIMEOUT_SECONDS), AI_TIMEOUT_SECONDS + 0.5)
        except (TimeoutError, asyncio.TimeoutError):
            return _unavailable(slow, AI_SLOW_MESSAGE)
        except httpx.ConnectTimeout as exc:   # no connection made: the same as refused
            return _unavailable(f"AI service unreachable: {type(exc).__name__}", _down_message())
        except httpx.TimeoutException as exc:  # T-1276: connected, answer too slow (live: ReadTimeout) = running
            return _unavailable(f"{slow} ({type(exc).__name__})", AI_SLOW_MESSAGE)
        except Exception as exc:  # noqa: BLE001 - AI off/unreachable is a state, never an error
            return _unavailable(f"AI service unreachable: {type(exc).__name__}", _down_message())
        if code != 200 or not isinstance(body, dict):
            return _unavailable(f"AI service HTTP {code}", AI_ERROR_MESSAGE)
        return {"state": OK, "summary": body, "fetched_at": _iso(self._now())}


    def _read_history(self, now: datetime) -> dict[str, Any]:
        cached = self._history
        if cached and self._monotonic() - cached[0] < HISTORY_CACHE_SECONDS:
            return cached[1]
        try:
            value = history(self.store, now)
        except Exception as exc:  # noqa: BLE001 - baseline missing: cards stay up, DEGRADING cannot be judged
            _log.warning("ops_board_history_failed error=%s", type(exc).__name__)
            value = {"baseline": {}, "sparklines": {}, "restarts": {}, "stack_restarts": {}, "error": type(exc).__name__}
        self._history = (self._monotonic(), value)
        return value

    def _read_start(self, now: datetime) -> tuple[dict | None, float | None, str | None]:
        """(start window or None, its length, why it could not be read). An unreadable length: no service reads as
        starting (one not answering stays down) and the board says why in ``thresholds``."""
        try:
            grace = self.startup_grace()
        except (KeyError, ValueError) as exc:
            _log.warning("ops_board_startup_grace_unreadable error=%s", type(exc).__name__)
            return None, None, f"operations.startup_grace_seconds not readable ({type(exc).__name__}: {exc})"
        return start_window(self.restart(now), now, grace), grace, None

    def _read_slow(self) -> dict[str, Any] | None:
        if self.slow is None:
            return None
        try:
            return self.slow()
        except Exception as exc:  # noqa: BLE001 - the dev perf capture never fails the board
            _log.warning("ops_board_slow_failed error=%s", type(exc).__name__)
            return {"enabled": True, "incidents": 0, "items": [], "error": type(exc).__name__}

    def _read_rest(self, now: datetime) -> dict[str, Any]:
        try:
            return self.rest(now)
        except Exception as exc:  # noqa: BLE001 - not known to rest: every service is judged as it answers
            _log.warning("ops_board_rest_failed error=%s", type(exc).__name__)
            return {"collector": False, "stack": False, "session": None, "should_run": None, "error": type(exc).__name__}

    async def _read_collection(self) -> tuple[dict | None, str | None]:
        if self.collection is None:
            return None, "not wired"
        try:
            return await self.collection(), None
        except Exception as exc:  # noqa: BLE001 - an unread view is a capture GAP with its reason, never "OK"
            _log.warning("ops_board_collection_failed error=%s", type(exc).__name__)
            return None, type(exc).__name__

    def _read_ban(self) -> tuple[dict | None, str | None]:
        if self.ban is None:
            return None, "not wired"
        try:
            return self.ban(), None
        except Exception as exc:  # noqa: BLE001 - an unread ban list is a watch item with its reason
            _log.warning("ops_board_ban_failed error=%s", type(exc).__name__)
            return None, type(exc).__name__

    async def _read_recorder(self) -> tuple[dict | None, str | None]:
        if self.recorder is None:
            return None, "not wired"
        try:
            return await self.recorder(), None
        except Exception as exc:  # noqa: BLE001 - an unread recorder state is a watch item with its reason
            _log.warning("ops_board_recorder_failed error=%s", type(exc).__name__)
            return None, type(exc).__name__

    @staticmethod
    def _call(name: str, fn: Callable[..., Any] | None, *args: Any) -> tuple[Any, str | None]:
        if fn is None:
            return None, "not wired"
        try:
            return fn(*args), None
        except Exception as exc:  # noqa: BLE001 - an unread input is said as not read, never as fine
            _log.warning("ops_board_%s_failed error=%s", name, type(exc).__name__)
            return None, type(exc).__name__

    def _header_facts(self, status: dict, cards: list[dict], rest: dict, collection: tuple, ban: tuple,
                      recorder: tuple, now: datetime) -> dict[str, Any]:
        from ideas import header_facts
        try:
            schedule = self.schedule()
        except Exception as exc:  # noqa: BLE001 - an unreadable schedule: the calendar item fails closed (act now)
            _log.warning("ops_board_schedule_failed error=%s", type(exc).__name__)
            schedule = None
        machine = self._call("machine", self.machine)[0]
        cash, cash_error = self._call("cash", self.cash, now)
        contracts, contracts_error = self._call("contracts", self.contracts)
        facts = self._call("facts", self.facts)[0]
        budget, budget_error = self._call("quote_stale", self.quote_stale)   # T-2520: unread = said, never "fresh"
        return header_facts.build(status=status, cards=cards, rest=rest, collection=collection[0],
                                  collection_error=collection[1], ban=ban[0], ban_error=ban[1], schedule=schedule,
                                  now=now, budget_seconds=budget, budget_error=budget_error, machine=machine, cash=cash,
                                  cash_error=cash_error, recorder=recorder[0], recorder_error=recorder[1],
                                  contracts=contracts, contracts_error=contracts_error, facts=facts)

    async def _compute(self) -> dict[str, Any]:
        self.computations += 1
        now = self._now()
        # T-2142: the "where AI helped" read of the server's in-memory usage (empty after every server restart) is gone;
        # the AI page reads AIAD's own 7-day request record (ai.requests.by_task) instead.
        status, summary, probe, hist, ai, jobs = await asyncio.gather(
            self.status_get(), asyncio.to_thread(self.summary), asyncio.to_thread(latest_probe, self.store, now),
            asyncio.to_thread(self._read_history, now), self.ai.get(), asyncio.to_thread(self.jobs, now))
        slow = await asyncio.to_thread(self._read_slow)
        rest = await asyncio.to_thread(self._read_rest, now)
        starting, grace, grace_error = await asyncio.to_thread(self._read_start, now)
        collection, ban, recorder = await asyncio.gather(self._read_collection(), asyncio.to_thread(self._read_ban),
                                                         self._read_recorder())
        cards = [build_card(card, label, service, probe_name, status=status, summary=summary, probe=probe, hist=hist,
                            jobs=jobs, starting=starting) for card, label, service, probe_name in CARDS]
        apply_rest(cards, rest)
        cards.insert(6, ai_card(ai))      # ideas, collector, market-data, broker, trades, jobs, ai, web
        sources = status.get("sources") or {}
        watchdog, incidents = sources.get("watchdog") or {}, sources.get("incidents") or {}
        overall = status.get("overall") or UNAVAILABLE
        if any(c["health"] == FAULT for c in cards if c["id"] != "ai"):
            overall = FAULT
        causes = overall_causes(status, cards) + slow_causes(slow)
        if slow and slow.get("incidents") and overall == OK:
            overall = WARN
        facts = await asyncio.to_thread(self._header_facts, status, cards, rest, collection, ban, recorder, now)
        ai_section = {k: v for k, v in ai.items() if k != "summary"}
        if ai.get("state") == OK:
            ai_section.update({k: ai["summary"].get(k) for k in ("runtime", "queue", "requests", "latency", "errors",
                                                                 "usefulness", "knowledge", "retrieval", "jobs")})
        return {
            "schema": SCHEMA, "computed_at": _iso(now), "read_only": True,
            "header": {
                "overall": overall,
                "degrading": [c["id"] for c in cards if c.get("degrading")],
                "causes": causes,
                "market_session": status.get("market_session"), "market_open": status.get("market_open"),
                "night_rest": rest,   # T-2474: collector / whole-stack rest by the rest cycle (shared.session time)
                # T-2509: the header's "Ready" and "Data" chips, computed once here (ideas/header_facts.py)
                "readiness": facts["readiness"], "data": facts["data"],
                "kite_usage": summary.get("market_data_requests"),
                "watchdog": {k: watchdog.get(k) for k in ("status", "observed_at", "age_seconds", "reason", "memory")},
                "incidents_today": {"status": incidents.get("status"), "count": incidents.get("count_today"),
                                    "needs_human": incidents.get("needs_human_today"),
                                    "latest": incidents.get("latest") or []},
            },
            "cards": cards,
            "slow": slow,
            "ai": ai_section,
            "thresholds": {"degrading_ratio": DEGRADING_RATIO, "baseline_days": BASELINE_DAYS,
                           "min_samples": MIN_SAMPLES, "error_rate_floor": ERROR_RATE_FLOOR,
                           "decision_freshness_budget_seconds": DECISION_FRESHNESS_BUDGET_SECONDS,
                           "history_cache_seconds": HISTORY_CACHE_SECONDS, "ai_timeout_seconds": AI_TIMEOUT_SECONDS,
                           "startup_grace_seconds": grace,
                           **({"startup_grace_error": grace_error} if grace_error else {})},
            "sources": {"status": "/api/ideas/system/status", "summary": "/api/ideas/operations/summary",
                        "history": "operational_events + operational_minutes + operational_reports",
                        "ai": "AI service /v1/operations/summary"},
        }


def _schedule() -> Any:
    import shared.session
    return shared.session.load()


RECORDER_TIMEOUT_SECONDS = 2.0


def broker_url(env: Any = None) -> str:
    """The broker's address inside the stack (SERVER_INTERNAL_URL, else the compose name in Docker, else loopback)."""
    import os
    env = os.environ if env is None else env
    docker = os.path.exists("/.dockerenv")
    return (env.get("SERVER_INTERNAL_URL") or ("http://broker:8000" if docker else "http://127.0.0.1:8000")).rstrip("/")


def session_checks_reader(http_get: Callable[[str, dict, float], Awaitable[tuple[int, Any]]] = _http_get,
                          env: Any = None) -> Callable[[], Awaitable[dict]]:
    """T-2514: the broker's session checks (GET /session/today; its "Session recorder" check is the one recorder rule,
    broker session_controller._recorder_check, timed by shared.session). Raises when it does not answer."""
    base = broker_url(env)

    async def read() -> dict:
        code, body = await http_get(f"{base}/session/today", {}, RECORDER_TIMEOUT_SECONDS)
        if code != 200 or not isinstance(body, dict):
            raise RuntimeError(f"HTTP {code}")
        return body
    return read


def _machine() -> str | None:
    from shared.machine_role import machine_role
    return machine_role()[0]


def _contract_facts() -> dict:
    from ideas.instruments import get_contract_facts, get_registry
    return get_contract_facts().status(get_registry().option_roots())


def _config_facts() -> dict:
    from ideas import config_context
    return config_context.current().get("facts") or {}


def wire(*, status_model: Any, operations: Any, collection: Callable[[], Awaitable[dict]] | None = None,
         ban: Callable[[], dict] | None = None) -> OpsBoard:
    from ideas import aiad_text, capital_snapshot
    return OpsBoard(status_get=status_model.get, summary=operations.summary, store=operations.store,
                    aiad_cfg=aiad_text._cfg, slow=getattr(operations, "slow", None), collection=collection, ban=ban,
                    machine=_machine, cash=capital_snapshot.first_read, recorder=session_checks_reader(),
                    contracts=_contract_facts, facts=_config_facts)


def build_router(get_board: Callable[[Any], OpsBoard]) -> APIRouter:
    router = APIRouter()

    @router.get("/api/ideas/operations/board")
    async def operations_board(request: Request) -> dict[str, Any]:
        """T-1216: the AI admin board's cards (cached 10 s, single flight). Read-only."""
        return await get_board(request).get()

    return router
