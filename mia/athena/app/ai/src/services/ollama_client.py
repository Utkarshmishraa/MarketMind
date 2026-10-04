"""
Ollama local LLM client.

Calls the Ollama REST API (http://localhost:11434) via httpx.
All calls are synchronous so they can be used directly inside FastAPI
sync route handlers or threaded workers without an event loop.

Graceful offline mode: if Ollama is not running, every call returns an
"offline" fallback dict instead of raising, so the rest of the app keeps
working without commentary.

Quick start:
    # Install Ollama (one-time):
    #   curl -fsSL https://ollama.com/install.sh | sh
    # Pull a model (one-time, ~8-10 GB download):
    #   ollama pull qwen3:8b
    # Ollama starts automatically as a systemd service after install.
"""

from __future__ import annotations

import json
import os
import platform
import shutil
import subprocess
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx

from src.services import hardware
from src.services import ai_runtime_manager

import logging

log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------

_BASE_URL = os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434")
_DEFAULT_MODEL = os.environ.get("OLLAMA_MODEL") or ai_runtime_manager.resolve_model(task="default")
_TIMEOUT = float(os.environ.get("OLLAMA_TIMEOUT_S", "120"))

# Keep the model resident in GPU VRAM between requests (default 30 min).
# _KEEP_ALIVE = os.environ.get("OLLAMA_KEEP_ALIVE", "30m") this is stopping after sometime
_KEEP_ALIVE = os.environ.get("OLLAMA_KEEP_ALIVE", "24h") # to keep it running

# Force every layer onto GPU. 99 = "use as many GPU layers as the model has".
# Override with OLLAMA_NUM_GPU=0 only if you want CPU-only mode.
_NUM_GPU = int(os.environ.get("OLLAMA_NUM_GPU", "90"))

# Context window — larger = more VRAM used but better coherence for long prompts.
# Legion Pro 7 has ≥12 GB VRAM; 8192 tokens uses ~2 GB extra on top of model weights.
_NUM_CTX = int(os.environ.get("OLLAMA_NUM_CTX", "4096"))

# Batch size — higher = better GPU throughput per inference call.
_NUM_BATCH = int(os.environ.get("OLLAMA_NUM_BATCH", "512"))

# Short timeout just for the availability probe
_PROBE_TIMEOUT = 2.0

_TELEMETRY_PATH = Path(__file__).resolve().parents[4] / "data" / "models" / "ollama_last_telemetry.json"
_USAGE_PATH = Path(__file__).resolve().parents[4] / "data" / "models" / "ollama_usage.json"
_USAGE_LOCK = threading.Lock()
_RECENT_USAGE_LIMIT = 200

# ---------------------------------------------------------------------------
# In-process TTL caches — avoid re-probing Ollama on every status request
# ---------------------------------------------------------------------------
_AVAILABILITY_TTL = 20.0   # seconds between live availability probes
_STATUS_TTL       = 20.0   # seconds between /api/ps (gpu_offload_status) probes
_MODELS_TTL       = 30.0   # seconds between /api/tags (model_capabilities) probes

_availability_cache: tuple[bool, float] | None = None   # (result, timestamp)
_offload_cache:      tuple[dict, float] | None = None
_models_cache:       tuple[list, float] | None = None
_cache_lock = threading.Lock()


def _load_last_telemetry() -> dict[str, Any]:
    try:
        if not _TELEMETRY_PATH.exists():
            return {}
        payload = json.loads(_TELEMETRY_PATH.read_text(encoding="utf-8"))
        return payload if isinstance(payload, dict) else {}
    except Exception:
        return {}


def _persist_last_telemetry(payload: dict[str, Any]) -> None:
    try:
        _TELEMETRY_PATH.parent.mkdir(parents=True, exist_ok=True)
        _TELEMETRY_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        # Telemetry persistence must never break core app paths.
        pass


def _fresh_usage_snapshot() -> dict[str, Any]:
    return {
        "updatedAt": None,
        "totals": {
            "requests": 0,
            "errors": 0,
            "promptTokens": 0,
            "completionTokens": 0,
            "totalTokens": 0,
            "durationMs": 0.0,
            "loadMs": 0.0,
            "maxTokensRequested": 0,
        },
        "byTask": {},
        "recent": [],
    }


