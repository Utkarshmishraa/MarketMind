from __future__ import annotations

import os
import platform
import shutil
import subprocess
import threading
from typing import List

import httpx


# ---------------------------------------------------------------------------
# Athena Hardware-Aware AI Runtime Configuration
# ---------------------------------------------------------------------------
#
# This module is imported BEFORE ollama_client.py resolves its default model.
# Therefore we can detect the machine here and configure:
#
#   OLLAMA_MODEL
#   OLLAMA_NUM_CTX
#   OLLAMA_NUM_GPU
#   OLLAMA_NUM_BATCH
#
# without requiring changes to ollama_client.py or ai_runtime_manager.py.
#
# Hardware policy:
#
#   ~6 GB VRAM  -> qwen3:8b
#   ~8 GB VRAM  -> qwen3:8b
#   ~10+ GB     -> qwen3:14b
#   CPU         -> qwen3:8b
#
# The model selection is also checked against locally installed Ollama
# models so Athena never intentionally selects a model that isn't installed.
# ---------------------------------------------------------------------------


def _safe_run(cmd: List[str]) -> str:
    try:
        completed = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=2,
            check=False,
        )
        return (completed.stdout or completed.stderr or "").strip()
    except Exception:
        return ""


# ---------------------------------------------------------------------------
# GPU Detection
# ---------------------------------------------------------------------------

def detect_gpu() -> dict:
    """
    Detect the primary NVIDIA GPU.

    Returns:
        {
            "available": bool,
            "backend": "cuda" | "cpu",
            "details": {
                "gpu": "...",
                "memory": "...",
                "memoryGb": float,
                "driver": "..."
            }
        }
    """

    if not shutil.which("nvidia-smi"):
        return {
            "available": False,
            "backend": "cpu",
            "details": {
                "reason": "nvidia-smi not found",
            },
        }

    out = _safe_run(
        [
            "nvidia-smi",
            "--query-gpu=name,memory.total,driver_version",
            "--format=csv,noheader",
        ]
    )

    if not out:
        return {
            "available": False,
            "backend": "cpu",
            "details": {
                "reason": "nvidia-smi returned no GPU information",
            },
        }

    first = out.splitlines()[0]
    parts = [p.strip() for p in first.split(",")]

    gpu_name = parts[0] if len(parts) > 0 else "nvidia"
    memory = parts[1] if len(parts) > 1 else "unknown"
    driver = parts[2] if len(parts) > 2 else "unknown"

    memory_gb = _parse_memory_gb(memory)

    return {
        "available": True,
        "backend": "cuda",
        "details": {
            "gpu": gpu_name,
            "memory": memory,
            "memoryGb": memory_gb,
            "driver": driver,
        },
    }


def _parse_memory_gb(memory_value: str) -> float | None:
    """
    Convert nvidia-smi memory values such as:

        6144 MiB
        12288 MiB
        8 GiB
        12 GB

    into GB.
    """

    value = str(memory_value or "").strip().lower()

    if not value:
        return None

    import re

    match = re.search(r"([0-9]+(?:\.[0-9]+)?)", value)

    if not match:
        return None

    try:
        amount = float(match.group(1))

        if "mib" in value or "mb" in value:
            return amount / 1024.0

        if "gib" in value or "gb" in value:
            return amount

        return amount

    except ValueError:
        return None


def _detect_vram_gb() -> float | None:
    gpu = detect_gpu()

    if not gpu.get("available"):
        return None

    details = gpu.get("details", {}) or {}

    memory_gb = details.get("memoryGb")

    if memory_gb is not None:
        try:
            return float(memory_gb)
        except (TypeError, ValueError):
            pass

    return _parse_memory_gb(str(details.get("memory", "")))


# ---------------------------------------------------------------------------
# Ollama Installed Model Detection
# ---------------------------------------------------------------------------

def _ollama_base_url() -> str:
    return os.environ.get(
        "OLLAMA_BASE_URL",
        "http://localhost:11434",
    ).rstrip("/")


def _installed_ollama_models() -> set[str]:
    """
    Query Ollama for locally installed models.

    This is deliberately best-effort. If Ollama is not running yet,
    we return an empty set and the hardware policy will still choose
    a sensible model.
    """

    try:
        response = httpx.get(
            f"{_ollama_base_url()}/api/tags",
            timeout=1.5,
        )

        response.raise_for_status()

        models = response.json().get("models", [])

        return {
            str(model.get("name", "")).strip().lower()
            for model in models
            if model.get("name")
        }

    except Exception:
        return set()


# ---------------------------------------------------------------------------
# Hardware-Aware Model Policy
# ---------------------------------------------------------------------------

