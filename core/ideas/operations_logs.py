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
  pinned    alerts (owner level ALERT: the owner must act) and watchdog incidents of the window, on top of the page
  counts    rows per service x owner level (INFO / WARN / ALERT, T-3807) over the whole window (before the service /
            level / search filters)
Owner-only through the front door (core/web/lib/front-door-routes.json private.refused).
"""
from __future__ import annotations

import json
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

from shared.observability.client import sanitize
from shared.observability.levels import OWNER_LEVELS, at_least, owner_level   # T-3807: the one INFO/WARN/ALERT map
from shared.observability.packed_read import packed_rows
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
# What still writes only to its container's console (docker logs), said on the page instead of hidden. T-3477: those
# console lines are in the Whole day view (the watchdog's copy of every container's docker log).
NOT_COLLECTED = (
    {"service": "web", "why": "the web server's plain console lines are not in this list (see Whole day); its errors "
                             "are here"},
    {"service": "jobs", "why": "a batch program's plain console output is not in this list (see Whole day); its start, "
                              "result and failure are here"},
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


def words_of(event: str, data: dict) -> str | None:
    """T-3807 (live 19 Nov 2026: Logs lines 'Sqlite slow', 'Monitor build slow', 'Idea ws quote failed: ReadTimeout' with no
    detail): the row as the owner's ONE wording (shared.observability.console_text, the same sentence ``docker logs``
    shows), from the message and the record's fields. None when the row has nothing to say beyond its message. Pure."""
    from shared.observability import console_text
    fields = data.get("fields") if isinstance(data.get("fields"), dict) else {}
    fields = _redacted({**{k: v for k, v in data.items() if k not in ("message", "level", "logger", "fields")}, **fields})
    message = redact_text(data["message"], 4000) if isinstance(data.get("message"), str) else ""   # never from an unredacted row
    named = event if event and event != "application_log" else None   # an ordinary log line names its event first in its message
    try:
        said = console_text.sentence(message.strip() or named or "", named, fields)
    except Exception:   # noqa: BLE001 - the wording is a convenience; the row still carries its message
        return None
    said = " ".join(str(said or "").split())
    return said if said and said != " ".join(message.split()) else None


