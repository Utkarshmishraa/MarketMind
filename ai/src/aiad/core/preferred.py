"""The one local model the AI uses when no caller names one (T-3646).

AIAD_PREFERRED_LOCAL_MODEL names the model tag; unset means DEFAULT_LOCAL_MODEL. There is no automatic choice:
the old "largest installed Qwen" pick let any new tag in the Ollama store (for example an experimental
qwen3-8b-mm-lora:experimental) take over live reads. A missing named model fails closed with MODEL_NOT_AVAILABLE;
nothing falls back to a different model.
"""
from __future__ import annotations

import os

DEFAULT_LOCAL_MODEL = "qwen3:8b"   # the production champion tag (aiad.intelligence.pullback_prompts)
MODEL_NOT_AVAILABLE = "model not available"


def configured_model_id() -> str:
    """The configured local model tag: AIAD_PREFERRED_LOCAL_MODEL, else DEFAULT_LOCAL_MODEL."""
    return os.environ.get("AIAD_PREFERRED_LOCAL_MODEL", "").strip() or DEFAULT_LOCAL_MODEL


def not_available_reason(model_id: str) -> str:
    return f"{MODEL_NOT_AVAILABLE}: {model_id} is not installed (the AI uses only its configured model)"