def _load_usage_snapshot() -> dict[str, Any]:
    try:
        if not _USAGE_PATH.exists():
            return _fresh_usage_snapshot()
        payload = json.loads(_USAGE_PATH.read_text(encoding="utf-8"))
        if not isinstance(payload, dict):
            return _fresh_usage_snapshot()
        base = _fresh_usage_snapshot()
        base.update(payload)
        if not isinstance(base.get("totals"), dict):
            base["totals"] = _fresh_usage_snapshot()["totals"]
        if not isinstance(base.get("byTask"), dict):
            base["byTask"] = {}
        if not isinstance(base.get("recent"), list):
            base["recent"] = []
        return base
    except Exception:
        return _fresh_usage_snapshot()


def _persist_usage_snapshot(payload: dict[str, Any]) -> None:
    try:
        _USAGE_PATH.parent.mkdir(parents=True, exist_ok=True)
        _USAGE_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass


# Telemetry from the most recent generation (timing + GPU load during inference).
_LAST_TELEMETRY: dict[str, Any] = _load_last_telemetry()
_USAGE_SNAPSHOT: dict[str, Any] = _load_usage_snapshot()


def _build_options(temperature: float, max_tokens: int) -> dict[str, Any]:
    return {
        "temperature": temperature,
        "num_predict": max_tokens,
        "num_gpu": _NUM_GPU,
        "num_ctx": _NUM_CTX,
        "num_batch": _NUM_BATCH,
    }


def _record_telemetry(model: str, data: dict, gpu: dict) -> None:
    """Store timing + GPU telemetry from an Ollama /api/generate response."""
    total_ns = data.get("total_duration") or 0
    load_ns = data.get("load_duration") or 0
    eval_count = data.get("eval_count") or 0
    eval_ns = data.get("eval_duration") or 0
    tps = round(eval_count / (eval_ns / 1e9), 1) if eval_ns else 0.0
    global _LAST_TELEMETRY
    _LAST_TELEMETRY = {
        "model": model,
        "at": datetime.now(timezone.utc).isoformat(),
        "durationMs": round(total_ns / 1e6, 1) if total_ns else None,
        "loadMs": round(load_ns / 1e6, 1) if load_ns else None,
        "tokens": eval_count,
        "tokensPerSec": tps,
        "gpu": gpu,
    }
    _persist_last_telemetry(_LAST_TELEMETRY)


def _int_value(raw: Any) -> int:
    try:
        return int(raw or 0)
    except (TypeError, ValueError):
        return 0


def _float_value(raw: Any) -> float:
    try:
        return float(raw or 0.0)
    except (TypeError, ValueError):
        return 0.0