def recommend_model(
    gpu_name: str | None,
    vram_gb: float | None,
    installed_models: set[str] | None = None,
) -> dict:
    """
    Select the best Athena model for the current hardware.

    Current policy:

        < 10 GB VRAM
            qwen3:8b

        >= 10 GB VRAM
            qwen3:14b

    The threshold intentionally leaves some safety margin for a 12 GB GPU.
    """

    gpu_name = str(gpu_name or "").strip()
    installed = installed_models if installed_models is not None else set()

    # ---------------------------------------------------------------
    # No GPU
    # ---------------------------------------------------------------

    if vram_gb is None or vram_gb <= 0:
        preferred_model = "qwen3:8b"

        return {
            "model": preferred_model,
            "profile": "fast",
            "reason": "No NVIDIA GPU detected; using compatible 8B model.",
            "vramGb": None,
            "gpu": gpu_name or "CPU",
            "context": 4096,
            "batch": 256,
        }

    # ---------------------------------------------------------------
    # 10+ GB VRAM
    # ---------------------------------------------------------------

    if vram_gb >= 10:
        preferred_model = "qwen3:14b"

        # If 14B is installed, use it.
        if preferred_model.lower() in installed:
            return {
                "model": preferred_model,
                "profile": "maximum_accuracy",
                "reason": (
                    f"{gpu_name} detected with approximately "
                    f"{vram_gb:.1f} GB VRAM; using 14B model."
                ),
                "vramGb": vram_gb,
                "gpu": gpu_name,
                "context": 8192,
                "batch": 512,
            }

        # Otherwise safely fall back.
        return {
            "model": "qwen3:8b",
            "profile": "balanced",
            "reason": (
                f"{gpu_name} has approximately {vram_gb:.1f} GB VRAM, "
                "but qwen3:14b is not installed; falling back to qwen3:8b."
            ),
            "vramGb": vram_gb,
            "gpu": gpu_name,
            "context": 4096,
            "batch": 512,
        }

    # ---------------------------------------------------------------
    # 8–10 GB VRAM
    # ---------------------------------------------------------------

    if vram_gb >= 8:
        return {
            "model": "qwen3:8b",
            "profile": "balanced",
            "reason": (
                f"{gpu_name} detected with approximately "
                f"{vram_gb:.1f} GB VRAM; using 8B model for stability."
            ),
            "vramGb": vram_gb,
            "gpu": gpu_name,
            "context": 4096,
            "batch": 512,
        }

    # ---------------------------------------------------------------
    # <8 GB VRAM
    # ---------------------------------------------------------------

    return {
        "model": "qwen3:8b",
        "profile": "fast",
        "reason": (
            f"{gpu_name} detected with approximately "
            f"{vram_gb:.1f} GB VRAM; using 8B model."
        ),
        "vramGb": vram_gb,
        "gpu": gpu_name,
        "context": 4096,
        "batch": 256,
    }


def configure_ai_runtime() -> dict:
    """
    Detect hardware and configure the Ollama runtime environment.

    This runs when hardware.py is imported.

    Existing environment variables are respected when explicitly supplied,
    EXCEPT the automatic model selection is allowed to establish the
    hardware-aware default.

    Returns the selected runtime configuration.
    """

    gpu = detect_gpu()

    gpu_details = gpu.get("details", {}) or {}

    gpu_name = str(
        gpu_details.get("gpu", "")
    ).strip()

    vram_gb = _detect_vram_gb()

    installed_models = _installed_ollama_models()

    recommendation = recommend_model(
        gpu_name=gpu_name,
        vram_gb=vram_gb,
        installed_models=installed_models,
    )

    selected_model = recommendation["model"]
    selected_context = recommendation["context"]
    selected_batch = recommendation["batch"]

    # ---------------------------------------------------------------
    # Configure Ollama environment
    # ---------------------------------------------------------------

    #
    # Important:
    #
    # ollama_client.py imports this module BEFORE it evaluates:
    #
    #   _DEFAULT_MODEL = os.environ.get("OLLAMA_MODEL") or ...
    #
    # Therefore setting OLLAMA_MODEL here makes the rest of Athena
    # automatically use the hardware-selected model.
    #

    if not os.environ.get("OLLAMA_MODEL"):
        os.environ["OLLAMA_MODEL"] = selected_model

    if not os.environ.get("OLLAMA_NUM_CTX"):
        os.environ["OLLAMA_NUM_CTX"] = str(selected_context)

    if not os.environ.get("OLLAMA_NUM_GPU"):
        os.environ["OLLAMA_NUM_GPU"] = "99"

    if not os.environ.get("OLLAMA_NUM_BATCH"):
        os.environ["OLLAMA_NUM_BATCH"] = str(selected_batch)

    actual_model = os.environ.get(
        "OLLAMA_MODEL",
        selected_model,
    )

    return {
        "gpu": gpu,
        "vramGb": vram_gb,
        "installedModels": sorted(installed_models),
        "recommendedModel": selected_model,
        "selectedModel": actual_model,
        "recommendedProfile": recommendation["profile"],
        "context": int(
            os.environ.get(
                "OLLAMA_NUM_CTX",
                selected_context,
            )
        ),
        "batch": int(
            os.environ.get(
                "OLLAMA_NUM_BATCH",
                selected_batch,
            )
        ),
        "numGpuLayers": int(
            os.environ.get(
                "OLLAMA_NUM_GPU",
                "99",
            )
        ),
        "reason": recommendation["reason"],
    }


