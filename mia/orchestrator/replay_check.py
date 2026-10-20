"""T-1049 (owner 18 Oct: "I still don't see how I can verify this on UI"): run the replay alert check
(replay_lab.alert_check, T-1027) for one recorded day from the Backtest page and show what it found.

The check runs as its own low-priority process (``python -m replay_lab.alert_check``), so a 3-4 minute replay never
holds the Orchestrator's threads or its GIL. It uses temporary databases and the recorded bars only: no live store,
no network, no orders. One run at a time; it refuses inside 08:15-15:45 IST on trading days (heavy work shares the
machine with the live stack). Reports land in ``<reports_dir>/alert_check_ui`` and are read back from there, so the
last result survives a restart. Presentation only: nothing here approves, sizes, sends or places an order.
"""
from __future__ import annotations

import contextlib
import json
import logging
import os
import shutil
import subprocess
import sys
import threading
import time as _time
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

log = logging.getLogger(__name__)   # routed through market_observability by the service setup

IST = timezone(timedelta(hours=5, minutes=30))
FREEZE = (time(8, 15), time(15, 45))
TIMEOUT_S = 900
RAISE = ("FIRED", "REFIRED", "ESCALATED")
FAILING = ("MISSING", "UNEXPECTED", "MISMATCH")
SECONDS_PER_DAY = 211   # measured 18 Oct on the live PC (16 Oct replayed in 211 s); shown as the expected wait
MIA = Path(__file__).resolve().parents[1]


def out_dir() -> Path:
    from replay_lab.paths import reports_dir
    return reports_dir() / "alert_check_ui"


def in_freeze(now: datetime, trading_day: Callable[[date], tuple[bool | None, str]] | None = None) -> bool:
    local = now.astimezone(IST)
    if not FREEZE[0] <= local.time() < FREEZE[1]:
        return False
    if trading_day is None:
        from orchestrator.ideas.ban_gate import trading_day
    answer, _ = trading_day(local.date())
    return answer is not False   # unknown calendar counts as a trading day (fail closed)


_SESSIONS: dict[str, Any] = {}


def recorded_days(limit: int = 30) -> list[str]:
    """The newest recorded sessions the replay can use (cached for 10 minutes; the file is large)."""
    # 20 Oct gate (VM up < 10 min): "at" defaulted to 0, which passes the age test while the monotonic clock is under
    # 600 s, and an empty cache raised KeyError 'days'; only a filled cache is reused
    if "days" in _SESSIONS and _SESSIONS.get("at", 0) > _time.monotonic() - 600:
        return _SESSIONS["days"]
    from replay_lab.alert_check import available_sessions, default_data_root
    try:
        days = sorted(available_sessions(default_data_root()), reverse=True)[:limit]
    except Exception as exc:  # noqa: BLE001 - unreadable data: no days, stated by the caller
        log.warning("replay_check_days_unreadable error=%s", type(exc).__name__)
        days = []
    _SESSIONS.update(at=_time.monotonic(), days=days)
    return days


def compact(report: dict, run: dict | None = None) -> dict:
    """What the card shows: counts, the alert rows (raised, expected or wrong) and the plain-words verdict."""
    res = report.get("result") or {}
    rows = res.get("rows") or []
    v = res.get("verdicts") or {}
    alert_rows = [{"time": r.get("event_time"), "symbol": r.get("symbol"), "event": r.get("event_type"),
                   "verdict": r.get("verdict"), "expected": (r.get("expected") or {}).get("decision"),
                   "expected_tier": (r.get("expected") or {}).get("tier"), "raised": (r.get("actual") or {}).get("decision"),
                   "raised_tier": (r.get("actual") or {}).get("tier"), "rule": (r.get("expected") or {}).get("rule"),
                   "differences": r.get("differences") or []}
                  for r in rows
                  if (r.get("actual") or {}).get("decision") in RAISE
                  or (r.get("expected") or {}).get("decision") in RAISE + ("WITHDRAWN_THIN",)
                  or r.get("verdict") in FAILING]
    checks = res.get("state_checks") or []
    ideas = report.get("ideas") or []
    outcome = {"target": sum(1 for i in ideas if str(i.get("outcome", "")).startswith("TARGET")),
               "stopped": sum(1 for i in ideas if i.get("outcome") in ("STOP_HIT", "TRAILING_STOP_HIT")),
               "open_at_end": sum(1 for i in ideas if i.get("outcome") == "OPEN_AT_END")}
    outcome["other"] = len(ideas) - sum(outcome.values())
    return {"label": report.get("label"), "sessions": report.get("sessions") or [], "generated_at": report.get("generated_at"),
            "ideas": (report.get("produced") or {}).get("ideas"), "queue_rows": report.get("inbox_rows"),
            "raised": sum(1 for r in rows if (r.get("actual") or {}).get("decision") in RAISE),
            "expected": sum(1 for r in rows if (r.get("expected") or {}).get("decision") in RAISE + ("WITHDRAWN_THIN",)),
            "verdicts": v, "failing": int(report.get("failing") or 0),
            "result": "PASS" if not report.get("failing") else "FAIL",
            "state_checks": {"ok": sum(1 for s in checks if s.get("ok")), "total": len(checks)},
            "quiet_rows": len(rows) - len(alert_rows), "rows": alert_rows,
            # T-1054 / T-1055: every replayed idea with its outcome (stop hits and still-open included) and its levels,
            # so the card can list them and open the chart at the moment each fired
            "idea_list": ideas, "outcomes": outcome,
            "elapsed_s": (run or {}).get("elapsed_s")}


