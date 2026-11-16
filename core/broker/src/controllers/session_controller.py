"""Session control: the operator's daily actions in one place (pre-open checks, notes, reference screenshots).

Read-only towards trading: this never changes approvals or forwarding and never calls a
broker write API. Notes and screenshots are evidence files under the server's data directory (never inside
the deployed code checkout). Screenshots follow the screenshot-intake skill: hashed, timestamped, and
marked as comparison evidence, not verified executions.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import threading
from datetime import datetime, timezone
from pathlib import Path

import httpx
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from shared.data_dirs import BACKTEST_DATA_DIR   # T-2519: the one list of the data folders
from src.core.swr import Keeper, SWRCache

router = APIRouter()
from shared.session import IST   # T-2838: the one IST constant
MAX_IMAGE_BYTES = 8 * 1024 * 1024
STEPS = ("zerodha_login", "health_check", "mode_check", "recorder_check")
_lock = threading.Lock()


def _today() -> str:
    return datetime.now(IST).date().isoformat()


def _base_dir() -> Path:
    from src.core.settings import get_settings

    return Path(get_settings().data_dir) / "session"


def _day_dir(day: str | None = None) -> Path:
    day = day or _today()
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day):
        raise HTTPException(status_code=422, detail="date must be YYYY-MM-DD")
    path = _base_dir() / day
    path.mkdir(parents=True, exist_ok=True)
    return path


def _read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _append_jsonl(path: Path, row: dict) -> None:
    with _lock, path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(row, ensure_ascii=False) + "\n")


def _orchestrator(path: str) -> dict | None:
    # Docker and the rest of the server use ORCHESTRATOR_URL. Prefer the more
    # specific override when supplied, then follow that shared service URL.
    base = (os.getenv("ORCHESTRATOR_API_BASE_URL") or os.getenv("ORCHESTRATOR_URL") or "http://127.0.0.1:8001").rstrip("/")
    try:
        r = httpx.get(base + path, timeout=4.0)
        return r.json() if r.status_code == 200 else None
    except (httpx.HTTPError, ValueError):
        return None


def _check(name: str, ok: bool | None, detail: str) -> dict:
    return {"name": name, "status": "PASS" if ok else ("UNKNOWN" if ok is None else "FAIL"), "detail": detail}


def _last_record_type(path: Path) -> str | None:
    """The ``type`` of the recorder log's last line (reads only the file's tail)."""
    try:
        with open(path, "rb") as handle:
            handle.seek(0, 2)
            handle.seek(max(0, handle.tell() - 4096))
            tail = handle.read().decode("utf-8", "replace").strip().splitlines()
        return json.loads(tail[-1]).get("type") if tail else None
    except (OSError, ValueError, AttributeError):
        return None


def _recorder_check(now_ist: datetime, recorder_age: float | None, last_type: str | None = None) -> dict:
    """FT-24: the recorder runs only on a trading day, from ms.WATCHED_START to ms.WATCHED_STOP of that day's schedule
    (shared.session anchors: a special session such as Muhurat has its own times). After the stop a stale log is
    expected and is not a failure; on a weekend or holiday no recording is expected; on an unverified day the answer is
    UNKNOWN. T-1103 (live 22 Oct: 'last write 08:50:29' read as FAIL on a quiet morning): the recorder appends a
    HEARTBEAT every 60 s poll, so a heartbeat older than three polls is a FAIL. A log whose last line is not a
    heartbeat comes from a recorder that writes only on new events: a quiet log then proves nothing either way and
    reads UNKNOWN, never FAIL."""
    from src.services import market_state_service as ms

    trading, start, stop = ms.watched_window(now_ist)
    if trading is None:
        return _check("Session recorder", None, "Trading day not verified (no NSE holiday list for it): recorder not judged")
    if trading is False:
        return _check("Session recorder", True, "No session today (weekend or exchange holiday): no recording expected")
    if start is None or stop is None:
        return _check("Session recorder", None, "No session schedule row for today: recorder not judged")
    after_stop = now_ist.time().replace(tzinfo=None) >= stop
    if recorder_age is None:
        return _check("Session recorder", None, f"No recording for today yet (starts {start:%H:%M} IST)")
    if after_stop:
        return _check("Session recorder", True, f"Stopped as scheduled at {stop:%H:%M} IST (last write {int(recorder_age)} s ago)")
    if last_type == "HEARTBEAT":
        return _check("Session recorder", recorder_age < 180, f"Last poll {int(recorder_age)} s ago (one poll a minute)")
    if recorder_age < 600:
        return _check("Session recorder", True, f"Last write {int(recorder_age)} s ago")
    return _check("Session recorder", None, f"No new event for {int(recorder_age // 60)} min: this recorder writes only on "
                                            "new events, so a quiet log does not show whether it is running")


CACHE_SECONDS = 15.0
STALE_SECONDS = 120.0


def _read_inputs(_key=None) -> dict:
    """T-451 (02 FT-51, 03 V14): the slow reads (Kite status, Orchestrator health, AIAD) run concurrently, so the
    page waits for the slowest one rather than their sum. T-2122: the Orchestrator status read fed only the deleted
    trading-mode check."""
    from concurrent.futures import ThreadPoolExecutor

    from src.controllers import news_controller
    from src.services import ai_gateway

    jobs = {"kite": news_controller.kite_auth_service.get_status,
            "health": lambda: _orchestrator("/health") or {},
            "aiad": ai_gateway.status}
    with ThreadPoolExecutor(max_workers=len(jobs), thread_name_prefix="session-today") as pool:
        futures = {name: pool.submit(fn) for name, fn in jobs.items()}
        return {name: future.result() for name, future in futures.items()}


def _stale_seconds() -> float:
    """How old a measured answer may be served at once (one background read replaces it). T-2298 / T-2420 (perf probe
    29-30 Oct: the first /session/today of every half-hourly probe 0.45-1.19 s at 06:44, 16:08, 18:09 IST, every later
    read 20-120 ms): outside the watched hours nobody reads for longer than STALE_SECONDS, so every read after a quiet
    spell waited for the Kite profile check, the Orchestrator health and AIAD status again. Outside them the last
    measured answer is served whatever its age, labelled ``checked_at``; inside them STALE_SECONDS still applies
    (the one rule: market_state_service.stale_limit)."""
    from src.services import market_state_service as ms

    return ms.stale_limit(STALE_SECONDS)()


# T-1693 (24 Oct: /session/today 0.46-0.55 s on most Dashboard views): the inputs were reused for CACHE_SECONDS only, so
# a view after a quiet spell waited for the slowest input. Within the stale window (_stale_seconds) they are served at
# once while one background read replaces them; the page's ``checked_at`` is when they were measured (src/core/swr.py).
_inputs = SWRCache("session-today", _read_inputs, fresh_seconds=CACHE_SECONDS, stale_seconds=_stale_seconds)


# T-3257 (in-app timing 8 Nov 13:59 IST, the Muhurat session: /session/today 554 ms against 500 ms for 17 min): inside the
# watched hours the inputs are served stale for STALE_SECONDS only, and on a quiet session (Muhurat, a Sunday) the header's
# reads came back after longer than that, so each waited for the ideas health, the AI status and the Kite profile check
# again. A keeper now re-measures them, inside the watched hours only and only while a page read them in the last
# KEEP_READ_WITHIN_SECONDS, once they are KEEP_SECONDS old, ahead of the reads. Kite: get_status's profile check keeps its
# own cache (kite_auth_service, at most one check per its TTL), so the keeper never adds a Kite call beyond that rate.
KEEP_SECONDS = 90.0                 # under STALE_SECONDS: a kept answer is never past the in-session stale window
KEEP_READ_WITHIN_SECONDS = 1800.0   # nobody read the Session checks for 30 min: the keeper leaves them alone
KEEPER_TICK_SECONDS = 15.0


def _watched_now() -> bool:
    from src.services import market_state_service as ms

    return ms.watched(ms.ist_now())


KEEPER = Keeper("session-today", _inputs, KEEP_SECONDS, KEEP_READ_WITHIN_SECONDS, KEEPER_TICK_SECONDS, active=_watched_now)


def warm_inputs() -> bool:
    """T-2738 (live 2 Nov 21:33: /session/today 684 ms against 500 ms): after a start nothing was held, so the first read
    waited for the Kite profile check, the ideas health and the AIAD status together. The service start measures them
    once in the background (the app's lifespan), so that read is served at once."""
    return _inputs.warm()


def _session_inputs():
    """The inputs entry (``value`` and ``measured_at``). Confirmations, notes and the recorder file are cheap and
    stay read on every call."""
    KEEPER.note()
    return _inputs.get()


@router.get("/session/today")
def session_today() -> dict:
    """Everything the operator must confirm before and during the session. ``checked_at`` is when the service checks
    were measured (at most STALE_SECONDS ago, fresh within CACHE_SECONDS); the recorder is read on every call."""
    day = _today()
    folder = _day_dir(day)
    measured = _session_inputs()
    inputs = measured.value
    kite, health, aiad = (inputs[k] for k in ("kite", "health", "aiad"))
    recorder = BACKTEST_DATA_DIR / "live_sessions" / day / "session_log.jsonl"
    recorder_age = (datetime.now(timezone.utc).timestamp() - recorder.stat().st_mtime) if recorder.exists() else None
    recorder_last = _last_record_type(recorder) if recorder_age is not None else None
    services = {k: v for k, v in health.items() if k in {"platform", "orchestrator", "server", "insight", "tracker"}}
    checks = [
        _check("Zerodha session", bool(kite.get("tokenValid")),
               "Valid for today" if kite.get("tokenValid") else ("Expired: log in again" if kite.get("hasAccessToken") else "Not logged in")),
        _check("Services", bool(services) and all(v == "healthy" for v in services.values()) if services else None,
               ", ".join(f"{k} {v}" for k, v in services.items()) or "ideas service health unavailable"),
        _check("AI analysis (local)", bool(aiad.get("available")), "Available" if aiad.get("available") else aiad.get("error") or "Unavailable (market features unaffected)"),
        _recorder_check(datetime.now(IST), recorder_age, recorder_last),
    ]
    confirmations = {row["step"]: row for row in _read_jsonl(folder / "confirmations.jsonl")}
    return {"date": day, "checked_at": measured.measured_at.astimezone(IST).isoformat(), "checks": checks,
            "confirmations": confirmations, "notes": len(_read_jsonl(folder / "notes.jsonl")),
            "screenshots": len(_read_jsonl(folder / "screenshots.jsonl")),
            "read_only": "This page never changes approvals. Decision support only: MarketMind never places orders."}


class Confirmation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    step: str = Field(pattern="^(" + "|".join(STEPS) + ")$")
    note: str = Field(default="", max_length=500)


@router.post("/session/confirm")
def session_confirm(body: Confirmation) -> dict:
    row = {"step": body.step, "confirmed_at": datetime.now(IST).isoformat(), "note": body.note}
    _append_jsonl(_day_dir() / "confirmations.jsonl", row)
    return row


class Note(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1, max_length=2000)
    observed_at: str | None = Field(default=None, max_length=40)
    category: str = Field(default="observation", pattern="^(observation|price|alert|ai|system|other)$")


@router.post("/session/notes")
def session_note(body: Note) -> dict:
    row = {"recorded_at": datetime.now(IST).isoformat(), "observed_at": body.observed_at or datetime.now(IST).isoformat(),
           "category": body.category, "text": body.text.strip()}
    _append_jsonl(_day_dir() / "notes.jsonl", row)
    return row


@router.get("/session/notes")
def session_notes(date: str | None = None) -> dict:
    return {"date": date or _today(), "items": _read_jsonl(_day_dir(date) / "notes.jsonl")}


class Screenshot(BaseModel):
    model_config = ConfigDict(extra="forbid")
    image_base64: str = Field(min_length=100, max_length=12_000_000)
    filename: str = Field(default="screenshot.png", max_length=120)
    received_at: str = Field(min_length=10, max_length=40)
    source: str = Field(default="LIQUIDE", pattern="^[A-Z0-9_]{2,30}$")
    symbol: str = Field(default="", max_length=40)
    note: str = Field(default="", max_length=1000)


@router.post("/session/screenshots")
def session_screenshot(body: Screenshot) -> dict:
    try:
        raw = base64.b64decode(body.image_base64.split(",", 1)[-1], validate=True)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="image is not valid base64") from exc
    if len(raw) > MAX_IMAGE_BYTES:
        raise HTTPException(status_code=413, detail="image larger than 8 MB")
    ext = ".png" if raw.startswith(b"\x89PNG") else ".jpg" if raw.startswith(b"\xff\xd8") else None
    if ext is None:
        raise HTTPException(status_code=422, detail="only PNG or JPEG screenshots")
    try:
        received = datetime.fromisoformat(body.received_at.replace("Z", "+00:00"))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="received_at must be an ISO time") from exc
    digest = hashlib.sha256(raw).hexdigest()
    folder = _day_dir(received.astimezone(IST).date().isoformat() if received.tzinfo else None)
    target = folder / f"{body.source.lower()}-{digest[:16]}{ext}"
    duplicate = target.exists()
    if not duplicate:
        target.write_bytes(raw)
    row = {"file": target.name, "sha256": digest, "sha256_prefix": digest[:8], "source": body.source,
           "symbol": body.symbol.strip().upper(), "received_at": body.received_at, "recorded_at": datetime.now(IST).isoformat(),
           "capture_uncertainty": received.tzinfo is None, "duplicate": duplicate, "note": body.note,
           "evidence_kind": "REFERENCE_SCREENSHOT_NOT_A_VERIFIED_EXECUTION"}
    _append_jsonl(folder / "screenshots.jsonl", row)
    return row


@router.get("/session/screenshots")
def session_screenshots(date: str | None = None) -> dict:
    return {"date": date or _today(), "items": _read_jsonl(_day_dir(date) / "screenshots.jsonl")}
