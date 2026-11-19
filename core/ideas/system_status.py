"""T-491 (01 ADR-13, P1-2): one cached platform-health read model, ``GET /api/ideas/system/status``.

The Next.js shell's system strip (and later the watchdog) reads ONE cheap answer instead of fanning out to every
service on each poll. Contract: ``docs/ARCHITECTURE.md`` section 11 (schema ``mm.system_status.v1``).

Rules this module keeps:
  * Computed at most once per ``SYSTEM_STATUS_CACHE_SECONDS`` (default 5, the architecture review's figure); concurrent
    requests share one computation (single flight). While a refresh runs, callers that already have an answer get the
    previous one, marked ``refreshing``.
  * Never blocks the event loop: blocking sources (SQLite, files) run in a worker thread; every source has its own
    timeout; a thread that is still stuck from an earlier refresh is not started again (the source reports why).
  * Fails per source: an exception, a timeout or a malformed answer makes THAT source ``UNAVAILABLE`` with a reason.
    Nothing is ever reported ``OK`` without evidence, and an UNAVAILABLE source keeps the overall state off ``OK``.
  * Every source carries ``observed_at`` (the time of the underlying evidence) and ``age_seconds`` at serve time.
  * Read-only. No broker call, no order, no secret: Kite state is the token's state only; texts are redacted.
"""
from __future__ import annotations

import asyncio
import contextvars
import inspect
import json
import logging
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Awaitable, Callable

from fastapi import APIRouter

from shared.observability.ops_minutes import BUDGET_SERVICES
from shared.observability.redact import redact_text
from shared.contracts.numeric import env_float
from ideas.clock import parse_iso_utc

_log = logging.getLogger("ideas.system_status")

SCHEMA = "mm.system_status.v1"
OK, WARN, FAULT, UNAVAILABLE = "OK", "WARN", "FAULT", "UNAVAILABLE"
STATUSES = (OK, WARN, FAULT, UNAVAILABLE)
from ideas.clock import IST
# Services the platform needs (same set as /health "required"); the others are reported but only warn.
REQUIRED_SERVICES = frozenset({"ORCHESTRATOR", "SERVER", "TRACKER"})
# marketmind-watchdog.timer fires every 60 s (deploy/systemd/marketmind-watchdog.timer, OnUnitActiveSec=60); three
# missed runs mean the watchdog is not running.
WATCHDOG_PERIOD_SECONDS = 60
SourceFn = Callable[[], Any]


def _iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat()


def _clean(text: Any, limit: int = 200) -> str | None:
    return None if text is None else redact_text(str(text), limit)


def unavailable(reason: str) -> dict[str, Any]:
    return {"status": UNAVAILABLE, "observed_at": None, "reason": _clean(reason, 300)}


# T-2042 (live 26 Oct 14:28-15:27: 'System status source timeout: source http_5xx, timeout s 2, ran s 2.0' with no
# 'source late' line after it): a blocking source ran through asyncio.to_thread, i.e. the loop's DEFAULT executor, which
# the Desk's reads share in session. When that pool was busy the read waited in its queue and the 2 s budget ran out
# before it started (ran_s = the budget, never a late line); the read itself takes ~15 ms. The status sources now have
# their own small pool (one thread per blocking source; a source still running is never started twice, see _busy), so
# the budget measures the read, not the Desk's queue.
_STATUS_THREADS = 8
_executor: ThreadPoolExecutor | None = None
_executor_lock = threading.Lock()


def status_executor() -> ThreadPoolExecutor:
    """The system-status sources' own worker threads (created once, on first use)."""
    global _executor
    with _executor_lock:
        if _executor is None:
            _executor = ThreadPoolExecutor(max_workers=_STATUS_THREADS, thread_name_prefix="system-status")
        return _executor