# ---------------------------------------------------------------------------
# Run Hardware Detection Before Ollama Client Resolves Its Model
# ---------------------------------------------------------------------------

AI_RUNTIME = configure_ai_runtime()


# ---------------------------------------------------------------------------
# NPU Detection
# ---------------------------------------------------------------------------

def detect_npu() -> dict:
    npu_hint = os.getenv(
        "ATHENA_NPU_ENABLED",
        "",
    ).strip().lower()

    if npu_hint in {"1", "true", "yes", "on"}:
        return {
            "available": True,
            "backend": os.getenv(
                "ATHENA_NPU_BACKEND",
                "directml",
            ),
            "details": {
                "mode": "env-enabled",
            },
        }

    vendor = platform.platform().lower()

    if "intel" in vendor or "windows" in vendor:
        return {
            "available": False,
            "backend": "unknown",
            "details": {
                "reason": (
                    "NPU runtime not configured; "
                    "set ATHENA_NPU_ENABLED=1 when available"
                ),
            },
        }

    return {
        "available": False,
        "backend": "unknown",
        "details": {
            "reason": "NPU not detected",
        },
    }


# ---------------------------------------------------------------------------
# Athena Capabilities
# ---------------------------------------------------------------------------

def get_capabilities() -> dict:
    gpu = detect_gpu()
    npu = detect_npu()

    return {
        "service": "athena-ai",
        "gpu": gpu,
        "npu": npu,
        "recommendedExecution": (
            "gpu"
            if gpu.get("available")
            else "cpu"
        ),
        "aiRuntime": {
            "model": AI_RUNTIME.get("selectedModel"),
            "recommendedModel": AI_RUNTIME.get("recommendedModel"),
            "profile": AI_RUNTIME.get("recommendedProfile"),
            "vramGb": AI_RUNTIME.get("vramGb"),
            "context": AI_RUNTIME.get("context"),
            "batch": AI_RUNTIME.get("batch"),
            "numGpuLayers": AI_RUNTIME.get("numGpuLayers"),
            "reason": AI_RUNTIME.get("reason"),
        },
    }


# ---------------------------------------------------------------------------
# Live GPU Utilization
# ---------------------------------------------------------------------------

def gpu_utilization() -> dict:
    """
    Return a live GPU utilization snapshot via nvidia-smi.

    Keys:
        available
        utilizationPct
        memoryUsedMb
        memoryTotalMb
        memoryPct
        temperatureC
    """

    if not shutil.which("nvidia-smi"):
        return {
            "available": False,
        }

    out = _safe_run(
        [
            "nvidia-smi",
            "--query-gpu=utilization.gpu,memory.used,memory.total,temperature.gpu",
            "--format=csv,noheader,nounits",
        ]
    )

    if not out:
        return {
            "available": False,
        }

    parts = [
        p.strip()
        for p in out.splitlines()[0].split(",")
    ]

    try:
        util = float(parts[0])
        used = float(parts[1])
        total = float(parts[2])
        temp = (
            float(parts[3])
            if len(parts) > 3 and parts[3]
            else 0.0
        )

    except (ValueError, IndexError):
        return {
            "available": False,
        }

    return {
        "available": True,
        "utilizationPct": util,
        "memoryUsedMb": used,
        "memoryTotalMb": total,
        "memoryPct": (
            round(used / total * 100, 1)
            if total
            else 0.0
        ),
        "temperatureC": temp,
    }


# ---------------------------------------------------------------------------
# GPU Sampler
# ---------------------------------------------------------------------------

class GpuSampler:
    """
    Poll GPU utilization in a background thread and report
    peak/average over the inference window.

    No-op gracefully when no NVIDIA GPU is present.
    """

    def __init__(self, interval: float = 0.2):
        self._interval = interval
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._samples: List[dict] = []

    def __enter__(self) -> "GpuSampler":
        if shutil.which("nvidia-smi"):
            self._thread = threading.Thread(
                target=self._run,
                daemon=True,
            )
            self._thread.start()

        return self

    def _run(self) -> None:
        while not self._stop.is_set():
            snap = gpu_utilization()

            if snap.get("available"):
                self._samples.append(snap)

            self._stop.wait(self._interval)

    def __exit__(self, *_exc) -> None:
        self._stop.set()

        if self._thread is not None:
            self._thread.join(timeout=1.0)

    def result(self) -> dict:
        if not self._samples:
            return {
                "available": False,
                "samples": 0,
            }

        utils = [
            s["utilizationPct"]
            for s in self._samples
        ]

        mems = [
            s["memoryUsedMb"]
            for s in self._samples
        ]

        return {
            "available": True,
            "samples": len(self._samples),
            "peakUtilizationPct": max(utils),
            "avgUtilizationPct": round(
                sum(utils) / len(utils),
                1,
            ),
            "peakMemoryUsedMb": max(mems),
            "memoryTotalMb": self._samples[-1]["memoryTotalMb"],
        }