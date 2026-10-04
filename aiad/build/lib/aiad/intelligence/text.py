"""Generic text capability for service clients (AI gateway): `text/generate`.

A host application sends its own instructions and material and names its purpose; AIAD picks the local
model, runs it with bounded attempts and validates the answer (non-empty, valid JSON when asked, no trade
instructions, advice or price predictions). The host never chooses a model.
"""
from __future__ import annotations

import json
import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from aiad.intelligence.contracts import ValidationCheck
from aiad.intelligence.safety import forbidden_content

DOMAIN = "text"
TASK_GENERATE = "generate"
CATEGORY = "text-generation"

_THINK = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)
_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$")


class TextContext(BaseModel):
    model_config = ConfigDict(extra="forbid")
    purpose: str = Field(min_length=1, max_length=60, pattern=r"^[a-z0-9_.-]+$")
    prompt: str = Field(min_length=1, max_length=12000)
    system: str = Field(default="", max_length=2000)
    format: Literal["text", "json"] = "text"
    max_tokens: int = Field(default=512, ge=16, le=1500)


def build_prompt(ctx: TextContext) -> str:
    parts = [ctx.system.strip()] if ctx.system.strip() else []
    parts.append(ctx.prompt.strip())
    parts.append(
        "Rules: describe and explain only. Never give buy/sell/entry/exit instructions, personal advice or "
        "price predictions."
        + (" Return one JSON value only, no prose." if ctx.format == "json" else " Answer in plain text.")
    )
    return "\n\n".join(parts)


def clean(text: str) -> str:
    return _FENCE.sub("", _THINK.sub("", text or "").strip()).strip()


def validate(text: str, ctx: TextContext) -> tuple[dict[str, Any] | None, list[ValidationCheck], list[str]]:
    out = clean(text)
    checks: list[ValidationCheck] = []
    errors: list[str] = []
    checks.append(ValidationCheck(name="non_empty", passed=bool(out)))
    if not out:
        errors.append("the answer is empty")
    value: Any = None
    if out and ctx.format == "json":
        try:
            value = json.loads(out)
            checks.append(ValidationCheck(name="json", passed=True))
        except ValueError as exc:
            checks.append(ValidationCheck(name="json", passed=False, detail=str(exc)[:120]))
            errors.append(f"the answer is not valid JSON: {exc}"[:200])
    hits = forbidden_content(out if ctx.format == "text" else json.dumps(value) if value is not None else out)
    checks.append(ValidationCheck(name="no_trade_instructions", passed=not hits, detail="; ".join(hits[:3]) or None))
    if hits:
        errors.append("remove trade instructions, advice and predictions: " + "; ".join(hits[:3]))
    if errors:
        return None, checks, errors
    return ({"json": value} if ctx.format == "json" else {"text": out}), checks, []