class Source:
    """One named evidence source. ``fn`` returns a dict with at least ``status`` (one of STATUSES) and
    ``observed_at`` (ISO time of the evidence, or None). ``blocking=True`` runs it in a worker thread of the status
    sources' own pool (status_executor, T-2042); an async
    ``fn`` (or ``blocking=False``) runs on the loop and must not block."""

    def __init__(self, name: str, fn: SourceFn, *, blocking: bool = True, timeout: float | None = None,
                 monotonic: Callable[[], float] = time.monotonic):
        self.name, self.fn, self.blocking = name, fn, blocking
        self.timeout = timeout
        self._busy = threading.Event()      # a worker thread from an earlier refresh is still inside fn
        self._monotonic = monotonic
        self._late: float | None = None     # T-1466: the budget a timed-out read missed (its thread is still running)
        self._started: float | None = None

    async def read(self, default_timeout: float) -> dict[str, Any]:
        timeout = self.timeout or default_timeout
        if self.blocking and self._busy.is_set():
            return unavailable(f"the previous read is still running (more than {timeout:g} s); not started again")
        try:
            if self.blocking:
                ctx = contextvars.copy_context()   # as asyncio.to_thread, on the status pool (T-2042)
                work = asyncio.get_running_loop().run_in_executor(status_executor(), ctx.run, self._run_blocking)
                result = await asyncio.wait_for(work, timeout)
            else:
                value = self.fn()
                result = await asyncio.wait_for(value, timeout) if inspect.isawaitable(value) else value
        except (TimeoutError, asyncio.TimeoutError):
            # T-1466: say which source, its budget, how long it has run, and that it is shown UNAVAILABLE until a later
            # refresh; a blocking read keeps running and logs its measured duration when it ends (system_status_source_late)
            running = self.blocking and self._busy.is_set()
            if running:
                self._late = timeout
            ran = (self._monotonic() - self._started) if running and self._started is not None else timeout
            _log.warning("system_status_source_timeout source=%s timeout_s=%g ran_s=%.1f state=%s", self.name, timeout,
                         ran, "UNAVAILABLE until a later refresh; the read is still running and its duration is logged "
                         "when it ends" if running else "UNAVAILABLE until a later refresh; the read had not started "
                         "(it waited for a worker thread)" if self.blocking else "UNAVAILABLE until a later refresh")
            return unavailable(f"did not answer within {timeout:g} s")
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - per-source isolation: any failure is reported, never hidden
            _log.warning("system_status_source_failed source=%s error=%s", self.name, type(exc).__name__)
            return unavailable(f"{type(exc).__name__}: {exc}")
        if not isinstance(result, dict) or result.get("status") not in STATUSES:
            return unavailable("the source returned no valid status")
        return result

    def _run_blocking(self) -> Any:
        self._started = self._monotonic()
        self._busy.set()
        try:
            return self.fn()
        finally:
            late, self._late = self._late, None
            if late is not None:   # T-1466: the measured latency of the read that missed its budget
                _log.warning("system_status_source_late source=%s took_s=%.1f timeout_s=%g", self.name,
                             self._monotonic() - self._started, late)
            self._busy.clear()


