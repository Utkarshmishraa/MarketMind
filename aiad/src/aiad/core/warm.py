"""Keep the machine's local model ready for the whole market session (user, 5 Oct 2026).

`ai-router warm` loads the model AIAD would pick (resident, configured or chosen from the GPU: `pick_model`) with a
keep-alive that lasts through the session, so CE/PE research questions are answered at once all day;
`ai-router warm --unload` frees the GPU after the close. Timers run both on weekdays (08:55 and 16:00 IST).

Ollama keeps a model for the keep_alive of the *latest* request, so every chat request also uses the session
keep-alive while the market window is open (`session_keep_alive`); outside it, AIAD_KEEP_ALIVE (installer 30m).
"""
from __future__ import annotations

import os
from datetime import datetime, time, timedelta, timezone

import httpx

from aiad.core.local_run import pick_model
from aiad.hardware.detector import snapshot
from aiad.models.registry import build_registry
from aiad.providers.ollama_discovery import DEFAULT_ENDPOINT, discover

IST = timezone(timedelta(hours=5, minutes=30))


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


def session_keep_alive(now: datetime | None = None) -> str | int | None:
    """AIAD_SESSION_KEEP_ALIVE (default -1 = stay loaded) inside the market window on weekdays, else None."""
    window = market_window()
    if window is None:
        return None
    local = (now or datetime.now(timezone.utc)).astimezone(IST)
    if local.weekday() >= 5 or not (window[0] <= local.time() <= window[1]):
        return None
    raw = os.environ.get("AIAD_SESSION_KEEP_ALIVE", "-1").strip()
    try:
        return int(raw)
    except ValueError:
        return raw


def warm(endpoint: str = DEFAULT_ENDPOINT, unload: bool = False, model: str | None = None,
         transport: httpx.BaseTransport | None = None) -> dict:
    disc = discover(endpoint, transport=transport)
    if disc.status != "ok":
        return {"status": "error", "detail": disc.error or f"Ollama {disc.status}"}
    snap = snapshot()
    chosen = pick_model(build_registry(disc), model, snap)
    if chosen is None:
        return {"status": "error", "detail": "no local instruct model installed (pull qwen3:8b or qwen3:14b)"}
    keep = 0 if unload else (os.environ.get("AIAD_SESSION_KEEP_ALIVE", "-1").strip() or "-1")
    try:
        keep = int(keep)
    except ValueError:
        pass
    # An empty generate request loads (or, with keep_alive 0, unloads) the model without producing text.
    with httpx.Client(base_url=endpoint, timeout=300, transport=transport) as client:
        response = client.post("/api/generate", json={"model": chosen.id, "keep_alive": keep})
    if response.status_code >= 400:
        return {"status": "error", "model": chosen.id, "detail": response.text[:300]}
    return {"status": "unloaded" if unload else "loaded", "model": chosen.id, "keep_alive": keep}
