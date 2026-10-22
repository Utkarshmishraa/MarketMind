"""Keep the machine's local model ready for the whole market session (user, 5 Oct 2026).

`ai-router warm` loads the model AIAD would pick (resident, configured or chosen from the GPU: `pick_model`) with a
keep-alive that lasts through the session, so CE/PE research questions are answered at once all day;
`ai-router warm --unload` frees the GPU after the close. Timers run both on weekdays (08:55 and 16:00 IST).

Ollama keeps a model for the keep_alive of the *latest* request, so every chat request also uses the session
keep-alive (`session_keep_alive`). Every service runs on need basis (owner, 21 Oct 2026), so it is always bounded and
never -1: inside the market window it is the seconds left until the window end, so the model stays warm all session
and Ollama unloads it by itself at the close (no unload timer needed under Docker); outside the window it is the
short idle keep-alive AIAD_KEEP_ALIVE (installer 30m). AIAD_SESSION_KEEP_ALIVE is no longer read.

Admission (T-221): warm reports the planner's verdict for the chosen model (`admission` in the result, printed
by the CLI and so in the timer's journal). It still loads the model when the plan says "reject", because the
user asked for the session model to be loaded; the result then says so (`admission_override`), so the warm
step and the Overview's admission view never silently disagree.
"""
from __future__ import annotations

import math
import os
import threading
from datetime import datetime, time, timedelta, timezone

import httpx

from aiad.core.local_run import pick_model
from aiad.hardware.detector import snapshot
from aiad.hardware.planner import SESSION_CTX, max_model_weight_for_gguf_probe, plan, should_probe_gguf
from aiad.models.registry import build_registry
from aiad.providers.ollama_discovery import DEFAULT_ENDPOINT, discover
from aiad.providers.ollama_provider import env_num_thread

IST = timezone(timedelta(hours=5, minutes=30))

# Idle keep-alive when AIAD_KEEP_ALIVE is unset or unbounded: the installer's default (scripts/install-suite.sh).
DEFAULT_IDLE_KEEP_ALIVE = "30m"
# Floor for the in-window keep-alive, so a question asked in the last minutes still keeps the model for follow-ups
# instead of unloading right after the answer; 300 s is Ollama's own default keep-alive (5m).
SESSION_MIN_KEEP_ALIVE_S = 300


def _parse_window(raw: str) -> tuple[time, time] | None:
    try:
        start, end = (time.fromisoformat(p.strip()) for p in raw.split("-", 1))
        return start, end
    except ValueError:
        return None


def market_window() -> tuple[time, time] | None:
    """AIAD_MARKET_WINDOW_IST, e.g. "08:55-15:45" (weekdays). Empty disables the session keep-alive."""
    raw = os.environ.get("AIAD_MARKET_WINDOW_IST", "08:55-15:45").strip()
    return _parse_window(raw) if raw else None


def idle_keep_alive() -> str | int:
    """AIAD_KEEP_ALIVE (e.g. "30m", "2h", or seconds) outside the market window. Unset, empty or negative (-1 = stay
    loaded forever) falls back to DEFAULT_IDLE_KEEP_ALIVE, so the model never stays loaded without a bound."""
    raw = os.environ.get("AIAD_KEEP_ALIVE", "").strip()
    if not raw or raw.startswith("-"):
        return DEFAULT_IDLE_KEEP_ALIVE
    try:
        return int(raw)
    except ValueError:
        return raw


# T-1271: MIA owns the market calendar (mia/market_schedule.py). The server's Start AI relay sends today's answer with
# POST /v1/model/warm; AIAD then uses it instead of its own weekday rule, so a Start AI on an NSE holiday keeps the
# model only for the idle keep-alive, not to 15:45. One entry (the latest IST day told); a day MIA has not told AIAD
# about (e.g. the watchdog's `ai-router warm`, which checks the calendar itself) falls back to the weekday rule.
_session_hint: dict[str, bool] = {}
_session_lock = threading.Lock()


def set_session_day(day: str, trading_day: bool | None) -> None:
    """Record MIA's trading-day answer for the IST ``day`` ('YYYY-MM-DD'). None (MIA's calendar does not cover the
    day) counts as not a session: fail closed, the model is kept only for the idle keep-alive."""
    with _session_lock:
        _session_hint.clear()
        _session_hint[day] = trading_day is True


def _session_day(local: datetime) -> bool:
    with _session_lock:
        told = _session_hint.get(local.date().isoformat())
    return told if told is not None else local.weekday() < 5


def session_keep_alive(now: datetime | None = None) -> str | int:
    """Bounded keep-alive, never -1. Inside the market window on a session day (MIA's answer when it sent one, else
    weekdays): the seconds until the window end (at least SESSION_MIN_KEEP_ALIVE_S) as an Ollama duration string,
    e.g. "20700s" at 10:00 for 08:55-15:45; else the idle value."""
    window = market_window()
    if window is None:
        return idle_keep_alive()
    local = (now or datetime.now(timezone.utc)).astimezone(IST)
    if not _session_day(local) or not (window[0] <= local.time() <= window[1]):
        return idle_keep_alive()
    end = datetime.combine(local.date(), window[1], tzinfo=IST)
    remaining = math.ceil((end - local).total_seconds())
    return f"{max(remaining, SESSION_MIN_KEEP_ALIVE_S)}s"


def warm(endpoint: str = DEFAULT_ENDPOINT, unload: bool = False, model: str | None = None,
         transport: httpx.BaseTransport | None = None, now: datetime | None = None) -> dict:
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
