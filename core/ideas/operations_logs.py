"""T-3414 (owner 12 Nov 2026, P0): one place for every service's logs.

Nothing new is collected or stored here. Every Python service already sends its WARNING / ERROR / CRITICAL records and
its named INFO events (``extra={'log_event': ...}``: batch job start / result / failure, Kite state changes, capture
warnings) through ``shared.observability`` (CentralHandler -> TelemetryClient -> POST /api/ideas/operations/events) into
the ONE observability store (``operational_events``, archived and pruned by Operations.prune, config/logging.yaml
retention). This module only READS that store, joined with the two records the host keeps beside it (read-only mounts
under MARKETMIND_STATE_DIR): the watchdog's incidents.jsonl (system_status.incident_reports) and the deploy marks
(ops_board.DEPLOY_MARKS), plus the service restarts the 60 s probe reports show (ops_board.restart_events).

GET /api/ideas/operations/logs?service=&level=&since=&until=&q=&limit= answers, newest first:
  items     the matching rows (service = the compose service, plain), each with its redacted data
  pinned    errors (ERROR / CRITICAL) and watchdog incidents of the window, so they sit on top of the page
  counts    rows per service x level over the whole window (before the service / level / search filters)
Owner-only through the front door (core/web/lib/front-door-routes.json private.refused).
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

from shared.observability.client import sanitize
from shared.observability.redact import redact_text

from ideas.clock import IST

LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL")
_RANK = {name: i for i, name in enumerate(LEVELS)}
_ALIASES = {"WARN": "WARNING", "FATAL": "CRITICAL", "INCIDENT": "ERROR"}

# The telemetry service names -> the compose service the owner sees (`docker logs <name>`). The batch programs run in
# the jobs container, the browser's reports are the web app's.
SERVICE_OF = {"SERVER": "broker", "ORCHESTRATOR": "ideas", "TRACKER": "trades", "INSIGHT_DATA": "market-data",
              "INSIGHT": "market-data", "BATCH_SCHEDULER": "jobs", "MARKET_EVENTS": "jobs", "INSIGHT_ARCHIVE": "jobs",
              "BACKTEST": "jobs", "SIGNAL_ENGINE": "collector", "CLIENT": "web",
              "AI": "ai",   # T-3415: the ai service's own logs (shared.observability, the telemetry token)
              "WEB_SERVER": "web"}   # T-3416: the web server's own errors (instrumentation.js onRequestError)
# The probe's names (operations.probe_targets) -> the compose service.
PROBE_SERVICE = {"SERVER": "broker", "ORCHESTRATOR": "ideas", "TRACKER": "trades", "INSIGHT": "market-data",
                 "CLIENT": "web", "SIGNAL_ENGINE": "collector"}
SERVICES = ("web", "broker", "ideas", "trades", "market-data", "jobs", "collector", "ai", "watchdog", "deploy")
# What still writes only to its container's console (docker logs), said on the page instead of hidden.
NOT_COLLECTED = (
    {"service": "web", "why": "the web server's plain console lines stay in docker logs web; its errors are here"},
    {"service": "jobs", "why": "a batch program's plain console output stays in docker logs jobs; its start, result "
                              "and failure are here"},
)

DEFAULT_LIMIT, MAX_LIMIT = 200, 500
SCAN_MAX = 20000          # rows read per answer at most (newest first); `truncated` says when the window held more
PINNED_MAX = 20
_SKIP_EVENTS = ("page_timing",)   # page speed rows: the System > slow list reads them, they are not log lines
_RELATIVE = re.compile(r"^(\d{1,4})([mhd])$")


def window(since: str | None, until: str | None, now: datetime) -> tuple[datetime, datetime, str]:
    """(from, to, label). ``since``: '15m' / '1h' / '24h' / '7d', 'today' (IST midnight), or an ISO time (custom);
    default the last hour. ``until``: an ISO time, default now. ValueError on anything else."""
    end = _parse(until) if until else now
    text = (since or "1h").strip().lower()
    if text == "today":
        midnight = now.astimezone(IST).replace(hour=0, minute=0, second=0, microsecond=0)
        return midnight.astimezone(timezone.utc), end, "today"
    match = _RELATIVE.match(text)
    if match:
        amount, unit = int(match.group(1)), match.group(2)
        delta = {"m": timedelta(minutes=amount), "h": timedelta(hours=amount), "d": timedelta(days=amount)}[unit]
        return end - min(delta, timedelta(days=31)), end, f"last {amount}{unit}"
    start = _parse(since)
    if start >= end:
        raise ValueError("since must be before until")
    return start, end, "custom"


def _parse(text: str) -> datetime:
    value = datetime.fromisoformat(str(text).strip().replace("Z", "+00:00"))
    return (value if value.tzinfo else value.replace(tzinfo=IST)).astimezone(timezone.utc)


def level_name(text: Any) -> str | None:
    name = str(text or "").strip().upper()
    name = _ALIASES.get(name, name)
    return name if name in _RANK else None


def row_level(event: str, data: dict) -> str | None:
    """The level of one stored row; None = not a log line (a successful request row)."""
    level = level_name(data.get("level"))
    if level:
        return level
    severity = level_name(data.get("severity"))
    if severity:
        return severity
    if event == "http_request":
        status = data.get("status")
        return "ERROR" if isinstance(status, (int, float)) and status >= 500 and not data.get("unavailable") else None
    if event == "page_crash":
        return "ERROR"
    return "INFO"


def _plain_event(event: str) -> str:
    return event.replace("_", " ").strip().capitalize() if event else "Log line"


def _message(event: str, data: dict) -> str:
    if isinstance(data.get("message"), str) and data["message"].strip():
        return data["message"]
    if event == "http_request":
        return f"{data.get('method', '')} {data.get('route') or data.get('path', '')} answered {data.get('status')}"
    return _plain_event(event)


def _redacted(value: Any) -> Any:
    """Every string redacted again on the way out (rows were redacted when stored; this covers older rows)."""
    if isinstance(value, dict):
        return {k: _redacted(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_redacted(v) for v in value]
    return redact_text(value, 4000) if isinstance(value, str) else value


def store_rows(conn, start: datetime, end: datetime, scan: int = SCAN_MAX) -> tuple[list[dict], bool]:
    """The log rows of the window from operational_events, newest first; True when the scan cap was reached."""
    rows = conn.execute(
        "SELECT payload FROM operational_events WHERE timestamp >= ? AND timestamp < ?"
        f" AND event NOT IN ({','.join('?' * len(_SKIP_EVENTS))})"
        " AND (event <> 'http_request' OR CAST(json_extract(payload,'$.data.status') AS INTEGER) >= 500)"
        " ORDER BY timestamp DESC LIMIT ?",
        (start.isoformat(), end.isoformat(), *_SKIP_EVENTS, scan + 1)).fetchall()
    out = []
    for row in rows[:scan]:
        try:
            record = json.loads(row[0])
        except (ValueError, TypeError):
            continue
        data = record.get("data") if isinstance(record.get("data"), dict) else {}
        event = str(record.get("event") or "")
        level = row_level(event, data)
        if level is None:
            continue
        program = str(record.get("service") or "")
        rest = {k: v for k, v in data.items() if k not in ("message", "level", "logger")}
        out.append({"id": record.get("event_id"), "at": record.get("timestamp"), "kind": "log",
                    "service": SERVICE_OF.get(program, program.lower() or "unknown"), "program": program,
                    "level": level, "event": event, "message": _message(event, data),
                    "logger": data.get("logger"), "request_id": record.get("request_id"), "data": rest})
    return out, len(rows) > scan


def incident_rows(state_dir: Path, start: datetime, end: datetime) -> list[dict]:
    """The watchdog's incidents seen in the window (ERROR; CRITICAL when it handed over to a human)."""
    from ideas.system_status import incident_reports
    out = []
    for item in incident_reports(state_dir / "incidents.jsonl"):
        if not (start <= item["at"] < end or start <= item["first_at"] < end):
            continue
        report = item["report"]
        out.append({"id": f"incident-{report.get('at')}", "at": item["at"].isoformat(), "kind": "incident",
                    "service": "watchdog", "program": "WATCHDOG",
                    "level": "CRITICAL" if item["needs_human"] else "ERROR", "event": "watchdog_incident",
                    "message": item["title"] or "Watchdog incident", "logger": None, "request_id": None,
                    "data": {"first_seen": item["first_at"].isoformat(), "times_seen": item["count"],
                             "needs_you": item["needs_human"], "report": sanitize(report)}})
    return out


