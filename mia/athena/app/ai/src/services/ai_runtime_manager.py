from __future__ import annotations

import os
import re

import httpx

from src.services import hardware

_BASE_URL = os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434").rstrip("/")

_LEGACY_PROFILE_ALIASES = {
    "athena-local-lite": "fast",
    "athena-local-balanced": "balanced",
    "athena-local-deep": "maximum_accuracy",
}

_PROFILE_LABELS = {
    "fast": "Fast",
    "balanced": "Balanced",
    "maximum_accuracy": "Maximum Accuracy",
    "custom": "Custom",
    "auto": "Auto",
}

_PROFILE_DESCRIPTIONS = {
    "fast": "Short-form summaries, lightweight classifications, and quick checks.",
    "balanced": "Everyday analysis that needs stronger reasoning without the heaviest model.",
    "maximum_accuracy": "Deep portfolio reasoning, multi-step analysis, and longer context work.",
    "custom": "Manual override for operator-specified models.",
    "auto": "Task-aware selection that adapts to hardware and installed models.",
}

_TASK_PROFILE_PREFERENCES = {
    "default": "maximum_accuracy",
    "news_summary": "maximum_accuracy",
    "news_consolidate": "maximum_accuracy",
    "news_deep_dive": "maximum_accuracy",
    "news_detail": "maximum_accuracy",
    "holding_analysis": "maximum_accuracy",
    "portfolio_analysis": "maximum_accuracy",
    "finance_allocation_explain": "maximum_accuracy",
    "finance_forecast_explain": "maximum_accuracy",
    "simple_classification": "maximum_accuracy",
}

_PROFILE_MODEL_CANDIDATES = {
    "fast": [
        # "qwen3:8b
        "qwen3:8b",
        "llama3.1:8b-instruct-q8_0",
        "llama3.1:8b",
        "mistral-nemo:12b",
    ],
    "balanced": [
        "qwen3:8b",
        "mistral-nemo:12b",
        "llama3.1:8b-instruct-q8_0",
    ],
    "maximum_accuracy": [
        "qwen3:8b",
        "deepseek-r1:14b",
        "mistral-nemo:12b",
    ],
    "custom": [],
}


def _normalize(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", str(value or "").lower())


def _parse_memory_gb(memory_value: str) -> float | None:
    value = str(memory_value or "").strip().lower()
    match = re.search(r"([0-9]+(?:\.[0-9]+)?)", value)
    if not match:
        return None
    try:
        amount = float(match.group(1))
        if "gib" in value or re.search(r"\bgb\b", value):
            return amount
        if "mib" in value or re.search(r"\bmb\b", value):
            return amount / 1024.0
        return amount
    except ValueError:
        return None


def _detect_vram_gb() -> float | None:
    gpu = hardware.detect_gpu()
    if not gpu.get("available"):
        return None
    details = gpu.get("details", {}) or {}
    return _parse_memory_gb(str(details.get("memory", "")))


def list_installed_models() -> tuple[str, ...]:
    try:
        response = httpx.get(f"{_BASE_URL}/api/tags", timeout=2.0)
        response.raise_for_status()
        models = response.json().get("models", [])
        return tuple(str(model.get("name", "")).strip() for model in models if model.get("name"))
    except Exception:
        return tuple()


def _installed_lookup(installed_models: tuple[str, ...] | None = None) -> set[str]:
    installed = installed_models if installed_models is not None else list_installed_models()
    return {_normalize(model) for model in installed}


def _profile_for_task(task: str | None) -> str:
    key = str(task or "default").strip().lower()
    return _TASK_PROFILE_PREFERENCES.get(key, _TASK_PROFILE_PREFERENCES["default"])


def _profile_for_identifier(identifier: str | None, task: str | None = None) -> str:
    if not identifier:
        return _profile_for_task(task)

    key = str(identifier).strip().lower()
    if key == "auto":
        return _profile_for_task(task)
    if key in _LEGACY_PROFILE_ALIASES:
        return _LEGACY_PROFILE_ALIASES[key]
    if key in _PROFILE_MODEL_CANDIDATES:
        return key
    return "custom"


def _preferred_profile(task: str | None = None) -> str:
    # Accuracy-first policy: stay on task-selected profile (maximum_accuracy for
    # all decision-critical tasks) instead of auto-downgrading to balanced/fast.
    return _profile_for_task(task)


def resolve_model(
    identifier: str | None = None,
    *,
    task: str | None = None,
    profile: str | None = None,
    installed_models: tuple[str, ...] | None = None,
) -> str:
    requested = profile if profile is not None else identifier
    resolved_profile = _profile_for_identifier(requested, task=task)
    if resolved_profile == "custom" and identifier:
        return str(identifier).strip()

    installed = installed_models if installed_models is not None else list_installed_models()
    installed_set = _installed_lookup(installed)
    candidates = _PROFILE_MODEL_CANDIDATES.get(resolved_profile, ())
    for candidate in candidates:
        candidate_norm = _normalize(candidate)
        if candidate_norm in installed_set:
            return candidate

    if identifier and resolved_profile == "custom":
        return str(identifier).strip()

    if candidates:
        return candidates[0]

    return str(identifier or "").strip()


def _recommended_models(installed_models: tuple[str, ...] | None = None) -> dict[str, str]:
    installed = installed_models if installed_models is not None else list_installed_models()
    recommendations = {
        "fast": resolve_model(profile="fast", installed_models=installed),
        "balanced": resolve_model(profile="balanced", installed_models=installed),
        "maximum_accuracy": resolve_model(profile="maximum_accuracy", installed_models=installed),
        "news_summary": resolve_model(task="news_summary", installed_models=installed),
        "news_consolidate": resolve_model(task="news_consolidate", installed_models=installed),
        "news_deep_dive": resolve_model(task="news_deep_dive", installed_models=installed),
        "news_detail": resolve_model(task="news_detail", installed_models=installed),
        "holding_analysis": resolve_model(task="holding_analysis", installed_models=installed),
        "portfolio_analysis": resolve_model(task="portfolio_analysis", installed_models=installed),
        "finance_allocation_explain": resolve_model(task="finance_allocation_explain", installed_models=installed),
        "finance_forecast_explain": resolve_model(task="finance_forecast_explain", installed_models=installed),
        "simple_classification": resolve_model(task="simple_classification", installed_models=installed),
        "default": resolve_model(task="default", installed_models=installed),
    }
    return recommendations


def runtime_report() -> dict:
    installed = list_installed_models()
    gpu = hardware.detect_gpu()
    vram_gb = _detect_vram_gb()
    recommended_profile = _preferred_profile("default")
    recommendations = _recommended_models(installed)
    profiles = [
        {
            "key": profile,
            "label": _PROFILE_LABELS[profile],
            "description": _PROFILE_DESCRIPTIONS[profile],
            "model": recommendations.get(profile, ""),
        }
        for profile in ("fast", "balanced", "maximum_accuracy", "auto", "custom")
    ]

    return {
        "available": bool(installed),
        "baseUrl": _BASE_URL,
        "gpu": gpu,
        "gpuMemoryGb": vram_gb,
        "installedModels": list(installed),
        "recommendedProfile": recommended_profile,
        "profiles": profiles,
        "recommendations": recommendations,
    }


def supported_profile_labels() -> list[str]:
    return [
        "maximum_accuracy",
        "balanced",
        "fast",
    ]