def _redacted(value: Any) -> Any:
    """Every string redacted again on the way out (rows were redacted when stored; this covers older rows)."""
    if isinstance(value, dict):
        return {k: _redacted(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_redacted(v) for v in value]
    return redact_text(value, 4000) if isinstance(value, str) else value


def fetch_raw(conn, start: datetime, end: datetime, limit: int) -> list:
    """The stored payloads of the window, newest first, at most ``limit``: the only SQL of the Logs read."""
    return packed_rows(conn,   # T-4303: one step, not one interpreter turn per stored row (up to SCAN_MAX)
        "SELECT payload FROM operational_events WHERE timestamp >= ? AND timestamp < ?"
        f" AND event NOT IN ({','.join('?' * len(_SKIP_EVENTS))})"
        " AND (event <> 'http_request' OR CAST(json_extract(payload,'$.data.status') AS INTEGER) >= 500)"
        " ORDER BY timestamp DESC LIMIT ?",
        (start.isoformat(), end.isoformat(), *_SKIP_EVENTS, limit), 1)


class StoredRow(dict):
    """One stored log row as the page keeps it (T-4147 + the Logs cache): parsed once, owner level set, its wording and
    its redaction NOT yet done. ``held`` = (event, raw data); ``final`` = the redacted copy, built the first time the row is
    shown or searched and then kept with the row (a cached row is never redacted twice); ``worded`` = its words are in
    ``final``. Wording and redacting all 20,000 rows of a window were most of a 6-hour search's 17 s on the live app."""
    __slots__ = ("held", "final", "worded")


def rows_of(raw: list) -> list[StoredRow]:
    """The log rows of stored payloads (a successful request row is no log line); pure Python, no connection held, no
    redaction and no wording yet (``StoredRow``)."""
    out = []
    for row in raw:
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
        item = StoredRow({"id": record.get("event_id"), "at": record.get("timestamp"), "kind": "log",
                          "service": SERVICE_OF.get(program, program.lower() or "unknown"), "program": program,
                          "level": level, "event": event, "message": _message(event, data), "words": None,
                          "logger": data.get("logger"), "request_id": record.get("request_id"), "data": rest})
        item["owner_level"] = row_owner_level(item)    # the level is stored beside the row, never inside redacted text
        item.held, item.final, item.worded = (event, data), None, False
        out.append(item)
    return out


def redacted_row(row: dict) -> dict:
    """The row as the page shows it, strings redacted again on the way out. A stored row does it once and keeps it."""
    if not isinstance(row, StoredRow):
        return row
    if row.final is None:
        row.final = _redacted(row)
    return row.final


def finished_row(row: dict) -> dict:
    """``redacted_row`` plus the owner's wording (a stored row's words are built only when it is shown). Pure."""
    out = redacted_row(row)
    if isinstance(row, StoredRow) and not row.worded:
        out["words"] = words_of(*row.held)
        row.worded = True
    return out


# Live 19 Nov 2026 (19:31 IST, the Logs page open, market closed): "Database orchestrator-observability.sqlite3 was slow:
# connect took 2.1-4.9 s (working 0.8-1.8 s, in write no)" every minute or two, "Ideas refresh took 1.0-2.2 s ... building
# the list" and a System status source timing out, all evening. The page polls this read every 15 s (hooks/useLogs). Each
# poll read up to SCAN_MAX (20 000) rows of a 905 MB store and redacted and worded every one of them in pure Python (1.9 s
# of CPU on a copy of the live store, 1.7 million regex calls), inside the open read and holding the interpreter against
# the other threads. No lock was ever the cause: a WAL read waits for none and the lines said "in write no". The page now
# keeps the rows it read (and, with each, the redaction and wording of the ones it showed): each poll reads only what is new.
LOG_CACHE_OVERLAP_S = 180       # a poll re-reads this much before the last one: a row the writer's queue delivered late
LOG_CACHE_FULL_S = 600          # every this many seconds the cache is rebuilt from the store (rows pruned or amended)


class LogRowCache:
    """The log rows of the newest live window, kept between polls (single flight: a second poll waits for the first and
    then reads what it read). Only a window that ends now (no ``until``) comes through here.

    ``rows`` newest first, each a ``StoredRow`` (parsed once; its redaction and words are made when it is first shown and
    stay with it): every row of [built_from, through) up to ``scan`` rows. When more came in
    the oldest were dropped (``capped_at`` = the oldest kept time): a window that starts before it is truncated, one that
    starts after it is whole. A window that starts before ``built_from`` rebuilds the cache."""

    def __init__(self, monotonic: Callable[[], float] | None = None) -> None:
        import threading
        import time
        self._lock = threading.Lock()
        self._monotonic = monotonic or time.monotonic
        self.rows: list[StoredRow] | None = None
        self.built_from: datetime | None = None
        self.through: datetime | None = None
        self.capped_at: str | None = None
        self.full_at = 0.0
        self.rebuilds = self.increments = 0

    def read(self, connect: Callable, start: datetime, end: datetime, scan: int) -> tuple[list[StoredRow], bool]:
        with self._lock:
            now = self._monotonic()
            incremental = (self.rows is not None and self.built_from is not None and start >= self.built_from
                           and self.through is not None and end >= self.through and now - self.full_at < LOG_CACHE_FULL_S)
            if incremental:
                since = max(start, self.through - timedelta(seconds=LOG_CACHE_OVERLAP_S))
                with connect() as conn:
                    raw = fetch_raw(conn, since, end, scan + 1)
                incremental = len(raw) <= scan      # a burst larger than the cap: rebuild
            if incremental:
                known = {r["id"] for r in self.rows if (r["at"] or "") >= since.isoformat()}
                fresh = [r for r in rows_of(raw) if r["id"] not in known]
                merged = sorted(fresh + self.rows, key=lambda r: r["at"] or "", reverse=True)
                if len(merged) > scan:
                    merged = merged[:scan]
                    self.capped_at = merged[-1]["at"] or ""
                self.rows, self.through = merged, end
                self.increments += 1
            else:
                with connect() as conn:
                    raw = fetch_raw(conn, start, end, scan + 1)
                self.rows = rows_of(raw[:scan])
                self.capped_at = (self.rows[-1]["at"] or "") if len(raw) > scan and self.rows else None
                self.built_from, self.through, self.full_at = start, end, now
                self.rebuilds += 1
            lo = start.isoformat()
            return [r for r in self.rows if (r["at"] or "") >= lo], bool(self.capped_at) and lo < self.capped_at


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
                    "message": item["title"] or "Watchdog incident", "words": item["title"] or None, "logger": None, "request_id": None,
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


def deploys_reached(state_dir: Path | None) -> list[dict]:
    """T-3873: the deploys that reached the stack, from the watchdog's copy of the deploy record (deploys.json, the one
    reliability_day reads): [{at, target ('all' or a compose service), lane, sha}]. [] when the copy is not there or is
    not readable (every one-service restart then reads as before: on its own)."""
    from ideas.reliability_day import DEPLOYS_FILE, _parse
    if state_dir is None:
        return []
    try:
        rows = json.loads((state_dir / DEPLOYS_FILE).read_text(encoding="utf-8")).get("rows")
    except (OSError, ValueError, AttributeError):
        return []
    out = []
    for row in rows if isinstance(rows, list) else ():
        at = _parse(row.get("at")) if isinstance(row, dict) else None
        if at is not None and row.get("reached"):
            out.append({"at": at, "target": str(row.get("target") or ""), "lane": str(row.get("lane") or ""),
                        "sha": str(row.get("sha") or "")[:9]})
    return out


def deploy_of(name: str, at: datetime, deploys: list[dict]) -> dict | None:
    """T-3873: the deploy a restart of ``name`` seen at ``at`` belongs to: one of this service or of the whole app that
    finished within the day numbers' own window of it (reliability_day DEPLOY_MATCH_BEFORE / _AFTER: the probe interval
    before, a deploy's checks after), the nearest first. None: no deploy explains it."""
    from ideas.reliability_day import DEPLOY_MATCH_AFTER, DEPLOY_MATCH_BEFORE
    near = [d for d in deploys if d["target"] in (name, "all")
            and -DEPLOY_MATCH_BEFORE <= (d["at"] - at).total_seconds() <= DEPLOY_MATCH_AFTER]
    return min(near, key=lambda d: abs((d["at"] - at).total_seconds())) if near else None


def restart_rows(conn, start: datetime, end: datetime, state_dir: Path | None = None) -> list[dict]:
    """Service restarts the 60 s probe reports show (ops_board.restart_events, the one restart rule): INFO when the
    whole stack restarted together (a deploy, the morning start), WARNING when one service restarted on its own.
    T-3873 (Logs sweep 17 Nov 2026: every in-session web / trades deploy read 'restarted on its own', a warning): a
    one-service restart that a deploy of that service explains (the deploy record) is that deploy's restart, INFO."""
    from ideas.ops_board_history import restart_events
    _, events = restart_events(conn, start - timedelta(minutes=3), end)
    deploys = deploys_reached(state_dir)
    out = []
    for event in events:
        at = event.get("at")
        if at is None or not (start <= at < end):
            continue
        names = sorted(PROBE_SERVICE.get(s, s.lower()) for s in event.get("services") or ())
        stack = bool(event.get("stack"))
        for name in names:
            deploy = None if stack else deploy_of(name, at, deploys)
            how = (" with the rest of the stack" if stack else " on its own" if deploy is None
                   else " by a deploy" + (f" ({deploy['lane']})" if deploy["lane"] not in ("", "deploy") else ""))
            out.append({"id": f"restart-{name}-{int(at.timestamp())}", "at": at.isoformat(), "kind": "restart",
                        "service": name, "program": "PROBE", "level": "INFO" if stack or deploy else "WARNING",
                        "event": "service_restarted", "message": f"{name} restarted{how}",
                        "logger": None, "request_id": None,
                        "data": {"with_stack": stack, "restarted": names,
                                 "deploy": ({"at": deploy["at"].isoformat(), "what": deploy["target"],
                                             "lane": deploy["lane"], "build": deploy["sha"]} if deploy else None),
                                 "last_seen_before": event["previous_at"].isoformat() if event.get("previous_at") else None}})
    return out


def row_owner_level(row: dict) -> str:
    """T-3807: the owner level of one row: the one its service stored (shared.observability CentralHandler), else
    mapped from its Python level, event and fields (older rows, incidents, deploys, restarts)."""
    data = row.get("data") if isinstance(row.get("data"), dict) else {}
    stored = str(data.get("owner_level") or "").upper()
    if stored in OWNER_LEVELS:
        return stored
    fields = {"severity": data.get("severity"), **(data.get("fields") if isinstance(data.get("fields"), dict) else {})}
    return owner_level(row.get("level"), event=row.get("event"), fields=fields)


def _matches(row: dict, services: set[str] | None, min_rank: int | None, query: str | None) -> bool:
    if services and row["service"] not in services:
        return False
    if min_rank is not None and _RANK[row["level"]] < min_rank:
        return False
    return not query or _query_hit(row, query)


def _query_hit(row: dict, query: str) -> bool:
    """The search text of a row: its event, message, logger, service, program and data (lower case)."""
    text = " ".join(str(row.get(k) or "") for k in ("event", "message", "logger", "service", "program")).lower()
    return query in text or query in json.dumps(row.get("data"), default=str).lower()


# T-4147: the search runs on the REDACTED row (a secret is never found by its own text), but redacting every row of the
# window is the cost; redaction only replaces text with these markers, so a query free of marker text cannot match a
# redacted row that its raw row did not match, and the raw row is the cheap test that decides which rows to redact.
_MARKER_WORDS = ("redacted", "truncated", "chars")


def _raw_prefilter_ok(query: str) -> bool:
    """True when a raw row that does not hold ``query`` cannot hold it after redaction (the query holds no marker text)."""
    return not (any(c in query for c in "[].") or any(query in word for word in _MARKER_WORDS)
                or query.replace(" ", "").isdigit())


# T-3477 (owner 13 Nov 2026: "i want entire day log to stay so i can check them as and when i am free"): the host
# watchdog copies every container's docker log, line for line, into <MARKETMIND_DAY_LOGS_DIR>/<IST date>/<service>/
# <IST hour>.log (deploy/docker/log_copy.py, redacted when written, kept LOG_COPY_KEEP_DAYS). GET
# /api/ideas/operations/logs/day reads one hour part of one service, newest lines last, a bounded page at a time.
DAY_LINES_DEFAULT, DAY_LINES_MAX = 500, 2000
DAY_SCAN_MAX_BYTES = 4_194_304   # 4 MiB: bytes read per answer at most (a search scans back this far, then pages on)
_CHUNK = 256 * 1024
_DAY_NAME = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_SERVICE_NAME = re.compile(r"^[a-z][a-z0-9-]{0,39}$")
_HOUR_NAME = re.compile(r"^(\d{2})\.log$")


def day_logs_dir() -> Path:
    """The read-only mount of the whole-day copy (compose.yaml ideas: MARKETMIND_DAY_LOGS_DIR)."""
    return Path(os.getenv("MARKETMIND_DAY_LOGS_DIR", "/var/lib/core/day-logs"))


def _tail(path: Path, end: int, limit: int, query: str | None, max_bytes: int) -> tuple[list[str], int]:
    """Up to ``limit`` lines (those holding ``query`` when given) that end at or before byte ``end``, read backwards
    in chunks, at most ``max_bytes``. Returns (lines in file order, byte offset where the page starts; 0 = the start)."""
    found: list[str] = []
    pos, carry, scanned = end, b"", 0
    with path.open("rb") as handle:
        while pos > 0 and len(found) < limit and scanned < max_bytes:
            size = min(_CHUNK, pos)
            pos -= size
            handle.seek(pos)
            block = handle.read(size) + carry
            scanned += size
            parts = block.split(b"\n")
            carry = parts[0] if pos > 0 else b""   # the first piece may be a cut line: kept for the next chunk
            pieces = parts[1:] if pos > 0 else parts
            offsets, at = [], pos + len(carry) + (1 if pos > 0 else 0)
            for piece in pieces:
                offsets.append(at)
                at += len(piece) + 1
            for offset, piece in reversed(list(zip(offsets, pieces))):
                if offset >= end or not piece:
                    continue
                text = piece.decode("utf-8", "replace")
                if query and query not in text.lower():
                    continue
                found.append(text)
                if len(found) >= limit:
                    return list(reversed(found)), offset
    return list(reversed(found)), (pos + len(carry) if pos > 0 else 0)


def day_read(logs_dir: Path, *, day: str | None = None, service: str | None = None, hour: str | None = None,
             before: int | None = None, q: str | None = None, limit: int = DAY_LINES_DEFAULT,
             now: datetime | None = None) -> dict[str, Any]:
    """System > Logs > Whole day: the days, the services of the day, the hours of the service and one page of lines of
    one hour (newest last; ``before`` = the page start the previous answer gave, for older lines). Defaults: the
    newest day, the first service of it, its newest hour. ValueError on a malformed day, service or hour."""
    now = now or datetime.now(timezone.utc)
    limit = max(1, min(int(limit), DAY_LINES_MAX))
    query = (q or "").strip().lower()[:200] or None
    for value, pattern, name in ((day, _DAY_NAME, "day"), (service, _SERVICE_NAME, "service")):
        if value and not pattern.match(value):
            raise ValueError(f"bad {name} {value!r}")
    if hour and not re.fullmatch(r"\d{2}", hour):
        raise ValueError(f"bad hour {hour!r}")
    base = {"generated_at": now.isoformat(), "today": now.astimezone(IST).date().isoformat(), "days": [], "day": None,
            "services": [], "service": None, "hours": [], "hour": None, "lines": [], "before": None, "q": query,
            "limit": limit, "available": logs_dir.is_dir()}
    if not base["available"]:
        return base
    days = sorted((p.name for p in logs_dir.iterdir() if p.is_dir() and _DAY_NAME.match(p.name)), reverse=True)
    base["days"] = days
    day = day or (days[0] if days else None)
    if day not in days:
        return {**base, "day": day}
    folder = logs_dir / day
    services = sorted(p.name for p in folder.iterdir() if p.is_dir() and _SERVICE_NAME.match(p.name))
    service = service or (services[0] if services else None)
    base.update(day=day, services=services)
    if service not in services:
        return {**base, "service": service}
    hours = []
    for part in sorted((folder / service).iterdir()):
        match = _HOUR_NAME.match(part.name)
        if match and part.is_file():
            stat = part.stat()
            hours.append({"hour": match.group(1), "bytes": stat.st_size,
                          "updated_at": datetime.fromtimestamp(stat.st_mtime, timezone.utc).isoformat()})
    hour = hour or (hours[-1]["hour"] if hours else None)
    base.update(service=service, hours=hours, hour=hour)
    part = next((h for h in hours if h["hour"] == hour), None)
    if part is None:
        return base
    end = part["bytes"] if before is None else max(0, min(int(before), part["bytes"]))
    lines, start = _tail(folder / service / f"{hour}.log", end, limit, query, DAY_SCAN_MAX_BYTES)
    return {**base, "lines": [redact_text(line, 4000) for line in lines], "before": start or None}


def read(connect: Callable, state_dir: Path, *, service: str | None = None, level: str | None = None,
         since: str | None = None, until: str | None = None, q: str | None = None, limit: int = DEFAULT_LIMIT,
         now: datetime | None = None, scan: int = SCAN_MAX, cache: LogRowCache | None = None) -> dict[str, Any]:
    """The Logs page's one read (module doc). ``service``: comma-separated compose names; ``level``: the lowest level
    shown: an owner level (T-3807: ALERT = needs you, WARN = warnings and alerts, INFO = everything) or a Python level
    (WARNING = warnings, errors and critical). Every row carries its ``owner_level``. ValueError on a bad window or
    level."""
    now = now or datetime.now(timezone.utc)
    start, end, label = window(since, until, now)
    owner_min = str(level).strip().upper() if level and str(level).strip().upper() in OWNER_LEVELS else None
    min_level = level_name(level) if level and not owner_min else None
    if level and not owner_min and min_level is None:
        raise ValueError(f"unknown level {level!r}")
    services = {s.strip().lower() for s in (service or "").split(",") if s.strip()} or None
    query = (q or "").strip().lower()[:200] or None
    limit = max(1, min(int(limit), MAX_LIMIT))
    if cache is not None and not until:
        stored, truncated = cache.read(connect, start, end, scan)     # read once, new rows only (LogRowCache)
        with connect() as conn:
            extra = restart_rows(conn, start, end, state_dir)
    else:
        with connect() as conn:
            raw = fetch_raw(conn, start, end, scan + 1)
            extra = restart_rows(conn, start, end, state_dir)
        stored, truncated = rows_of(raw[:scan]), len(raw) > scan     # parsed outside the open read
    extra += incident_rows(state_dir, start, end) + deploy_rows(state_dir, start, end)
    extra = [_redacted(r) for r in extra]    # restarts, incidents and deploys are few
    for row in extra:
        row["owner_level"] = row_owner_level(row)    # the level is stored beside the row, never inside redacted text
    rows = stored + extra
    rows.sort(key=lambda r: r["at"] or "", reverse=True)
    # review 17 Nov (S7): one vocabulary on the page: counts and the pinned card by the three owner levels
    counts: dict[str, dict[str, int]] = {name: {} for name in SERVICES}
    for row in rows:
        per = counts.setdefault(row["service"], {})
        per[row["owner_level"]] = per.get(row["owner_level"], 0) + 1
    min_rank = _RANK[min_level] if min_level else None
    prefilter = bool(query) and _raw_prefilter_ok(query)

    def found(row: dict) -> bool:
        """The search runs on the redacted row; the raw row decides first which rows are worth redacting (T-4147)."""
        if not query:
            return True
        if isinstance(row, StoredRow) and prefilter and not _query_hit(row, query):
            return False
        return _query_hit(redacted_row(row), query)
    shown = [r for r in rows if _matches(r, services, min_rank, None) and at_least(r["owner_level"], owner_min) and found(r)]
    alerts = [r for r in rows if r["owner_level"] == "ALERT" and r["kind"] != "incident"
              and _matches(r, services, None, None) and found(r)]
    incidents = [r for r in rows if r["kind"] == "incident" and _matches(r, services, None, None) and found(r)]
    items = [finished_row(r) for r in shown[:limit]]
    alerts_out = [finished_row(r) for r in alerts[:PINNED_MAX]]
    incidents_out = [finished_row(r) for r in incidents[:PINNED_MAX]]
    return {"generated_at": now.isoformat(),
            "window": {"since": start.isoformat(), "until": end.isoformat(), "label": label},
            "filters": {"service": sorted(services) if services else None, "level": owner_min or min_level, "q": query,
                        "limit": limit},
            "items": items, "matched": len(shown),
            "pinned": {"alerts": alerts_out, "alerts_total": len(alerts),
                       "incidents": incidents_out, "incidents_total": len(incidents),
                       # T-3807: the watchdog's incidents that handed over to a human (the rest it dealt with itself)
                       "incidents_need_you": sum(1 for r in incidents if (r.get("data") or {}).get("needs_you"))},
            "counts": counts, "levels": list(OWNER_LEVELS), "services": list(counts),
            "scanned": len(rows), "truncated": truncated,
            "not_collected": list(NOT_COLLECTED)}