def _record_usage(*, task: str | None, model: str, data: dict, max_tokens_requested: int, success: bool) -> None:
    task_key = str(task or "default").strip() or "default"
    prompt_tokens = _int_value(data.get("prompt_eval_count"))
    completion_tokens = _int_value(data.get("eval_count"))
    total_tokens = prompt_tokens + completion_tokens
    duration_ms = round(_float_value(data.get("total_duration")) / 1e6, 1)
    load_ms = round(_float_value(data.get("load_duration")) / 1e6, 1)
    run = {
        "at": datetime.now(timezone.utc).isoformat(),
        "task": task_key,
        "model": str(model or ""),
        "promptTokens": prompt_tokens,
        "completionTokens": completion_tokens,
        "totalTokens": total_tokens,
        "durationMs": duration_ms,
        "loadMs": load_ms,
        "maxTokensRequested": int(max_tokens_requested or 0),
        "success": bool(success),
    }

    global _USAGE_SNAPSHOT
    with _USAGE_LOCK:
        snapshot = _USAGE_SNAPSHOT if isinstance(_USAGE_SNAPSHOT, dict) else _fresh_usage_snapshot()
        totals = snapshot.setdefault("totals", {})
        totals["requests"] = _int_value(totals.get("requests")) + 1
        totals["errors"] = _int_value(totals.get("errors")) + (0 if success else 1)
        totals["promptTokens"] = _int_value(totals.get("promptTokens")) + prompt_tokens
        totals["completionTokens"] = _int_value(totals.get("completionTokens")) + completion_tokens
        totals["totalTokens"] = _int_value(totals.get("totalTokens")) + total_tokens
        totals["durationMs"] = round(_float_value(totals.get("durationMs")) + duration_ms, 1)
        totals["loadMs"] = round(_float_value(totals.get("loadMs")) + load_ms, 1)
        totals["maxTokensRequested"] = max(_int_value(totals.get("maxTokensRequested")), int(max_tokens_requested or 0))

        by_task = snapshot.setdefault("byTask", {})
        task_totals = by_task.get(task_key)
        if not isinstance(task_totals, dict):
            task_totals = {
                "requests": 0,
                "errors": 0,
                "promptTokens": 0,
                "completionTokens": 0,
                "totalTokens": 0,
                "durationMs": 0.0,
                "loadMs": 0.0,
                "maxTokensRequested": 0,
                "lastModel": "",
                "lastAt": None,
            }
            by_task[task_key] = task_totals
        task_totals["requests"] = _int_value(task_totals.get("requests")) + 1
        task_totals["errors"] = _int_value(task_totals.get("errors")) + (0 if success else 1)
        task_totals["promptTokens"] = _int_value(task_totals.get("promptTokens")) + prompt_tokens
        task_totals["completionTokens"] = _int_value(task_totals.get("completionTokens")) + completion_tokens
        task_totals["totalTokens"] = _int_value(task_totals.get("totalTokens")) + total_tokens
        task_totals["durationMs"] = round(_float_value(task_totals.get("durationMs")) + duration_ms, 1)
        task_totals["loadMs"] = round(_float_value(task_totals.get("loadMs")) + load_ms, 1)
        task_totals["maxTokensRequested"] = max(_int_value(task_totals.get("maxTokensRequested")), int(max_tokens_requested or 0))
        task_totals["lastModel"] = str(model or "")
        task_totals["lastAt"] = run["at"]

        recent = snapshot.setdefault("recent", [])
        recent.append(run)
        if len(recent) > _RECENT_USAGE_LIMIT:
            del recent[:-_RECENT_USAGE_LIMIT]

        snapshot["updatedAt"] = run["at"]
        _USAGE_SNAPSHOT = snapshot
        _persist_usage_snapshot(snapshot)


def last_telemetry() -> dict:
    """Return timing + GPU telemetry captured during the most recent generation."""
    return dict(_LAST_TELEMETRY)


def usage_snapshot() -> dict:
    with _USAGE_LOCK:
        payload = _USAGE_SNAPSHOT if isinstance(_USAGE_SNAPSHOT, dict) else _fresh_usage_snapshot()
        return json.loads(json.dumps(payload))


def model_capabilities() -> list[dict[str, Any]]:
    global _models_cache
    now = time.monotonic()
    with _cache_lock:
        if _models_cache is not None:
            result, ts = _models_cache
            if now - ts < _MODELS_TTL:
                return result

    try:
        r = httpx.get(f"{_BASE_URL}/api/tags", timeout=_PROBE_TIMEOUT)
        r.raise_for_status()
        models = r.json().get("models", [])
        items: list[dict[str, Any]] = []
        for model in models:
            details = model.get("details", {}) if isinstance(model, dict) else {}
            items.append(
                {
                    "name": str(model.get("name", "")),
                    "sizeBytes": _int_value(model.get("size")),
                    "contextLength": _int_value(details.get("context_length")),
                    "parameterSize": str(details.get("parameter_size", "")),
                    "quantization": str(details.get("quantization_level", "")),
                    "families": details.get("families") if isinstance(details.get("families"), list) else [],
                }
            )
    except Exception:
        items = []

    with _cache_lock:
        _models_cache = (items, time.monotonic())
    return items