class SystemStatus:
    def __init__(self, sources: list[Source], *, ttl: float | None = None, source_timeout: float | None = None,
                 context: Callable[[datetime], dict[str, Any]] | None = None,
                 monotonic: Callable[[], float] = time.monotonic,
                 now: Callable[[], datetime] = lambda: datetime.now(timezone.utc)):
        self.sources = sources
        self.ttl = ttl if ttl is not None else env_float("SYSTEM_STATUS_CACHE_SECONDS", 5.0)
        self.source_timeout = source_timeout or env_float("SYSTEM_STATUS_SOURCE_TIMEOUT_SECONDS", 2.0)
        self.context = context
        self._monotonic, self._now = monotonic, now
        self._lock = asyncio.Lock()
        self._cached: tuple[float, dict[str, Any]] | None = None
        self.computations = 0

    async def get(self) -> dict[str, Any]:
        cached = self._cached
        if cached and self._monotonic() - cached[0] < self.ttl:
            return self._serve(cached, refreshing=False)
        if self._lock.locked() and cached:
            return self._serve(cached, refreshing=True)      # never queue behind a slow refresh
        async with self._lock:
            cached = self._cached
            if cached and self._monotonic() - cached[0] < self.ttl:
                return self._serve(cached, refreshing=False)
            snapshot = await self._compute()
            self._cached = (self._monotonic(), snapshot)
            return self._serve(self._cached, refreshing=False)

    async def _compute(self) -> dict[str, Any]:
        self.computations += 1
        computed_at = self._now()
        results = await asyncio.gather(*(s.read(self.source_timeout) for s in self.sources))
        sources = {s.name: r for s, r in zip(self.sources, results)}
        context: dict[str, Any] = {}
        if self.context:
            try:
                context = self.context(computed_at)
            except Exception as exc:  # noqa: BLE001 - the session label is informative; its failure is shown
                context = {"market_session": None, "market_open": None,
                           "market_session_error": _clean(f"{type(exc).__name__}: {exc}")}
        statuses = [r["status"] for r in sources.values()]
        overall = FAULT if FAULT in statuses else ("DEGRADED" if (WARN in statuses or UNAVAILABLE in statuses)
                                                   else OK)
        alarms = [{"source": name, **alarm} for name, r in sources.items() for alarm in r.get("alarms") or []]
        return {"schema": SCHEMA, "computed_at": _iso(computed_at), "overall": overall, **context,
                "alarms": alarms, "unavailable_sources": [n for n, r in sources.items() if r["status"] == UNAVAILABLE],
                "sources": sources, "read_only": True}

    def _serve(self, cached: tuple[float, dict[str, Any]], *, refreshing: bool) -> dict[str, Any]:
        mark, snapshot = cached
        now = self._now()
        sources = {}
        for name, row in snapshot["sources"].items():
            observed = parse_iso_utc(row.get("observed_at"))
            sources[name] = {**row, "age_seconds": (round(max(0.0, (now - observed).total_seconds()), 1)
                                                    if observed else None)}
        return {**snapshot, "served_at": _iso(now), "cache_ttl_seconds": self.ttl,
                "cache_age_seconds": round(max(0.0, self._monotonic() - mark), 1), "refreshing": refreshing,
                "sources": sources}


# ── sources (each pure enough to test with fakes) ──────────────────────────────────────────────────────────────

def workers_source(supervisor: Any, now: Callable[[], datetime]) -> SourceFn:
    """In-process supervised loops (in memory, read on the loop: no thread may iterate the worker dict)."""
    async def read() -> dict[str, Any]:
        states = supervisor.states()
        rows, required_bad, optional_bad = [], [], []
        for name, s in sorted(states.items()):
            bad = s["state"] in ("failed", "stale")
            if bad:
                (required_bad if s["required"] else optional_bad).append(name)
            rows.append({"name": name, "state": s["state"], "required": s["required"], "restarts": s["restarts"],
                         "seconds_since_heartbeat": s["seconds_since_heartbeat"], "max_silence": s["max_silence"],
                         "last_error": _clean(s["last_error"]), "last_error_at": s["last_error_at"]})
        if not states:
            return {"status": UNAVAILABLE, "observed_at": None, "reason": "no supervised worker is registered yet",
                    "workers": []}
        restarting = [r["name"] for r in rows if r["state"] == "restarting"]
        # P4: a loop that is alive but whose passes keep failing (or stopped completing) is DEGRADED: a warning
        degraded = [{"name": d["name"], "reason": _clean(d.get("reason"))}
                    for d in supervisor.degraded()]
        status = FAULT if required_bad else WARN if (optional_bad or restarting or degraded) else OK
        out = {"status": status, "observed_at": _iso(now()), "workers": rows, "required_failing": required_bad,
               "optional_failing": optional_bad, "restarting": restarting, "degraded": degraded}
        alarms = []
        if required_bad:
            out["reason"] = f"required loop(s) failed or stale: {', '.join(required_bad)}"
            alarms.append({"code": "WORKER_NOT_READY", "message": out["reason"]})
        if degraded:
            message = "degraded: " + "; ".join(f"{d['name']} ({d['reason']})" for d in degraded)
            out.setdefault("reason", message)
            alarms.append({"code": "WORKER_DEGRADED", "message": message})
        if alarms:
            out["alarms"] = alarms
        return out
    return read


