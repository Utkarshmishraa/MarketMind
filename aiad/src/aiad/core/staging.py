"""Shared fast-then-deeper-reasoning staging for local attempts.

Fast attempts run first. If they fail, later attempts use the model's thinking mode, which needs a
larger context (a reload of the loaded model), so it is only attempted when the resource planner
admits that. Used by the patch-proposal loop and the intelligence runner.
"""
from __future__ import annotations

from typing import Any

from aiad.hardware.detector import HardwareSnapshot
from aiad.hardware.planner import SESSION_CTX, plan
from aiad.models.registry import ModelDefinition

THINK_CTX = SESSION_CTX  # same as every request (user, 8 Oct): no reload for a thinking retry
THINK_MAX_TOKENS = 2500
THINK_TIMEOUT = 900.0  # reasoning tokens are slow when the model is partly on the CPU


def thinking_available(
    models: list[ModelDefinition], model_id: str, snap: HardwareSnapshot
) -> tuple[bool, str | None]:
    """(ok, reason). The reason explains why deeper reasoning was not available."""
    model = next((m for m in models if m.id == model_id), None)
    if model is None:
        return False, "model not found"
    p = plan(snap, model, num_ctx=THINK_CTX, allow_reload=True)
    if p.outcome == "admit":
        return True, None
    return False, "; ".join(p.reasons)


def think_options() -> dict[str, Any]:
    return {
        "think": True, "max_tokens": THINK_MAX_TOKENS, "timeout": THINK_TIMEOUT,
        "runtime_options": {"num_ctx": THINK_CTX},
    }
