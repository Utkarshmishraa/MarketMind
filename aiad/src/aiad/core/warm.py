"""Keep the machine's local model ready for the whole market session (user, 5 Oct 2026).

`ai-router warm --until HH:MM` loads the model AIAD would pick (resident, configured or chosen from the GPU:
`pick_model`) with a keep-alive that lasts to the end of today's session window, so CE/PE research questions are
answered at once all session; `ai-router warm --unload` frees the GPU. The host watchdog runs the load at its warm
window start on verified session days and passes the window end (G9: the one hold rule, a special session such as
Muhurat included); AIAD has no market clock of its own.

Ollama keeps a model for the keep_alive of the *latest* request, so every chat request also uses the session
keep-alive (`session_keep_alive`). Every service runs on need basis (owner, 21 Oct 2026), so it is always bounded and
never -1: before the told session end it is the seconds left until it, so the model stays warm all session and Ollama
unloads it by itself at the close; on any other day or time it is the short idle keep-alive AIAD_KEEP_ALIVE
(installer 30m). AIAD_SESSION_KEEP_ALIVE and AIAD_MARKET_WINDOW_IST are no longer read.

Admission (T-221): warm reports the planner's verdict for the chosen model (`admission` in the result, printed
by the CLI and so in the timer's journal). It still loads the model when the plan says "reject", because the
user asked for the session model to be loaded; the result then says so (`admission_override`), so the warm
step and the Overview's admission view never silently disagree.
"""
from __future__ import annotations

import json
import math
import os
import threading
from datetime import datetime, time, timedelta, timezone
from pathlib import Path

import httpx

from aiad.core.local_run import pick_model
from aiad.hardware.detector import snapshot
from aiad.hardware.planner import SESSION_CTX, max_model_weight_for_gguf_probe, plan, should_probe_gguf
from aiad.models.registry import build_registry
from aiad.providers.ollama_discovery import DEFAULT_ENDPOINT, discover
from aiad.providers.ollama_provider import env_num_thread

IST = timezone(timedelta(hours=5, minutes=30))

# Idle keep-alive when AIAD_KEEP_ALIVE is unset or unbounded.
DEFAULT_IDLE_KEEP_ALIVE = "30m"
# Floor for the in-window keep-alive, so a question asked in the last minutes still keeps the model for follow-ups
# instead of unloading right after the answer; 300 s is Ollama's own default keep-alive (5m).
SESSION_MIN_KEEP_ALIVE_S = 300


def idle_keep_alive() -> str | int:
    """AIAD_KEEP_ALIVE (e.g. "30m", "2h", or seconds) outside the session. Unset, empty or negative (-1 = stay loaded
    forever) falls back to DEFAULT_IDLE_KEEP_ALIVE, so the model never stays loaded without a bound."""
    raw = os.environ.get("AIAD_KEEP_ALIVE", "").strip()
    if not raw or raw.startswith("-"):
        return DEFAULT_IDLE_KEEP_ALIVE
    try:
        return int(raw)
    except ValueError:
        return raw


# G9 (time-awareness audit, 24 Oct 2026): MIA owns the market calendar (mia/market_schedule.py); AIAD keeps no clock
# rule of its own (the old AIAD_MARKET_WINDOW_IST 08:55-15:45 + weekday rule held the GPU ~6 h on a weekday holiday and,
# not knowing Muhurat Sun 8 Nov 2026, kept only the idle keep-alive there, so the host watchdog reloaded the model every
# 10 minutes). The caller that knows the session tells AIAD the IST day and the end of today's session window:
# the host watchdog with `ai-router warm --until HH:MM` (its warm window from the one hold rule) and the server's Start
# AI relay (POST /v1/model/warm: trading_day false clears it, session_until sets it). One small file in the data dir,
# shared by the CLI process and the API process; a day nobody told AIAD about keeps only the idle keep-alive.
SESSION_FILE = "session-until.json"
_session_lock = threading.Lock()


def _session_path() -> Path:
    from aiad.storage.db import default_data_dir
    return default_data_dir() / SESSION_FILE