def services_source(store: Any, now: Callable[[], datetime]) -> SourceFn:
    """Reachability of every service from the Operations collector's latest 60 s probe report (no new fan-out)."""
    def read() -> dict[str, Any]:
        with store.connect() as conn:
            row = conn.execute("SELECT payload FROM operational_reports ORDER BY captured_at DESC LIMIT 1").fetchone()
        if row is None:
            return unavailable("the Operations probe has not written a report yet")
        report = json.loads(row["payload"])
        captured = parse_iso_utc(report.get("captured_at"))
        if captured is None:
            return unavailable("the latest probe report has no capture time")
        interval = float(report.get("interval_seconds") or 60)
        age = (now() - captured).total_seconds()
        services = [{"service": s.get("service"), "status": s.get("status"), "http_status": s.get("http_status"),
                     "probe_ms": s.get("probe_ms"), "error_type": s.get("error_type")} for s in report.get("services", [])]
        down = [s["service"] for s in services if s["status"] in ("UNAVAILABLE", "DEGRADED")]
        required_down = [s for s in down if s in REQUIRED_SERVICES]
        out = {"observed_at": _iso(captured), "probe_interval_seconds": interval, "services": services,
               "required": sorted(REQUIRED_SERVICES), "down": down}
        if age > 3 * interval:
            return {**out, "status": UNAVAILABLE,
                    "reason": f"the latest probe report is {int(age)} s old (probe every {interval:g} s): not current"}
        if required_down:
            reason = f"required service(s) not answering: {', '.join(required_down)}"
            return {**out, "status": FAULT, "reason": reason,
                    "alarms": [{"code": "SERVICE_DOWN", "message": reason}]}
        if down:
            return {**out, "status": WARN, "reason": f"optional service(s) not answering: {', '.join(down)}"}
        return {**out, "status": OK}
    return read


KITE_STATUS = {"connected": OK, "unverified": WARN, "unconfigured": WARN, "expired": FAULT}


def kite_source(read_state: Callable[[], dict[str, Any]], witness: Callable[[], Awaitable[dict | None]] | None,
                now: Callable[[], datetime]) -> SourceFn:
    """Kite session STATE only (connected / expired / unverified / unconfigured), never a key or token.
    ``read_state`` is blocking (the credential file: unconfigured, else unverified); ``witness`` asks the market-data
    service (the only Kite market-data client, T-2144: this service makes no Kite call of its own) to judge the token."""
    async def read() -> dict[str, Any]:
        kite = await asyncio.to_thread(read_state)
        state, detail, checked = kite.get("state"), kite.get("detail"), kite.get("checked_at")
        judged_by = "orchestrator"
        if state == "unverified" and witness is not None:
            seen = await witness()
            if seen and seen.get("state") in ("VALID", "EXPIRED"):
                state = "connected" if seen["state"] == "VALID" else "expired"
                detail = f"{seen.get('detail') or seen['state']} (checked by the Insight data service)"
                checked, judged_by = _iso(now()), "insight_data"
        status = KITE_STATUS.get(state)
        if status is None:
            return unavailable(f"Kite state could not be determined ({state or 'no state'}): {detail or ''}")
        out = {"status": status, "observed_at": checked, "state": state, "detail": _clean(detail, 300),
               "judged_by": judged_by}
        if state == "expired":
            out["alarms"] = [{"code": "KITE_EXPIRED", "message": "Kite rejected the access token: log in again"}]
        if checked is None:
            out["reason"] = "no Kite call has checked the token yet"
        return out
    return read