def _post_generate(body: dict, *, task: str | None = None, max_tokens_requested: int = 0) -> dict:
    """POST to /api/generate, sampling GPU load and recording telemetry.

    Keeps the model resident (keep_alive) so heavy inference stays on the GPU.
    Returns the parsed response dict; raises on transport/HTTP error.
    """
    body.setdefault("keep_alive", _KEEP_ALIVE)
    sampler = hardware.GpuSampler()
    with sampler:
        r = httpx.post(f"{_BASE_URL}/api/generate", json=body, timeout=_TIMEOUT)
        r.raise_for_status()
        data = r.json()
    resolved_model = str(body.get("model", ""))
    _record_telemetry(resolved_model, data, sampler.result())
    _record_usage(
        task=task,
        model=resolved_model,
        data=data,
        max_tokens_requested=max_tokens_requested,
        success=True,
    )
    return data


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def is_available() -> bool:
    """Return True if the Ollama server is reachable.
    
    Also starts Ollama if it's not running (issue #2: keep Ollama up).
    Result is cached for _AVAILABILITY_TTL seconds to avoid blocking every
    status-page request with repeated slow probes.
    """
    global _availability_cache
    now = time.monotonic()
    with _cache_lock:
        if _availability_cache is not None:
            result, ts = _availability_cache
            if now - ts < _AVAILABILITY_TTL:
                return result

    # Cache miss — do the real probe (potentially slow if Ollama is down).
    if _probe_available(timeout=_PROBE_TIMEOUT):
        result = True
    else:
        _start_ollama_if_needed()
        result = False
        for wait_s in (0.3, 0.7, 1.2):
            time.sleep(wait_s)
            if _probe_available(timeout=1.5):
                result = True
                break

    with _cache_lock:
        _availability_cache = (result, time.monotonic())
    return result

def preload_model(model: str | None = None) -> bool:
    """Start Ollama if needed and preload the configured model into memory."""

    chosen_model = model or _DEFAULT_MODEL

    log.info(
        "Ollama preload starting. Model=%s BaseURL=%s",
        chosen_model,
        _BASE_URL,
    )

    # ---------------------------------------------------------------
    # 1. Make sure Ollama server is running
    # ---------------------------------------------------------------
    if not _probe_available(timeout=_PROBE_TIMEOUT):
        log.info("Ollama API unavailable. Starting Ollama server...")

        _start_ollama_if_needed()

        for wait_s in (0.3, 0.7, 1.2, 2.0):
            time.sleep(wait_s)

            if _probe_available(timeout=2.0):
                log.info("Ollama API is now available")
                break

    if not _probe_available(timeout=2.0):
        log.error("Ollama API is still unavailable after startup attempt")
        return False

    # ---------------------------------------------------------------
    # 2. Load the model
    # ---------------------------------------------------------------
    try:
        log.info("Preloading Ollama model: %s", chosen_model)

        response = httpx.post(
            f"{_BASE_URL}/api/generate",
            json={
                "model": chosen_model,
                "prompt": "Reply with OK.",
                "stream": False,
                "keep_alive": _KEEP_ALIVE,
                "options": {
                    "num_gpu": _NUM_GPU,
                    "num_ctx": _NUM_CTX,
                    "num_batch": _NUM_BATCH,
                    "num_predict": 1,
                },
            },
            timeout=_TIMEOUT,
        )

        if response.status_code != 200:
            log.error(
                "Ollama preload failed. HTTP %s: %s",
                response.status_code,
                response.text,
            )
            return False

        data = response.json()

        log.info(
            "Ollama model preloaded successfully: %s "
            "(load_duration=%s ns, total_duration=%s ns)",
            chosen_model,
            data.get("load_duration"),
            data.get("total_duration"),
        )

        return True

    except Exception as exc:
        log.exception(
            "Failed to preload Ollama model %s: %s",
            chosen_model,
            exc,
        )
        return False

      
def _probe_available(timeout: float = _PROBE_TIMEOUT) -> bool:
    try:
        r = httpx.get(f"{_BASE_URL}/api/tags", timeout=timeout)
        return r.status_code == 200
    except Exception:
        return False


