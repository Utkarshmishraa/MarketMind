from __future__ import annotations

from fastapi import APIRouter, Query

from src.services import ai_runtime_manager

router = APIRouter()


def _facade():
    from src.controllers import news_controller

    return news_controller


@router.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/health/live")
def liveness() -> dict:
    return _facade().get_liveness_status()


@router.get("/health/ready")
def readiness() -> dict:
    return _facade().get_readiness_status()


@router.get("/capabilities")
def capabilities() -> dict:
    return _facade().get_capabilities()


@router.get("/sources")
def sources(refresh: bool = Query(default=False)) -> dict:
    from src.services import market_feed

    state = market_feed.refresh_cache(force=refresh)
    report = ai_runtime_manager.runtime_report()
    runtime_models = list(report.get("installedModels", []) or [])
    profile_models = [
        "maximum_accuracy",
        "balanced",
        "fast",
    ]
    supported_models = list(dict.fromkeys(profile_models + runtime_models))
    return {
        "sources": state["source_stats"],
        "errors": state["fetch_errors"],
        "fetchedAt": state["fetched_at"],
        "dedupeMode": state["dedupe_mode"],
        "supportedModels": supported_models,
    }


@router.get("/ai/metrics")
def ai_metrics() -> dict:
    from src.services.market_feed import get_metrics

    return get_metrics()


@router.get("/ai/llm-status")
def llm_status() -> dict:
    facade = _facade()
    available = facade.ollama_client.is_available()
    report = ai_runtime_manager.runtime_report()
    caps = facade.get_capabilities()
    gpu = caps.get("gpu", {})
    offload = facade.ollama_client.gpu_offload_status() if available else {"available": False}
    last = facade.ollama_client.last_telemetry()
    if not last and offload.get("loaded"):
        last = {
            "model": offload.get("model", ""),
            "at": None,
            "durationMs": None,
            "loadMs": None,
            "tokens": None,
            "tokensPerSec": None,
            "gpu": {
                "peakUtilizationPct": None,
                "avgUtilizationPct": None,
                "peakMemoryUsedMb": offload.get("vramSizeMb"),
                "memoryTotalMb": offload.get("totalSizeMb"),
            },
            "inferenceRecorded": False,
        }
    installed_models = report.get("installedModels", [])
    return {
        "available": available,
        "baseUrl": facade.ollama_client._BASE_URL,
        "defaultModel": report.get("recommendations", {}).get("default", facade.ollama_client._DEFAULT_MODEL),
        "recommendedProfile": report.get("recommendedProfile", "maximum_accuracy"),
        "configuredLayers": facade.ollama_client._NUM_GPU,
        "configuredCtx": facade.ollama_client._NUM_CTX,
        "configuredBatch": facade.ollama_client._NUM_BATCH,
        "installedModels": installed_models,
        "models": installed_models,
        "profiles": report.get("profiles", []),
        "recommendations": report.get("recommendations", {}),
        "execution": caps.get("recommendedExecution", "cpu"),
        "gpu": gpu,
        "npu": caps.get("npu", {}),
        "gpuOffload": offload,
        "lastInference": last,
        "hint": (
            "Run: ollama serve   then:  ollama pull qwen3:b"
            if not available else
            ("WARNING: model not fully on GPU — check VRAM" if not offload.get("fullyOnGpu") and offload.get("loaded") else "Ready · all layers on GPU")
        ),
    }


@router.get("/ai/gpu-stats")
def gpu_stats() -> dict:
    facade = _facade()
    available = facade.ollama_client.is_available()
    offload = facade.ollama_client.gpu_offload_status() if available else {"available": False}
    live = facade.gpu_utilization()
    last = facade.ollama_client.last_telemetry()
    if not last and offload.get("loaded"):
        last = {
            "model": offload.get("model", ""),
            "at": None,
            "durationMs": None,
            "loadMs": None,
            "tokens": None,
            "tokensPerSec": None,
            "gpu": {
                "peakUtilizationPct": None,
                "avgUtilizationPct": None,
                "peakMemoryUsedMb": offload.get("vramSizeMb"),
                "memoryTotalMb": offload.get("totalSizeMb"),
            },
            "inferenceRecorded": False,
        }
    if last and isinstance(last.get("gpu"), dict):
        gpu = dict(last.get("gpu") or {})
        if gpu.get("peakMemoryUsedMb") is None and live.get("available"):
            gpu["peakMemoryUsedMb"] = live.get("memoryUsedMb")
        if gpu.get("memoryTotalMb") is None:
            if live.get("available"):
                gpu["memoryTotalMb"] = live.get("memoryTotalMb")
            elif offload.get("loaded"):
                gpu["memoryTotalMb"] = offload.get("totalSizeMb")
        if gpu.get("peakUtilizationPct") is None and live.get("available"):
            gpu["peakUtilizationPct"] = live.get("utilizationPct")
        last["gpu"] = gpu
    return {
        "live": live,
        "lastInference": last,
    }


@router.get("/ai/usage")
def ai_usage() -> dict:
    facade = _facade()
    usage = facade.ollama_client.usage_snapshot()
    tasks = usage.get("byTask", {}) if isinstance(usage.get("byTask"), dict) else {}
    by_task = [
        {
            "task": task,
            **(stats if isinstance(stats, dict) else {}),
        }
        for task, stats in tasks.items()
    ]
    by_task.sort(key=lambda row: float(row.get("totalTokens") or 0), reverse=True)
    totals = usage.get("totals", {}) if isinstance(usage.get("totals"), dict) else {}
    model_inventory = facade.ollama_client.model_capabilities()
    try:
        from src.services.market_feed import get_metrics as get_market_metrics

        market_metrics = get_market_metrics()
    except Exception:
        market_metrics = {}
    return {
        "updatedAt": usage.get("updatedAt"),
        "totals": totals,
        "byTask": by_task,
        "recent": usage.get("recent", []),
        "modelInventory": model_inventory,
        "configured": {
            "model": ai_runtime_manager.resolve_model(task="default"),
            "maxContextTokens": facade.ollama_client._NUM_CTX,
            "maxOutputTokensDefault": max(256, min(facade.ollama_client._NUM_CTX // 2, 4096)),
            "numGpuLayers": facade.ollama_client._NUM_GPU,
            "batch": facade.ollama_client._NUM_BATCH,
        },
        "ingestion": {
            "scheduler": (market_metrics.get("scheduler") if isinstance(market_metrics, dict) else {}) or {},
            "news": (market_metrics.get("cache") if isinstance(market_metrics, dict) else {}) or {},
            "rag": (market_metrics.get("rag") if isinstance(market_metrics, dict) else {}) or {},
        },
        "deterministicTokenUsage": {
            "alerts": 0,
            "tickers": 0,
            "newsIngestion": 0,
            "holdingsValuation": 0,
            "portfolioMetrics": 0,
            "backtesting": 0,
            "riskMath": 0,
            "analysisSummary": "Only workflows routed through ollama_client.generate/generate_json consume LLM tokens. Deterministic workflows remain 0 by design.",
        },
    }