def data_source(latest_context: Callable[[], dict | None], freshness_seconds: float,
                trading_active: Callable[[datetime], bool], now: Callable[[], datetime], *,
                fo_trading: Callable[[datetime], bool] | None = None,
                segments: Callable[[datetime], str | None] | None = None) -> SourceFn:
    """T-2144: the age of the market data the Orchestrator records itself: the latest NIFTY context (one per refresh,
    ideas/nifty_context_source.py, from Kite bars through market-data). Stale counts only while the market
    trades (outside it the last session's context is expected and labelled so).
    T-4042: ``trading_active`` is the context's OWN segment (the published index, INDEX: its continuous trading ends at
    15:15 in the CAS era and the context stops with it), never "some instrument trades": through the closing auction
    the frozen index is not late. ``fo_trading`` (F&O in continuous trading) and ``segments`` (the segments' state in
    words, shared.session.segments_text, only while they differ) let the reader judge the F&O feed by its own rule."""
    def read() -> dict[str, Any]:
        at = now()
        active = trading_active(at)
        recorded = parse_iso_utc((latest_context() or {}).get("as_of"))
        age = round((at - recorded).total_seconds(), 1) if recorded else None
        out = {"observed_at": _iso(recorded) if recorded else None, "market_trading": active,
               "nifty_context_age_seconds": age, "budget_seconds": freshness_seconds}
        if fo_trading is not None:
            out["fo_trading"] = bool(fo_trading(at))
        if segments is not None:
            out["segments"] = segments(at)
        if recorded is None:
            return {**out, "status": UNAVAILABLE, "reason": "no NIFTY context has been recorded yet"}
        if active and age > freshness_seconds:
            return {**out, "status": WARN,
                    "reason": f"market is trading and the NIFTY context is older than {freshness_seconds:g} s"}
        if not active:
            return {**out, "status": OK, "reason": "market not trading: the last captured values are expected"}
        return {**out, "status": OK}
    return read


def segment_reads(schedule: Any) -> dict[str, Callable[[datetime], Any]]:
    """T-4042: data_source's session reads, each of the segment it is about, from the one session owner: the NIFTY
    context trades with INDEX, the F&O feed with FO, and the segments' words only while one trades and another not."""
    import shared.session

    def segments(at: datetime) -> str | None:
        return shared.session.segments_text(at, schedule) if shared.session.segments_split(at, schedule) else None
    return {"trading_active": lambda at: schedule.segment_phase(at, "INDEX") == "continuous",
            "fo_trading": lambda at: schedule.segment_phase(at, "FO") == "continuous", "segments": segments}


def _incident_title(report: dict[str, Any]) -> str:
    # T-3807 (live 19 Nov 2026: 'Watchdog incident' with no reason): every part says what the watchdog found; an action with
    # no recorded reason says so in words, and a run whose only finding is not listed below says what it knows
    parts = [f"{a.get('service')}: {a.get('action')}" + (f" ({a['reason']})" if a.get("reason") else " (it recorded no reason)")
             for a in report.get("actions") or []]
    if (report.get("disk") or {}).get("host_facts_incident"):
        parts.append("the host drive facts could not be read")
    if (((report.get("heavy_work") or {}).get("vm") or {}).get("level")) == "low":
        parts.append("the Linux VM has little memory free")
    if (report.get("disk") or {}).get("level") not in (None, "ok"):
        parts.append(f"disk {report['disk'].get('level')} ({report['disk'].get('free_gb')} GB free)")
    if (report.get("storage") or {}).get("state") == "warn":
        parts.append(f"storage forecast warn (covers {report['storage'].get('covers_days')} days)")
    if (report.get("kernel") or {}).get("level") == "warn":
        parts.append("Windows kernel memory warn")
    if str((report.get("ai_warm") or {}).get("result", "")).startswith("load failed"):
        parts.append("AI model load failed")
    return "; ".join(parts) or "watchdog found a problem but recorded no named cause (its report holds the details)"