def _start_ollama_if_needed() -> None:
    """Start the Ollama server if it is not already running."""
    if _probe_available(timeout=1.0):
        log.info("Ollama server already running at %s", _BASE_URL)
        return

    log.info("Ollama server is not running. Attempting to start it...")

    try:
        candidates: list[list[str]] = []
        system = platform.system()

        if system == "Windows":
            ollama_exe = shutil.which("ollama")

            if ollama_exe:
                candidates.append([ollama_exe, "serve"])
                log.info("Found Ollama executable: %s", ollama_exe)

            local_app = (
                Path(os.environ.get("LOCALAPPDATA", ""))
                / "Programs"
                / "Ollama"
                / "ollama.exe"
            )

            if local_app.exists():
                candidates.append([str(local_app), "serve"])
                log.info("Found Ollama executable: %s", local_app)

        elif system == "Darwin":
            candidates.append(["ollama", "serve"])

        else:
            try:
                subprocess.run(
                    ["systemctl", "start", "ollama"],
                    timeout=3,
                    capture_output=True,
                    check=False,
                )
                log.info("Requested Ollama systemd service start")
            except Exception as exc:
                log.warning("Could not start Ollama systemd service: %s", exc)

            candidates.append(["ollama", "serve"])

        if not candidates:
            log.error(
                "Could not find Ollama executable. "
                "Make sure Ollama is installed and available in PATH."
            )
            return

        for cmd in candidates:
            try:
                log.info("Starting Ollama with command: %s", cmd)

                subprocess.Popen(
                    cmd,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )

                log.info("Ollama process started successfully")
                return

            except OSError as exc:
                log.warning(
                    "Failed to start Ollama using %s: %s",
                    cmd,
                    exc,
                )

    except Exception as exc:
        log.exception("Unexpected error while starting Ollama: %s", exc)

def gpu_offload_status() -> dict:
    """Query /api/ps to check how many model layers are actually on GPU VRAM.

    Returns a dict with keys: model, total_layers, gpu_layers, vram_mb, fully_on_gpu.
    Returns {"available": False} when Ollama is offline or no model is loaded.
    Result is cached for _STATUS_TTL seconds.
    """
    global _offload_cache
    now = time.monotonic()
    with _cache_lock:
        if _offload_cache is not None:
            result, ts = _offload_cache
            if now - ts < _STATUS_TTL:
                return result

    try:
        r = httpx.get(f"{_BASE_URL}/api/ps", timeout=_PROBE_TIMEOUT)
        r.raise_for_status()
        models = r.json().get("models", [])
        if not models:
            data: dict = {"available": True, "loaded": False, "message": "No model currently loaded"}
        else:
            m = models[0]
            size_total = m.get("size", 0)
            size_vram = m.get("size_vram", 0)
            gpu_layers = m.get("details", {}).get("num_gpu", 0)
            data = {
                "available": True,
                "loaded": True,
                "model": m.get("name", ""),
                "totalSizeMb": round(size_total / 1024 / 1024),
                "vramSizeMb": round(size_vram / 1024 / 1024),
                "gpuLayers": gpu_layers,
                "fullyOnGpu": size_vram > 0 and size_vram >= size_total * 0.98,
                "vramPct": round(size_vram / size_total * 100) if size_total else 0,
            }
    except Exception:
        data = {"available": False}

    with _cache_lock:
        _offload_cache = (data, time.monotonic())
    return data


def list_models() -> list[str]:
    """Return names of locally available models."""
    return list(ai_runtime_manager.list_installed_models())


def generate(
    prompt: str,
    *,
    system: str = "",
    model: str | None = None,
    task: str | None = None,
    profile: str | None = None,
    temperature: float = 0.3,
    max_tokens: int = 512,
) -> str:
    """
    Generate a text completion. Returns the assistant text on success.
    Returns an empty string if Ollama is offline or returns an error.
    """
    chosen_model = ai_runtime_manager.resolve_model(
        model or _DEFAULT_MODEL,
        task=task,
        profile=profile,
    )
    body: dict[str, Any] = {
        "model": chosen_model,
        "prompt": prompt,
        "stream": False,
        "options": _build_options(temperature, max_tokens),
    }
    if system:
        body["system"] = system

    try:
        data = _post_generate(body, task=task, max_tokens_requested=max_tokens)
        return data.get("response", "").strip()
    except Exception:
        _record_usage(
            task=task,
            model=chosen_model,
            data={},
            max_tokens_requested=max_tokens,
            success=False,
        )
        return ""