class Runner:
    """One background check at a time; state in memory, results on disk."""

    def __init__(self, folder: Callable[[], Path] = out_dir, command: Callable[[str, Path], list[str]] | None = None,
                 clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc)):
        self.folder, self.clock = folder, clock
        self.command = command or (lambda day, out: [sys.executable, "-m", "replay_lab.alert_check", "--sessions", day,
                                                     "--out-dir", str(out), "--work-dir", str(out / f"work-{day}")])
        self.lock = threading.Lock()
        self.running: dict | None = None
        self.last_error: dict | None = None

    def start(self, day: str) -> dict:
        with self.lock:
            if self.running:
                raise HTTPException(409, f"A replay of {self.running['session']} is already running; one at a time.")
            self.running = {"session": day, "started_at": self.clock().isoformat(), "expected_s": SECONDS_PER_DAY}
            self.last_error = None
        threading.Thread(target=self._run, args=(day,), name=f"replay-check-{day}", daemon=True).start()
        return dict(self.running)

    def _run(self, day: str) -> None:
        folder = self.folder()
        started = _time.monotonic()
        error = None
        try:
            folder.mkdir(parents=True, exist_ok=True)
            shutil.rmtree(folder / f"work-{day}", ignore_errors=True)   # a crashed run's leftovers (the check wants fresh files)
            nice = (lambda: os.nice(10)) if hasattr(os, "nice") else None
            env = {**os.environ, "TMPDIR": os.environ.get("TMPDIR") or "/tmp"}
            proc = subprocess.run(self.command(day, folder), cwd=str(MIA), env=env, capture_output=True, text=True,
                                  timeout=TIMEOUT_S, preexec_fn=nice)
            if proc.returncode not in (0, 1):   # 0 PASS, 1 findings; anything else is a failed run
                tail = (proc.stderr or proc.stdout or "").strip().splitlines()[-1:] or [f"exit {proc.returncode}"]
                error = tail[0][:300]
        except subprocess.TimeoutExpired:
            error = f"the replay took longer than {TIMEOUT_S // 60} minutes and was stopped"
        except Exception as exc:  # noqa: BLE001 - the card states it; never a silent empty result
            error = f"the replay could not run ({type(exc).__name__})"
        elapsed = round(_time.monotonic() - started, 1)
        shutil.rmtree(folder / f"work-{day}", ignore_errors=True)   # temporary replay databases: never kept
        if error is None:
            with contextlib.suppress(OSError):
                (folder / f"alert_check_{day}_{day}.run.json").write_text(
                    json.dumps({"session": day, "elapsed_s": elapsed, "finished_at": self.clock().isoformat()}),
                    encoding="utf-8")
        else:
            log.warning("replay_check_failed session=%s error=%s", day, error)
        with self.lock:
            self.running = None
            self.last_error = {"session": day, "message": error, "at": self.clock().isoformat()} if error else None

    def latest(self, day: str | None = None) -> dict | None:
        folder = self.folder()
        if not folder.is_dir():
            return None
        files = [folder / f"alert_check_{day}_{day}.json"] if day else sorted(
            folder.glob("alert_check_*_*[0-9].json"), key=lambda p: p.stat().st_mtime, reverse=True)
        for path in files:
            if not path.is_file():
                continue
            try:
                report = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            run_path = path.with_name(path.stem + ".run.json")
            run = json.loads(run_path.read_text(encoding="utf-8")) if run_path.is_file() else None
            return compact(report, run)
        return None

    def status(self) -> dict:
        with self.lock:
            running = dict(self.running) if self.running else None
            error = dict(self.last_error) if self.last_error else None
        if running:
            running["elapsed_s"] = round((self.clock() - datetime.fromisoformat(running["started_at"])).total_seconds())
        return {"running": running, "error": error, "last": self.latest(), "days": recorded_days(),
                "freeze": in_freeze(self.clock()), "seconds_per_day": SECONDS_PER_DAY,
                "label": "TEST / HISTORICAL REPLAY"}


class StartBody(BaseModel):
    session: str


def build_router(runner: Runner | None = None) -> APIRouter:
    router = APIRouter()
    runner = runner or Runner()

    @router.get("/api/orchestrator/replay/alert-check")
    def alert_check_status():   # sync def: threadpool (file reads)
        return runner.status()

    @router.get("/api/orchestrator/replay/alert-check/{session}")
    def alert_check_result(session: str):
        _day(session)
        found = runner.latest(session)
        if found is None:
            raise HTTPException(404, f"No replay of {session} yet.")
        return found

    @router.post("/api/orchestrator/replay/alert-check", status_code=202)
    def alert_check_start(body: StartBody):
        day = _day(body.session)
        if in_freeze(runner.clock()):
            raise HTTPException(423, "Replays run outside market hours (08:15-15:45 IST on trading days); "
                                     "they share the machine with the live system.")
        if day not in recorded_days():
            raise HTTPException(400, f"{day} is not a recorded day the replay can use.")
        return runner.start(day)

    return router


def _day(value: str) -> str:
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError:
        raise HTTPException(400, "session must be a date like 2026-10-16") from None
