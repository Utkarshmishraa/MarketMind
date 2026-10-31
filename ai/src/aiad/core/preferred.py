"""The machine's preferred local model, chosen from the hardware unless configured.

AIAD_PREFERRED_LOCAL_MODEL names a model tag, or is unset / "auto": then the largest installed instruct Qwen
whose estimate (weights + KV cache + overhead, as the planner computes it) fits the best GPU's *total* VRAM
after the VRAM reserve. Total, not free: the preferred model is a property of the machine; whether it can run
right now is still the planner's per-request decision. No model fits fully -> None (callers keep their
existing fallback, e.g. the smallest Qwen planned as hybrid).
"""
from __future__ import annotations

import os

from aiad.hardware.detector import HardwareSnapshot
from aiad.hardware.planner import GIB, SESSION_CTX, Reserves, estimated_need
from aiad.models.registry import ModelDefinition

AUTO = "auto"


def instruct_qwens(models: list[ModelDefinition]) -> list[ModelDefinition]:
    """Local Qwen chat models; base (completion-only) models ignore instructions and are never a default."""
    return [m for m in models if m.local_verified and "qwen" in m.id.lower() and "base" not in m.id.lower()
            and {"text", "coding"} <= set(m.declared_capabilities)]


def auto_model(models: list[ModelDefinition], snap: HardwareSnapshot | None, num_ctx: int = SESSION_CTX,
               reserves: Reserves | None = None) -> ModelDefinition | None:
    if snap is None:
        return None
    res = reserves or Reserves()
    budget = max((g.vram_total or 0) - res.vram_bytes for g in snap.gpus) if snap.gpus else 0
    fits = [m for m in instruct_qwens(models)
            if m.size_bytes and (estimated_need(m, num_ctx) or 0) <= budget]
    # Largest that fits. Local aliases of the same weights (qwen3-fast:latest) differ by a few bytes, so sizes
    # are compared in quarter-GiB steps and the plain tag (qwen3:14b) wins among equals.
    return max(fits, key=lambda m: (round((m.size_bytes or 0) / (GIB / 4)), not m.id.endswith(":latest"),
                                    m.id), default=None)


def configured_model_id() -> str | None:
    """An explicit AIAD_PREFERRED_LOCAL_MODEL tag; None when unset or "auto"."""
    configured = os.environ.get("AIAD_PREFERRED_LOCAL_MODEL", "").strip()
    return configured if configured and configured.lower() != AUTO else None


def preferred_model_id(models: list[ModelDefinition], snap: HardwareSnapshot | None) -> str | None:
    configured = configured_model_id()
    if configured:
        return configured
    chosen = auto_model(models, snap)
    return chosen.id if chosen else None