def set_session_until(day: str, until: str | None) -> None:
    """Record the end ('HH:MM' IST) of the session window of the IST ``day`` ('YYYY-MM-DD'); None = not a session day
    (the stored end is removed). Written atomically; a read-only data dir leaves the idle keep-alive (fail closed)."""
    path = _session_path()
    with _session_lock:
        try:
            if until is None:
                path.unlink(missing_ok=True)
                return
            time.fromisoformat(until)   # refuses anything that is not a time
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_name(path.name + ".tmp")
            tmp.write_text(json.dumps({"day": day, "until": until}), encoding="utf-8")
            os.replace(tmp, path)
        except OSError:
            pass


def session_end(now: datetime | None = None) -> datetime | None:
    """The end of today's session window as an aware IST datetime, or None (nobody told AIAD about today, the file is
    unreadable, or the end has passed)."""
    local = (now or datetime.now(timezone.utc)).astimezone(IST)
    try:
        body = json.loads(_session_path().read_text(encoding="utf-8"))
        if body.get("day") != local.date().isoformat():
            return None
        end = datetime.combine(local.date(), time.fromisoformat(str(body.get("until"))), tzinfo=IST)
    except (OSError, ValueError, TypeError, AttributeError):
        return None
    return end if local <= end else None


def session_keep_alive(now: datetime | None = None) -> str | int:
    """Bounded keep-alive, never -1. Before today's told session end: the seconds until it (at least
    SESSION_MIN_KEEP_ALIVE_S) as an Ollama duration string, e.g. "20700s" at 10:00 for a 15:45 end; else the idle
    value."""
    local = (now or datetime.now(timezone.utc)).astimezone(IST)
    end = session_end(local)
    if end is None:
        return idle_keep_alive()
    remaining = math.ceil((end - local).total_seconds())
    return f"{max(remaining, SESSION_MIN_KEEP_ALIVE_S)}s"


def warm(endpoint: str = DEFAULT_ENDPOINT, unload: bool = False, model: str | None = None,
         transport: httpx.BaseTransport | None = None, now: datetime | None = None, until: str | None = None) -> dict:
    """Load (or unload) the model. ``until``: the end 'HH:MM' IST of today's session window, told by the caller that
    knows the calendar (the host watchdog); it is stored first, so this load and every later chat keep it to then."""
    if until is not None and not unload:
        set_session_until((now or datetime.now(timezone.utc)).astimezone(IST).date().isoformat(), until)
    snap = snapshot()
    disc = discover(endpoint, transport=transport,
                    include_gguf=not unload and should_probe_gguf(snap),
                    max_model_weight_bytes=max_model_weight_for_gguf_probe(snap))
    if disc.status != "ok":
        return {"status": "error", "detail": disc.error or f"Ollama {disc.status}"}
    chosen = pick_model(build_registry(disc), model, snap)
    if chosen is None:
        return {"status": "error", "detail": "no local instruct model installed (pull qwen3.5:9b or qwen3.5:9b-q8_0)"}
    admission: dict | None = None
    if not unload:
        rp = plan(snap, chosen, num_ctx=SESSION_CTX)
        admission = {"outcome": rp.outcome, "strategy": rp.strategy, "reasons": rp.reasons}
    keep: str | int = 0 if unload else session_keep_alive(now)
    # An empty generate request loads (or, with keep_alive 0, unloads) the model without producing text.
    body: dict = {"model": chosen.id, "keep_alive": keep}
    if not unload:   # same load options as every chat request (context, threads), so they reuse this load
        options: dict = {"num_ctx": SESSION_CTX}
        threads = env_num_thread()
        if threads is not None:
            options["num_thread"] = threads
        body["options"] = options
    with httpx.Client(base_url=endpoint, timeout=300, transport=transport) as client:
        response = client.post("/api/generate", json=body)
    extra: dict = {}
    if admission is not None:
        extra["admission"] = admission
        if admission["outcome"] == "reject":
            extra["admission_override"] = "loaded on request although the planner refused it; watch for slow answers"
    if response.status_code >= 400:
        return {"status": "error", "model": chosen.id, "detail": response.text[:300], **extra}
    return {"status": "unloaded" if unload else "loaded", "model": chosen.id, "keep_alive": keep, **extra}