def generate_json(
    prompt: str,
    *,
    system: str = "",
    model: str | None = None,
    task: str | None = None,
    profile: str | None = None,
    temperature: float = 0.1,
    max_tokens: int = 1024,
) -> dict:
    """
    Generate and parse a JSON response. Forces JSON mode if the model
    supports it. Returns {} on failure.
    """
    chosen_model = ai_runtime_manager.resolve_model(
        model or _DEFAULT_MODEL,
        task=task,
        profile=profile,
    )
    body: dict[str, Any] = {
        "model": chosen_model,
        "prompt": prompt,
        "stream": False,
        "format": "json",
        "options": _build_options(temperature, max_tokens),
    }
    if system:
        body["system"] = system

    try:
        data = _post_generate(body, task=task, max_tokens_requested=max_tokens)
    except Exception:
        _record_usage(
            task=task,
            model=chosen_model,
            data={},
            max_tokens_requested=max_tokens,
            success=False,
        )
        return {}
    raw = data.get("response", "").strip()
    try:
        return json.loads(raw)
    except Exception:
        return {}


def summarise_news(items: list[dict], ticker: str = "", *, model: str | None = None, task: str | None = "news_summary", profile: str | None = None) -> str:
    """
    Summarise a list of news items for a ticker or topic.
    Returns AI-generated commentary, or a static summary if offline.
    """
    if not items:
        return ""

    if not is_available():
        return ""

    headlines = "\n".join(
        f"- [{i.get('signal','?')}] {i.get('title','')}" for i in items[:12]
    )
    subject = f"for {ticker} " if ticker else ""
    prompt = (
        f"You are a concise Indian equity analyst. "
        f"Summarise the following {len(items)} news headlines {subject}"
        f"in 2–3 sentences. Note overall sentiment, key risks, and any "
        f"catalysts. Be factual and brief.\n\nHeadlines:\n{headlines}"
    )
    return generate(prompt, model=model, task=task, profile=profile, temperature=0.2, max_tokens=256)


def analyse_holding(symbol: str, summary: dict, *, model: str | None = None, task: str | None = "holding_analysis", profile: str | None = None) -> str:
    """
    Generate AI commentary for a single holding given its TA summary dict.
    Returns commentary string. Falls back to a template if offline.
    """
    if not is_available():
        return ""

    prompt = (
        f"You are a senior technical analyst. Analyse {symbol} based on "
        f"these indicators and give a concise 2-sentence trading commentary "
        f"(entry/exit suggestion, key risk):\n\n"
        f"Trend: {summary.get('trend')}\n"
        f"RSI(14): {summary.get('currentRsi', 0):.1f}\n"
        f"MACD signal: {summary.get('macdSignal', 'N/A')}\n"
        f"Supertrend: {summary.get('supertrendSignal', 'N/A')}\n"
        f"52W range: {summary.get('low52w', 0):.2f} – {summary.get('high52w', 0):.2f}\n"
        f"Current price: {summary.get('lastClose', 0):.2f}"
    )
    return generate(prompt, model=model, task=task, profile=profile, temperature=0.25, max_tokens=200)


def explain_allocation(allocation: dict, *, model: str | None = None, task: str | None = "finance_allocation_explain", profile: str | None = None) -> str:
    """Explain a salary allocation recommendation in plain language."""
    if not is_available():
        return ""

    prompt = (
        "Explain this salary allocation in 3 friendly sentences for a "
        "non-finance person. Focus on why each bucket matters:\n\n"
        + json.dumps(allocation, indent=2)
    )
    return generate(prompt, model=model, task=task, profile=profile, temperature=0.4, max_tokens=300)


def explain_forecast(forecast: dict, *, model: str | None = None, task: str | None = "finance_forecast_explain", profile: str | None = None) -> str:
    """Explain a balance forecast in plain language."""
    if not is_available():
        return ""

    prompt = (
        "Explain this balance forecast in 2–3 sentences. "
        "Highlight whether the user is on track to save and any concerns:\n\n"
        + json.dumps(forecast, indent=2)
    )
    return generate(prompt, model=model, task=task, profile=profile, temperature=0.3, max_tokens=250)
