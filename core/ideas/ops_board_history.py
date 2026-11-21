"""The Operations board's history reads (split from ideas.ops_board, T-4133): the request-time baseline per service,
the 24-hour sparklines, the restart history and events, and the last probe report, all from the Operations store's
SQLite tables (the caller's connection). Repository role: SQL reads only; nothing is written; a missing table reads
as no history."""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Any
from shared.observability.ops_minutes import counts_as_server_error, minute_stats, request_weight
from shared.observability.packed_read import packed_rows
from shared.observability.percentile import nearest_rank
from shared.contracts.numeric import env_float


BASELINE_DAYS = int(env_float("OPS_BOARD_BASELINE_DAYS", 7))
BASELINE_ROWS_PER_WINDOW = int(env_float("OPS_BOARD_BASELINE_ROWS_PER_WINDOW", 10000))
SPARKLINE_HOURS = 24


# a service that starts after another one's health check (trades after decisions) shows its restart one probe report
# (~60 s) later: restart reports this close are one stack-wide event (restart_history)
STACK_RESTART_WINDOW_S = env_float("OPS_BOARD_STACK_RESTART_WINDOW_SECONDS", 180.0)
BATCH_FAILURE_EVENTS = ("batch_job_failed",)


def _iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat()


def _stamp(value: datetime) -> str:
    """The comparison form of operational_events.timestamp (UTC ISO, lexically ordered)."""
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")


def _http_rows(conn: sqlite3.Connection, lo: str, hi: str) -> list[tuple]:
    sql = ("SELECT service, json_extract(payload,'$.data.duration_ms'), json_extract(payload,'$.data.status'), "
           "json_extract(payload,'$.data.sampled'), json_extract(payload,'$.data.unavailable') "
           "FROM operational_events{idx} WHERE event='http_request' AND timestamp >= ? AND timestamp < ? "
           "AND COALESCE(json_extract(payload,'$.data.streaming'),0)=0 LIMIT ?")
    args = (lo, hi, BASELINE_ROWS_PER_WINDOW)
    try:
        return packed_rows(conn, sql.format(idx=" INDEXED BY operational_event_time"), args, 5)   # T-4303: one step
    except sqlite3.OperationalError as exc:
        if "no such index" not in str(exc):
            raise
        return packed_rows(conn, sql.format(idx=""), args, 5)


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


# A sparkline hour that ended this long ago no longer changes (the telemetry writer delivers within seconds; the daily prune
# folds raw rows into minutes without changing a sum). Technical bound, no trading value.
SPARKLINE_SETTLE_S = 300


def sparklines(conn: sqlite3.Connection, now: datetime, settled: dict | None = None) -> dict[str, list[dict[str, Any]]]:
    """24 hourly points per service (requests, 5xx, mean ms) from the one-minute aggregates + raw rows.

    Live 19 Nov 2026 (19:31 IST, a 905 MB store): every refresh of this read scanned all 24 hours of raw http rows
    (0.73 s of CPU on a copy, JSON-decoding each row's payload), the longest of the history reads that kept the
    interpreter busy while the Ideas refresh and the status reads waited. ``settled`` (the caller's dict, kept between
    refreshes) holds the hours that ended more than SPARKLINE_SETTLE_S ago: they are read once; a refresh reads only the
    hours not yet settled (the current one and, for a few minutes, the one before)."""
    end = now.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
    start = end - timedelta(hours=SPARKLINE_HOURS)
    stamps = [start + timedelta(hours=h) for h in range(SPARKLINE_HOURS)]
    hours = [t.strftime("%Y-%m-%dT%H") for t in stamps]
    cache = settled if settled is not None else {}
    for old in [k for k in cache if k < hours[0]]:
        del cache[old]
    todo = [t for t, key in zip(stamps, hours) if key not in cache]
    fresh: dict[str, dict[str, list[float]]] = {}      # hour -> service -> [events, errors, n, sum_ms]
    if todo:
        for row in minute_stats(conn, todo[0].strftime("%Y-%m-%dT%H:%M"), end.strftime("%Y-%m-%dT%H:%M")):
            if row["event"] != "http_request":
                continue
            point = fresh.setdefault(row["minute"][:13], {}).setdefault(row["service"], [0, 0, 0, 0.0])
            point[0] += row["events"]
            point[1] += row["server_errors"]
            point[2] += row["duration_n"]
            point[3] += row["duration_sum_ms"]
        for t in todo:
            if t + timedelta(hours=1) + timedelta(seconds=SPARKLINE_SETTLE_S) <= now:
                cache[t.strftime("%Y-%m-%dT%H")] = fresh.get(t.strftime("%Y-%m-%dT%H"), {})
    acc: dict[str, dict[str, list[float]]] = {}
    for key in hours:
        for service, point in (cache.get(key) if key in cache else fresh.get(key, {})).items():
            acc.setdefault(service, {})[key] = point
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
    rows = packed_rows(conn, sql + " ORDER BY captured_at", args, 2)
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


def history(store: Any, now: datetime, settled: dict | None = None) -> dict[str, Any]:
    with store.connect() as conn:
        # T-1333: the GROUP BY / ORDER BY temp b-trees go to memory - the container's root filesystem is read-only, so
        # SQLite's default temp files failed with 'database or disk is full' and the whole history (baseline,
        # sparklines, restarts) was empty all day
        conn.execute("PRAGMA temp_store = MEMORY")
        own, stack = restart_history(conn, now)
        return {"baseline": baseline(conn, now), "sparklines": sparklines(conn, now, settled), "restarts": own,
                "stack_restarts": stack,
                "computed_at": _iso(now)}


def latest_probe(store: Any, now: datetime) -> dict[str, Any]:
    """The newest probe report's per-service runtime (CPU %, RSS) and batch failures in the last 24 h: the failed RUNS
    (``batch_failures_24h``: every failed try of a job is one) and, T-4143, the JOBS they belong to
    (``batch_failed_jobs_24h``: names, once each), so "6 failed" beside "1 failed" can be read as 6 tries of 1 job."""
    with store.connect() as conn:
        row = conn.execute("SELECT payload FROM operational_reports ORDER BY captured_at DESC LIMIT 1").fetchone()
        try:
            failed = conn.execute(
                "SELECT payload FROM operational_events INDEXED BY operational_event_time WHERE event IN "
                f"({','.join('?' * len(BATCH_FAILURE_EVENTS))}) AND timestamp >= ?",
                (*BATCH_FAILURE_EVENTS, _stamp(now - timedelta(hours=24)))).fetchall()
            failures, names = len(failed), sorted({n for n in (_failed_job(r[0]) for r in failed) if n})
        except sqlite3.OperationalError:
            failures = names = None
    report = json.loads(row[0]) if row else {}
    services = {s.get("service"): s for s in report.get("services") or []}
    return {"captured_at": report.get("captured_at"), "services": services, "batch_failures_24h": failures,
            "batch_failed_jobs_24h": names}


def _failed_job(payload: Any) -> str | None:
    """The job a stored batch failure event names (jobs/runner.py emits ``job``); None when it cannot be read."""
    try:
        data = json.loads(payload).get("data")
    except (TypeError, ValueError, AttributeError):
        return None
    job = data.get("job") if isinstance(data, dict) else None
    return str(job) if job else None
