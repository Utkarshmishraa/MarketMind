"""The one local model the AI uses when no caller names one (T-3646).

AI_PREFERRED_LOCAL_MODEL names the model tag; unset means DEFAULT_LOCAL_MODEL. There is no automatic choice:
the old "largest installed Qwen" pick let any new tag in the Ollama store (for example an experimental
qwen3-8b-mm-lora:experimental) take over live reads. A missing named model fails closed with MODEL_NOT_AVAILABLE;
nothing falls back to a different model.
"""
from __future__ import annotations

import os

DEFAULT_LOCAL_MODEL = "qwen3:8b"   # the production champion tag (aiad.intelligence.pullback_prompts)
MODEL_NOT_AVAILABLE = "model not available"
OFF = "off"   # AI_PREFERRED_LOCAL_MODEL=off (owner 10 Dec 2026): no local model writes text; news search keeps its small one
OFF_REASON = "the local AI model is switched off"


def configured_model_id() -> str:
    """The configured local model tag: AI_PREFERRED_LOCAL_MODEL, else DEFAULT_LOCAL_MODEL."""
    return os.environ.get("AI_PREFERRED_LOCAL_MODEL", "").strip() or DEFAULT_LOCAL_MODEL


def not_available_reason(model_id: str) -> str:
    if model_id == OFF:
        return OFF_REASON
    return f"{MODEL_NOT_AVAILABLE}: {model_id} is not installed (the AI uses only its configured model)"
