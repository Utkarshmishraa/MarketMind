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
from aiad.intelligence.grounding import ungrounded
from aiad.intelligence.safety import forbidden_content, repair_instruction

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
    evidence: Any | None = None
    format: Literal["text", "json"] = "text"
    max_tokens: int = Field(default=512, ge=16, le=1500)


def build_prompt(ctx: TextContext) -> str:
    parts = [ctx.system.strip()] if ctx.system.strip() else []
    parts.append(ctx.prompt.strip())
    if ctx.evidence is not None:
        parts.append("Evidence supplied by the host (the only source for numeric facts):\n"
                     + json.dumps(ctx.evidence, separators=(",", ":"), ensure_ascii=False, default=str))
    parts.append(
        RULES + (" Return one JSON value only, no prose." if ctx.format == "json" else " Answer in plain text.")
    )
    return "\n\n".join(parts)


# Shared by every text answer (text/generate and the trade desk). The output validator enforces the same rule in
# code (safety.forbidden_content); saying it up front lets the first answer pass instead of burning a repair.
RULES = (
    "Rules: describe and explain only: state facts, conditions and what the data shows. Never address the reader "
    "with an instruction: do not use buy, sell, enter, exit, go long, go short, short, book profit or square off "
    "as instructions, do not present targets or levels as advice, do not give personal advice and do not predict "
    "prices. Avoid using buy, sell or short in your answer; describe an idea's side as \"a long-side idea\" or "
    "\"a bearish idea\" and use \"buyers\", \"sellers\", \"buying\" or \"selling pressure\" for market activity. "
    "Never put an instrument, strike, level or time after "
    "a side label (not \"Side: BUY NIFTY 24500 CE\"). Example: write \"Idea-1 is a long-side idea; price is above "
    "its entry and below its first target\", not \"Buy now and hold for the target\"."
)


def repair_prompt(prompt: str, errors: list[str], hits: list[str],
                  tail: str = "Return the complete corrected answer only.") -> str:
    """The repair attempt: the original prompt, the validator errors and, when the output guard fired, a note
    naming the exact word or phrase found (safety.repair_instruction)."""
    note = repair_instruction(hits)
    return (f"{prompt}\n\nYour previous answer failed validation with these errors:\n- " + "\n- ".join(errors[:12])
            + "\n\n" + (note + " " if note else "") + tail)


GUARD_CHECKS = ("no_trade_instructions", "no_instructions_or_predictions")


def violations(checks: list[ValidationCheck]) -> list[str]:
    """The forbidden-content hits a validator recorded, e.g. ['trade_instruction: buy'] (text/generate and the
    trade desk: `no_trade_instructions`; market/explain_decision: `no_instructions_or_predictions`)."""
    for c in checks:
        if c.name in GUARD_CHECKS and not c.passed and c.detail:
            return [h.strip() for h in c.detail.split(";") if h.strip()]
    return []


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
    if ctx.evidence is not None:
        stated = out if ctx.format == "text" else json.dumps(value, ensure_ascii=False) if value is not None else out
        invented = ungrounded([stated], ctx.evidence)
        checks.append(ValidationCheck(name="numeric_grounding", passed=not invented,
                                      detail=("figures not in the evidence: " + ", ".join(invented[:6]))
                                      if invented else None))
        if invented:
            errors.append("these numbers are not in the evidence, remove or replace them: "
                          + ", ".join(invented[:6]))
    if errors:
        return None, checks, errors
    return ({"json": value} if ctx.format == "json" else {"text": out}), checks, []