def deploy_rows(state_dir: Path, start: datetime, end: datetime) -> list[dict]:
    """A deploy mark (Run-Docker.ps1: maintenance while containers are recreated, last-deploy when it ended) whose
    time falls in the window, as one INFO row each."""
    from ideas.ops_board import DEPLOY_MARKS
    words = {"maintenance": "A deploy started recreating containers", "last-deploy": "A deploy finished"}
    out = []
    for name in DEPLOY_MARKS:
        path = state_dir / name
        if not path.is_file():
            continue
        at = datetime.fromtimestamp(path.stat().st_mtime, timezone.utc)
        if start <= at < end:
            out.append({"id": f"deploy-{name}-{int(at.timestamp())}", "at": at.isoformat(), "kind": "deploy",
                        "service": "deploy", "program": "DEPLOY", "level": "INFO", "event": f"deploy_{name}".replace("-", "_"),
                        "message": words.get(name, name), "logger": None, "request_id": None, "data": {"mark": name}})
    return out


def restart_rows(conn, start: datetime, end: datetime) -> list[dict]:
    """Service restarts the 60 s probe reports show (ops_board.restart_events, the one restart rule): INFO when the
    whole stack restarted together (a deploy, the morning start), WARNING when one service restarted on its own."""
    from ideas.ops_board import restart_events
    _, events = restart_events(conn, start - timedelta(minutes=3), end)
    out = []
    for event in events:
        at = event.get("at")
        if at is None or not (start <= at < end):
            continue
        names = sorted(PROBE_SERVICE.get(s, s.lower()) for s in event.get("services") or ())
        stack = bool(event.get("stack"))
        for name in names:
            out.append({"id": f"restart-{name}-{int(at.timestamp())}", "at": at.isoformat(), "kind": "restart",
                        "service": name, "program": "PROBE", "level": "INFO" if stack else "WARNING",
                        "event": "service_restarted",
                        "message": f"{name} restarted" + (" with the rest of the stack" if stack else " on its own"),
                        "logger": None, "request_id": None,
                        "data": {"with_stack": stack, "restarted": names,
                                 "last_seen_before": event["previous_at"].isoformat() if event.get("previous_at") else None}})
    return out


