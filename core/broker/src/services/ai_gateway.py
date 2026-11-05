"""MIA's only door to AI: AIAD's capability API (MarketMind AI platform).

MIA owns no models, GPU management, prompts-to-runtime plumbing or knowledge store. It asks AIAD for a
capability (`text/generate`, `knowledge/*`) and AIAD chooses and runs a local model, validates the answer
and refuses trade instructions. Every function degrades to an empty result when AIAD is unavailable, so
deterministic MIA features never depend on AI.

Configuration (environment):
  AIAD_CLIENT_TOKEN  bearer token of the AIAD service client `mia` (absent = AI features off)
  AIAD_URL           default http://127.0.0.1:8766
"""
from __future__ import annotations

import json
import logging
import os
import threading
import time
from typing import Any
from uuid import uuid4

import httpx

import ai_state
from src.core.swr import SWRCache

log = logging.getLogger(__name__)

_STATUS_TTL = 20.0
STATUS_STALE_SECONDS = 300.0
_WAIT_SECONDS = 90   # T-2451: also sent as the request's time budget, so AIAD answers (or says "timed out") inside it
_lock = threading.Lock()
_usage: dict[str, dict[str, Any]] = {}
_last: dict[str, Any] = {}


def _token() -> str:
    """The AIAD client token (shared.contracts.aiad_client: the one reader, T-795 read-only file)."""
    from shared.contracts.aiad_client import client_token
    return client_token()


def _cfg() -> tuple[str, str]:
    return (os.getenv("AIAD_URL", "http://127.0.0.1:8766").strip().rstrip("/"), _token())


def configured() -> bool:
    return bool(_cfg()[1])


def _headers() -> dict[str, str]:
    return {"Authorization": f"Bearer {_cfg()[1]}"}


def request(method: str, path: str, *, timeout: float = 10.0, **kw) -> httpx.Response:
    """Authenticated call to AIAD's service-client API (raises on transport errors)."""
    base, _ = _cfg()
    return httpx.request(method, f"{base}{path}", headers=_headers(), timeout=timeout, **kw)


def _read_status(_key=None) -> dict:
    data: dict[str, Any] = {"available": False, "configured": configured(), "provider": "local AI"}
    if configured():
        try:
            r = request("GET", "/v1/intelligence/status", timeout=5.0)
            if r.status_code == 200:
                data = {**r.json(), "available": True, "configured": True, "provider": "local AI"}
            else:
                data["error"] = f"AI service HTTP {r.status_code}"
        except httpx.HTTPError as exc:
            data["error"] = ai_state.unreachable_reason(exc)   # T-1195: "AI is off: start it on System" when stopped
            data["off"] = ai_state.is_off(exc)
    return data


# T-1693 (24 Oct: /session/today 0.46-0.55 s): AIAD's status answer takes ~0.4 s and expired every 20 s, so the Session
# checks and /ai/status waited for it on most page views. Within STATUS_STALE_SECONDS the last answer is served at once
# while one background read replaces it (src/core/swr.py).
_status = SWRCache("aiad-status", _read_status, fresh_seconds=_STATUS_TTL, stale_seconds=STATUS_STALE_SECONDS)


def status() -> dict:
    """AIAD capabilities, local models and GPU as AIAD reports them (cached), or {available: False}."""
    return _status.get().value


def _record(task: str, ok: bool, seconds: float, model: str | None, error: str | None) -> None:
    with _lock:
        u = _usage.setdefault(task, {"calls": 0, "ok": 0, "failed": 0, "seconds": 0.0})
        u["calls"] += 1; u["ok" if ok else "failed"] += 1; u["seconds"] = round(u["seconds"] + seconds, 1)
        _last.clear(); _last.update(task=task, ok=ok, seconds=round(seconds, 1), model=model, error=error,
                                    at=time.strftime("%Y-%m-%dT%H:%M:%S"))


def usage_snapshot() -> dict:
    with _lock:
        return {"provider": "local AI", "byTask": json.loads(json.dumps(_usage))}


def last_telemetry() -> dict:
    with _lock:
        return dict(_last)


