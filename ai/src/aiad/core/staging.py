"""Shared fast-then-deeper-reasoning staging for local attempts.

Fast attempts run first. If they fail, later attempts use the model's thinking mode, which needs a
larger context (a reload of the loaded model), so it is only attempted when the resource planner
admits that. Used by the patch-proposal loop and the intelligence runner.
"""
from __future__ import annotations

from math import ceil
from typing import Any

from aiad.hardware.detector import HardwareSnapshot
from aiad.hardware.planner import SESSION_CTX, plan
from aiad.models.registry import ModelDefinition

THINK_CTX = SESSION_CTX  # same as every request (user, 8 Oct): no reload for a thinking retry
# T-2179 (live 22-28 Oct, core's ai_validations, qwen3:8b): explanations' deeper-reasoning attempts that passed used
# about 500-2,000 output tokens, and 8 ended "Output was truncated at 2500 tokens": the thinking text used up the old
# 2,500 budget before the JSON. What the model allows is the one session context (SESSION_CTX, 8,192 tokens, prompt
# and output together; Ollama's num_ctx); those prompts were about 700-800 tokens each. The ceiling leaves 2,048
# tokens of the context for the prompt, and think_budget lowers it for a longer prompt so prompt + output always fit.
# Time: the live think attempts ran at about 70 tokens/s (3,127 tokens in 44 s), so 6,144 tokens take about 90 s,
# inside THINK_TIMEOUT and core's 600 s wait for an explanation.
THINK_MAX_TOKENS = 6144
CHARS_PER_TOKEN = 3.0      # conservative: the live explain prompts read as about 4 characters per token
THINK_REPAIR_TOKENS = 512  # room for the repair notes a retry adds to the prompt
THINK_MIN_TOKENS = 256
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


def think_budget(prompt_chars: int) -> int:
    """Output tokens for a deeper-reasoning attempt on a prompt of this size: the ceiling, or less when prompt, repair
    notes and output would not fit the session context together."""
    room = SESSION_CTX - ceil(max(0, prompt_chars) / CHARS_PER_TOKEN) - THINK_REPAIR_TOKENS
    return max(THINK_MIN_TOKENS, min(THINK_MAX_TOKENS, room))


def think_options(prompt_chars: int) -> dict[str, Any]:
    return {
        "think": True, "max_tokens": think_budget(prompt_chars), "timeout": THINK_TIMEOUT,
        "runtime_options": {"num_ctx": THINK_CTX},
    }