def _matches(row: dict, services: set[str] | None, min_rank: int | None, query: str | None) -> bool:
    if services and row["service"] not in services:
        return False
    if min_rank is not None and _RANK[row["level"]] < min_rank:
        return False
    if query:
        text = " ".join(str(row.get(k) or "") for k in ("event", "message", "logger", "service", "program")).lower()
        if query not in text and query not in json.dumps(row.get("data"), default=str).lower():
            return False
    return True


def read(connect: Callable, state_dir: Path, *, service: str | None = None, level: str | None = None,
         since: str | None = None, until: str | None = None, q: str | None = None, limit: int = DEFAULT_LIMIT,
         now: datetime | None = None, scan: int = SCAN_MAX) -> dict[str, Any]:
    """The Logs page's one read (module doc). ``service``: comma-separated compose names; ``level``: the lowest level
    shown (WARNING = warnings, errors and critical). ValueError on a bad window or level."""
    now = now or datetime.now(timezone.utc)
    start, end, label = window(since, until, now)
    min_level = level_name(level) if level else None
    if level and min_level is None:
        raise ValueError(f"unknown level {level!r}")
    services = {s.strip().lower() for s in (service or "").split(",") if s.strip()} or None
    query = (q or "").strip().lower()[:200] or None
    limit = max(1, min(int(limit), MAX_LIMIT))
    with connect() as conn:
        rows, truncated = store_rows(conn, start, end, scan)
        rows += restart_rows(conn, start, end)
    rows += incident_rows(state_dir, start, end) + deploy_rows(state_dir, start, end)
    rows.sort(key=lambda r: r["at"] or "", reverse=True)
    rows = [_redacted(r) for r in rows]
    counts: dict[str, dict[str, int]] = {name: {} for name in SERVICES}
    for row in rows:
        per = counts.setdefault(row["service"], {})
        per[row["level"]] = per.get(row["level"], 0) + 1
    min_rank = _RANK[min_level] if min_level else None
    shown = [r for r in rows if _matches(r, services, min_rank, query)]
    errors = [r for r in rows if _RANK[r["level"]] >= _RANK["ERROR"] and r["kind"] != "incident"
              and _matches(r, services, None, query)]
    incidents = [r for r in rows if r["kind"] == "incident" and _matches(r, services, None, query)]
    return {"generated_at": now.isoformat(),
            "window": {"since": start.isoformat(), "until": end.isoformat(), "label": label},
            "filters": {"service": sorted(services) if services else None, "level": min_level, "q": query,
                        "limit": limit},
            "items": shown[:limit], "matched": len(shown),
            "pinned": {"errors": errors[:PINNED_MAX], "errors_total": len(errors),
                       "incidents": incidents[:PINNED_MAX], "incidents_total": len(incidents)},
            "counts": counts, "levels": list(LEVELS), "services": list(counts),
            "scanned": len(rows), "truncated": truncated,
            "not_collected": list(NOT_COLLECTED)}