def _generate(prompt: str, *, system: str, task: str | None, fmt: str, max_tokens: int) -> Any:
    purpose = (task or "general").lower().replace(" ", "_")[:60]
    if not configured():
        return None
    body = {"request_id": f"mia-{purpose}-{uuid4().hex[:12]}", "domain": "text", "task": "generate",
            "context": {"purpose": purpose, "prompt": prompt[:12000], "system": system[:2000], "format": fmt,
                        "max_tokens": max(16, min(int(max_tokens), 1500))},
            "constraints": {"priority": "normal", "budget_seconds": _WAIT_SECONDS}}  # live signal validation is "high"
    started = time.monotonic()
    try:
        r = request("POST", "/v1/intelligence/analyze", params={"wait": _WAIT_SECONDS}, json=body,
                    timeout=_WAIT_SECONDS + 10)
        if r.status_code == 202:
            _record(purpose, False, time.monotonic() - started, None, "TIMEOUT")
            return None
        r.raise_for_status()
        if r.json().get("status") in ("timed_out", "expired"):
            _record(purpose, False, time.monotonic() - started, None, "TIMEOUT")
            return None
        result = r.json().get("result") or {}
        models = [p.get("model_id") for p in result.get("model_path") or [] if p.get("model_id")]
        if result.get("status") != "ok":
            down = ai_state.runtime_down(result)   # T-2883: Ollama stopped is the AI being off, in the same words
            _record(purpose, False, time.monotonic() - started, models[-1] if models else None,
                    ai_state.AI_OFF_TEXT if down else
                    "; ".join(result.get("warnings") or [])[:200] or result.get("status"))
            return _OFF if down else None
        _record(purpose, True, time.monotonic() - started, models[-1] if models else None, None)
        out = result.get("result") or {}
        return out.get("json") if fmt == "json" else out.get("text")
    except (httpx.HTTPError, ValueError) as exc:
        off = isinstance(exc, httpx.HTTPError) and ai_state.is_off(exc)
        _record(purpose, False, time.monotonic() - started, None, ai_state.AI_OFF_TEXT if off else type(exc).__name__)
        log.info("AIAD %s unavailable: %s", purpose, type(exc).__name__)
        return _OFF if off else None


_OFF = object()   # T-1812: the call never connected on an on-demand host - the AI is off, not broken (core/ai_state)


def generate(prompt: str, *, system: str = "", task: str | None = None, max_tokens: int = 512, **_ignored) -> str:
    """Text from AIAD; ai_state.AI_OFF_TEXT when the AI is off (T-1812: every AI panel says so in the same words
    instead of showing nothing); "" when it failed. Model/profile arguments are ignored: AIAD chooses."""
    out = _generate(prompt, system=system, task=task, fmt="text", max_tokens=max_tokens)
    return ai_state.AI_OFF_TEXT if out is _OFF else out or ""


def summarise_news(items: list[dict], ticker: str = "", *, task: str | None = "news_summary", **_ignored) -> str:
    if not items:
        return ""
    headlines = "\n".join(f"- [{i.get('signal', '?')}] {i.get('title', '')}" for i in items[:12])
    subject = f"for {ticker} " if ticker else ""
    prompt = (f"Summarise the following {len(items)} news headlines {subject}in 2-3 sentences for an Indian "
              f"equity analyst. Note overall sentiment, key risks and catalysts. Be factual and brief.\n\n"
              f"Headlines:\n{headlines}")
    return generate(prompt, task=task, max_tokens=256)


def analyse_holding(symbol: str, summary: dict, *, task: str | None = "holding_analysis", **_ignored) -> str:
    def num(key: str) -> float:
        try:
            return float(summary.get(key) or 0)
        except (TypeError, ValueError):
            return 0.0
    prompt = (f"Describe the technical picture of {symbol} in 2 sentences: what the indicators show and the "
              f"main risk to watch.\n\nTrend: {summary.get('trend')}\nRSI(14): {num('currentRsi'):.1f}\n"
              f"MACD signal: {summary.get('macdSignal', 'N/A')}\nSupertrend: {summary.get('supertrendSignal', 'N/A')}\n"
              f"52W range: {num('low52w'):.2f} - {num('high52w'):.2f}\nCurrent price: {num('lastClose'):.2f}")
    return generate(prompt, task=task, max_tokens=200)


def explain_allocation(allocation: dict, *, task: str | None = "finance_allocation_explain", **_ignored) -> str:
    return generate("Explain this salary allocation in 3 friendly sentences for a non-finance person. Focus on "
                    "why each bucket matters:\n\n" + json.dumps(allocation, indent=2, default=str),
                    task=task, max_tokens=300)


def explain_forecast(forecast: dict, *, task: str | None = "finance_forecast_explain", **_ignored) -> str:
    return generate("Explain this balance forecast in 2-3 sentences. Say whether savings are on track and any "
                    "concerns:\n\n" + json.dumps(forecast, indent=2, default=str), task=task, max_tokens=250)
