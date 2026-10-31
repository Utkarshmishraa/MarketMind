"""Domain-neutral request and result contracts (AI-060 / AI-062).

A host application sends normalized evidence and a task name. It never chooses the model. Results identify the
provider that returned a validated answer, remain advisory, and say how they were validated.
"""
from __future__ import annotations

from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

DISCLAIMER = (
    "Advisory analysis of the evidence supplied by the host. Not investment advice, not a "
    "prediction, and not an instruction to trade."
)


class IntelligenceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_id: str = Field(default_factory=lambda: str(uuid4()), min_length=1, max_length=80)
    domain: str = Field(min_length=1, max_length=40)
    task: str = Field(min_length=1, max_length=60)
    context: dict[str, Any]
    constraints: dict[str, Any] = Field(default_factory=dict)


class ValidationCheck(BaseModel):
    name: str
    passed: bool
    detail: str | None = None
    provider: str | None = None


class ModelExecution(BaseModel):
    model_id: str
    mode: Literal["fast", "think"]
    outcome: str
    failure_type: str | None = None
    location: Literal["local", "cloud"] = "local"  # cloud = Claude/Codex CLI on machines that allow it


class Validation(BaseModel):
    passed: bool
    checks: list[ValidationCheck] = Field(default_factory=list)


class Usage(BaseModel):
    attempts: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    seconds: float = 0.0


class IntelligenceResult(BaseModel):
    request_id: str
    domain: str
    task: str
    status: Literal["ok", "unavailable", "rejected"]
    result: dict[str, Any] | None = None
    provider: str | None = None
    evidence_refs: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    uncertainty: str | None = None
    missing_information: list[str] = Field(default_factory=list)
    data_quality: dict[str, Any] = Field(default_factory=dict)
    model_path: list[ModelExecution] = Field(default_factory=list)
    validation: Validation = Field(default_factory=lambda: Validation(passed=False))
    usage: Usage = Field(default_factory=Usage)
    # T-128: explicit label for market/explain_decision (see intelligence/assessment.py); None for other tasks.
    assessment: dict[str, Any] | None = None
    # Set when the output guard withheld every answer (trade instruction, advice or prediction): a plain-language
    # `reason`, the `rule` and `phrase` found, the `provider` whose answer was withheld and the `attempts` path.
    withheld: dict[str, Any] | None = None
    # T-2143: the knowledge-library documents sent with the question ({title, published_at, source_type, source_name,
    # url, document_id}), and whether / why not the library was used ({used, count, symbol?, reason?}); desk Q&A only.
    sources: list[dict[str, Any]] = Field(default_factory=list)
    retrieval: dict[str, Any] | None = None
    advisory: Literal[True] = True
    disclaimer: str = DISCLAIMER