def incident_reports(path: Path, scan: int = 2000) -> list[dict[str, Any]]:
    """The watchdog incident log's rows (the newest ``scan`` lines), parsed once for every reader (the status strip
    below, the Logs page: ideas.operations_logs, T-3414): ``first_at`` (``at``), ``at`` (``last_at`` or ``at``),
    ``count`` (watchdog runs that saw it), ``title`` (plain, redacted), ``needs_human`` (a handover) and ``report`` (the
    row itself). Unreadable lines are skipped; a missing file is an empty list."""
    if not path.is_file():
        return []
    with open(path, encoding="utf-8", errors="replace") as handle:
        lines = handle.readlines()[-scan:]
    out = []
    for line in lines:
        try:
            report = json.loads(line)
            began = datetime.strptime(report["at"], "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
            when = datetime.strptime(report.get("last_at") or report["at"],
                                     "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
            runs = max(1, int(report.get("count") or 1))
            title = _clean(_incident_title(report))
            human = any(a.get("action") == "handover" for a in report.get("actions") or [])
        except (ValueError, KeyError, TypeError, AttributeError):
            continue
        out.append({"first_at": began, "at": when, "count": runs, "title": title, "needs_human": human,
                    "report": report})
    return out


def incidents_source(path: Path, now: Callable[[], datetime], limit: int = 5, scan: int = 2000) -> SourceFn:
    """T-1282: the Docker watchdog's incident log (deploy/docker/watchdog.py appends one JSON line per run that found
    something: a container report / handover, disk, storage forecast, kernel memory, a failed model load), mounted
    read-only into decisions under MARKETMIND_STATE_DIR. The WSL-era .md folder is retired. "Today" = IST; a
    ``handover`` (restart budget used up) needs a human and raises the alarm. Repeats of one problem count once as
    an incident, but its ``count`` is the number of watchdog runs that saw it: since T-1497 the watchdog rewrites one
    row (``at`` = first seen, ``last_at`` = latest, ``count`` = runs) for an ongoing condition, so rows are summed by
    their own count and placed in the day by ``last_at`` (T-1504)."""
    def read() -> dict[str, Any]:
        if not path.is_file():
            return unavailable(f"{path} is missing: the watchdog has written no incident log on this machine")
        at = now()
        day = at.astimezone(IST).date()
        today, needs_human = {}, 0
        for item in incident_reports(path, scan):
            began, when, runs, title, human = (item["first_at"], item["at"], item["count"], item["title"],
                                               item["needs_human"])
            if when.astimezone(IST).date() != day:
                continue
            needs_human += human
            first = today.get(title)
            today[title] = {"title": title, "needs_human": human or bool(first and first["needs_human"]),
                            "at": _iso(when), "first_at": first["first_at"] if first else _iso(began),
                            "count": (first["count"] if first else 0) + runs}
        latest = sorted(today.values(), key=lambda r: r["at"], reverse=True)[:limit]
        out = {"observed_at": _iso(at), "window": "today (IST)", "count_today": len(today),
               "needs_human_today": needs_human, "latest": latest, "newest_at": latest[0]["at"] if latest else None}
        if needs_human:
            reason = f"{needs_human} incident(s) today need a human (restart budget used up)"
            return {**out, "status": FAULT, "reason": reason,
                    "alarms": [{"code": "INCIDENT_NEEDS_HUMAN", "message": reason}]}
        if today:
            return {**out, "status": WARN, "reason": f"{len(today)} distinct incident(s) today"}
        return {**out, "status": OK}
    return read


def watchdog_source(status_file: Path, now: Callable[[], datetime],
                    stale_seconds: float = 3 * WATCHDOG_PERIOD_SECONDS) -> SourceFn:
    """Age of the watchdog's last check (``status.json``, written every run). Under Docker (T-1276) that is the host
    watchdog's report, deploy/docker/watchdog.py -> local-data/docker/watchdog/status.json, mounted read-only into
    decisions at MARKETMIND_STATE_DIR; on WSL /var/lib/marketmind/status.json. A file that names its own
    ``interval_seconds`` (the Docker watchdog runs every WIN_WATCHDOG_INTERVAL_MINUTES) is stale after three of them."""
    def read() -> dict[str, Any]:
        if not status_file.is_file():
            return unavailable(f"{status_file} is missing: the watchdog has never run on this machine")
        body = json.loads(status_file.read_text(encoding="utf-8"))
        checked = parse_iso_utc(body.get("checked_at"))
        if checked is None:
            return unavailable("the watchdog status file has no checked_at")
        period = body.get("interval_seconds")
        period = float(period) if isinstance(period, (int, float)) and not isinstance(period, bool) and period > 0 \
            else float(WATCHDOG_PERIOD_SECONDS)
        stale_after = max(stale_seconds, 3 * period)
        age = (now() - checked).total_seconds()
        out = {"observed_at": _iso(checked), "age_seconds": round(max(0.0, age), 1), "platform": body.get("platform"),
               "watchdog": body.get("source") or "wsl",
               "required_failing": [s for s in str(body.get("required_failing") or "").split() if s],
               "stale_after_seconds": stale_after,
               # T-1665: the dev memory guard's plain line (free memory, test runs held or not), shown as written
               "memory": body["memory"] if isinstance(body.get("memory"), str) else None,
               # T-3202: Windows RAM and the WSL VM memory ({level ok|high|unknown, line}), the Health memory row
               "machine_memory": body["machine_memory"] if isinstance(body.get("machine_memory"), dict) else None,
               # the Docker watchdog says itself (its flag expires by age); the WSL one: the flag file exists
               "maintenance": body["maintenance"] if isinstance(body.get("maintenance"), bool)
               else (status_file.parent / "maintenance").exists()}
        if age > stale_after:
            reason = f"the watchdog last checked {int(age)} s ago (runs every {int(period)} s)"
            return {**out, "status": FAULT, "reason": reason, "alarms": [{"code": "WATCHDOG_STALE", "message": reason}]}
        if body.get("platform") != "ok":
            return {**out, "status": WARN, "reason": f"watchdog sees the platform {body.get('platform')}"}
        return {**out, "status": OK}
    return read


def http_errors_source(summary: Callable[[], dict], now: Callable[[], datetime]) -> SourceFn:
    """5xx share per service over the last hour, from the Operations collector's http_request records."""
    def read() -> dict[str, Any]:
        body = summary()
        metrics = body.get("request_metrics")
        if not isinstance(metrics, dict):
            return unavailable("the Operations summary has no request metrics")
        services = []
        for name, m in sorted(metrics.items()):
            # requests: sample-weighted (successful GETs are recorded at a fraction, errors always); errors_5xx: server
            # faults only, an expected-state answer (market-data while Kite is logged out) is unavailable_answers
            n = round(float(m.get("requests") if m.get("requests") is not None else m.get("sample_size") or 0))
            errors = int(m.get("errors") or 0)
            services.append({"service": name, "requests": n, "errors_5xx": errors,
                             "unavailable_answers": int(m.get("unavailable") or 0),
                             "rate_5xx": round(errors / n, 4) if n else None})
        total = sum(s["requests"] for s in services)
        errors = sum(s["errors_5xx"] for s in services)
        out = {"observed_at": _iso(now()), "window": body.get("window"), "requests": total, "errors_5xx": errors,
               "rate_5xx": round(errors / total, 4) if total else None, "services": services}
        if total == 0:
            return {**out, "status": UNAVAILABLE, "reason": "no HTTP request was recorded in the window"}
        if errors:
            # T-3046 (live 6 Nov: "5 HTTP 5xx answers" and no way to tell which): the header names the routes, worst first
            routes = sorted(((count, f"{BUDGET_SERVICES.get(name, name.lower())} {route}")
                             for name, m in metrics.items() for route, count in (m.get("failed_routes") or {}).items()),
                            key=lambda row: (-row[0], row[1]))
            named = ", ".join(f"{where} ({count})" for count, where in routes[:3])
            more = f" and {len(routes) - 3} more" if len(routes) > 3 else ""
            return {**out, "status": WARN, "failed_routes": [{"route": where, "errors_5xx": count} for count, where in routes],
                    "reason": f"{errors} HTTP 5xx answer(s) in the window" + (f": {named}{more}" if named else "")}
        return {**out, "status": OK}
    return read


def build_router(system_status: SystemStatus) -> APIRouter:
    router = APIRouter()

    @router.get("/api/ideas/system/status")
    async def get_system_status() -> dict[str, Any]:
        """T-491: cached platform health for the shell strip. Contract: docs/ARCHITECTURE.md section 11."""
        return await system_status.get()

    return router


def wire(*, supervisor: Any, repo: Any, manager: Any, operations: Any, config: Any) -> SystemStatus:
    """Build the production SystemStatus from the Orchestrator's existing objects (called from api.create_app)."""
    from ideas.market_client import INSIGHT_DATA_DEFAULT, ProviderError, kite_token_state
    from ideas.session import MarketSessionEngine

    clock = lambda: datetime.now(timezone.utc)   # noqa: E731
    session_engine = MarketSessionEngine()

    def kite_state() -> dict[str, Any]:
        try:
            key, token = manager.zerodha_credentials()
            has_credentials = bool(key and token)
            del key, token
        except (ProviderError, OSError):
            return {"state": None, "detail": "Kite credential file could not be read", "checked_at": None}
        return kite_token_state(None, has_credentials=has_credentials, now=clock())   # market-data judges it (witness)

    insight_base = getattr(config, "insight_data_url", None) or INSIGHT_DATA_DEFAULT

    async def insight_witness() -> dict | None:
        try:
            response = await manager.client.get(f"{insight_base}/health", timeout=1.5)
            body = response.json() if response.status_code < 400 else None
        except Exception:  # noqa: BLE001 - an absent witness leaves the Orchestrator's own (unverified) judgement
            return None
        return {"state": body.get("kite_token_state"), "detail": body.get("kite_token_detail")} \
            if isinstance(body, dict) else None

    log_dir = Path(os.getenv("SESSION_LOG_DIR", "/var/log/marketmind"))
    state_dir = Path(os.getenv("MARKETMIND_STATE_DIR", "/var/lib/marketmind"))
    sources = [
        Source("workers", workers_source(supervisor, clock), blocking=False),
        Source("services", services_source(operations.store, clock)),
        Source("kite", kite_source(kite_state, insight_witness, clock), blocking=False),
        Source("data", data_source(repo.latest_nifty_context, float(config.freshness_seconds), now=clock,
                                   **segment_reads(session_engine.schedule))),
        Source("incidents", incidents_source(state_dir / "incidents.jsonl", clock)),
        Source("watchdog", watchdog_source(state_dir / "status.json", clock)),
        Source("http_5xx", http_errors_source(lambda: operations.summary(flush=False, stale_ok=True), clock)),   # T-1466: no write; 19 Nov: never waits for the query
    ]

    def context(at: datetime) -> dict[str, Any]:
        return {"market_session": session_engine.current_session(at).value,
                "market_open": session_engine.is_trading_active(at)}

    return SystemStatus(sources, context=context)
