"""Keep the machine's local model ready for the whole market session (user, 5 Oct 2026).

`ai-router warm` loads the model AIAD would pick (resident, configured or chosen from the GPU: `pick_model`) with a
keep-alive that lasts through the session, so CE/PE research questions are answered at once all day;
`ai-router warm --unload` frees the GPU after the close. Timers run both on weekdays (08:55 and 16:00 IST).

Ollama keeps a model for the keep_alive of the *latest* request, so every chat request also uses the session
keep-alive while the market window is open (`session_keep_alive`); outside it, AIAD_KEEP_ALIVE (installer 30m).

Admission (T-221): warm reports the planner's verdict for the chosen model (`admission` in the result, printed
by the CLI and so in the timer's journal). It still loads the model when the plan says "reject", because the
user asked for the session model to be loaded; the result then says so (`admission_override`), so the warm
step and the Overview's admission view never silently disagree.
"""
from __future__ import annotations

import os
from datetime import datetime, time, timedelta, timezone

import httpx

from aiad.core.local_run import pick_model
from aiad.hardware.detector import snapshot
from aiad.hardware.planner import SESSION_CTX, max_model_weight_for_gguf_probe, plan, should_probe_gguf
from aiad.models.registry import build_registry
from aiad.providers.ollama_discovery import DEFAULT_ENDPOINT, discover
from aiad.providers.ollama_provider import env_num_thread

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
    keep = 0 if unload else (os.environ.get("AIAD_SESSION_KEEP_ALIVE", "-1").strip() or "-1")
    try:
        keep = int(keep)
    except ValueError:
        pass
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
