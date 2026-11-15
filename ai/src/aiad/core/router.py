"""ModelRouter (spec sections 27-28): local-first, evidence-driven, policy-bound.

Asks, in order: is there a local model with the needed capability; can this hardware run it
safely; how much has it actually earned for this category; can the result be validated; and only
then whether paid intelligence is justified and permitted. Paid providers are escalation targets;
they are disabled by default and nothing here calls them. Decisions carry concise operational
reasons only, never model reasoning.
"""
from __future__ import annotations

import sqlite3
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, Field

from aiad.core.preferred import configured_model_id, not_available_reason
from aiad.core.types import FailureType
from aiad.hardware.detector import HardwareSnapshot
from aiad.hardware.planner import SESSION_CTX, ResourcePlan, plan
from aiad.models.registry import ModelDefinition
from aiad.models.trust import TrustLevel, TrustPolicy, assess, model_key


class PrivacyMode(StrEnum):
    LOCAL_ONLY = "LOCAL_ONLY"
    ASK_BEFORE_CLOUD = "ASK_BEFORE_CLOUD"
    AUTO = "AUTO"
    CLOUD_ALLOWED = "CLOUD_ALLOWED"


class Risk(StrEnum):
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"


class TaskProfile(BaseModel):
    category: str
    risk: Risk = Risk.LOW
    security_sensitive: bool = False
    validation_available: bool = True
    privacy_mode: PrivacyMode = PrivacyMode.ASK_BEFORE_CLOUD
    local_attempts: int = 0
    previous_failures: list[FailureType] = Field(default_factory=list)
    num_ctx: int = SESSION_CTX


# Defaults are configuration, not architecture. Categories not listed need only "text".
DEFAULT_CATEGORY_CAPABILITIES: dict[str, list[str]] = {
    "fixture-generation": ["text", "structured-output"],
    "documentation": ["text"],
    "test-generation": ["text", "coding"],
    "simple-bugfix": ["text", "coding"],
    "multi-file-bug": ["text", "coding"],
    "refactor": ["text", "coding"],
    "log-analysis": ["text"],
    "architecture": ["text", "reasoning"],
    "security-design": ["text", "reasoning"],
}
DEFAULT_ESCALATION: dict[str, str] = {
    "architecture": "claude",
    "security-design": "claude",
    "documentation": "claude",
    "multi-file-bug": "codex",
    "refactor": "codex",
    "simple-bugfix": "codex",
    "test-generation": "codex",
}


class RouterConfig(BaseModel):
    max_local_attempts: int = 3
    # Only Claude and Codex are approved paid providers; both are off until enabled by the owner
    # after the credential release gates.
    paid_enabled: dict[str, bool] = Field(default_factory=lambda: {"claude": False, "codex": False})
    category_capabilities: dict[str, list[str]] = Field(
        default_factory=lambda: dict(DEFAULT_CATEGORY_CAPABILITIES)
    )
    escalation_provider: dict[str, str] = Field(default_factory=lambda: dict(DEFAULT_ESCALATION))
    trust_policy: TrustPolicy = Field(default_factory=TrustPolicy)

class RouteDecision(BaseModel):
    action: Literal["run_local", "escalate", "blocked"]
    provider: str | None = None
    model_id: str | None = None
    plan: ResourcePlan | None = None
    trust: TrustLevel | None = None
    review_required: bool = False
    requires_approval: bool = False
    reason: str
    escalation_provider: str | None = None


def _escalate(profile: TaskProfile, cfg: RouterConfig, reason: str) -> RouteDecision:
    provider = cfg.escalation_provider.get(profile.category, "codex")
    if profile.privacy_mode == PrivacyMode.LOCAL_ONLY:
        return RouteDecision(
            action="blocked", escalation_provider=provider,
            reason=f"{reason}; LOCAL_ONLY forbids cloud escalation",
        )
    if not cfg.paid_enabled.get(provider, False):
        return RouteDecision(
            action="blocked", escalation_provider=provider,
            reason=f"{reason}; paid provider '{provider}' is not enabled. "
            "A compact escalation package can still be prepared locally for a human or later use",
        )
    return RouteDecision(
        action="escalate", provider=provider, escalation_provider=provider,
        requires_approval=profile.privacy_mode == PrivacyMode.ASK_BEFORE_CLOUD, reason=reason,
    )


def route(
    profile: TaskProfile,
    models: list[ModelDefinition],
    snap: HardwareSnapshot,
    conn: sqlite3.Connection,
    config: RouterConfig | None = None,
) -> RouteDecision:
    cfg = config or RouterConfig()

    if profile.security_sensitive or profile.risk == Risk.HIGH:
        return _escalate(
            profile, cfg,
            "security-sensitive or high-risk work is not delegated to local models",
        )
    model_failures = {FailureType.MODEL_FAILURE, FailureType.VALIDATION_FAILURE}
    if profile.local_attempts >= cfg.max_local_attempts and (
        model_failures & set(profile.previous_failures)
    ):
        return _escalate(
            profile, cfg, f"{profile.local_attempts} bounded local attempts failed validation"
        )

    # Failures that are not the model's fault change the plan, not the model choice.
    num_ctx = profile.num_ctx
    notes: list[str] = []
    if FailureType.RESOURCE_FAILURE in profile.previous_failures:
        num_ctx = max(1024, num_ctx // 2)
        notes.append(f"previous resource failure: context reduced to {num_ctx}")
    if FailureType.CONTEXT_FAILURE in profile.previous_failures:
        notes.append("previous context failure: retry with more precise retrieved context")

    # T-3646: only the configured model (aiad.core.preferred), never an automatic pick: a new tag in the Ollama store
    # (an experimental fine-tune) must not take over live reads. Missing -> fail closed, no other model.
    configured_id = configured_model_id()
    chosen = next((m for m in models if m.id == configured_id and m.local_verified and m.installed), None)
    if chosen is None:
        return RouteDecision(action="blocked", reason=not_available_reason(configured_id))
    needed = set(cfg.category_capabilities.get(profile.category, ["text"]))
    if not needed <= set(chosen.declared_capabilities):
        return _escalate(
            profile, cfg, f"{chosen.id} lacks the required capabilities ({', '.join(sorted(needed))})",
        )
    rplan = plan(snap, chosen, num_ctx=num_ctx)
    if rplan.outcome == "reject":
        return _escalate(profile, cfg, f"{chosen.id} cannot run safely now ({rplan.reasons[0]})")
    level = assess(conn, model_key(chosen.digest, chosen.id), profile.category, cfg.trust_policy).level
    trusted = level == TrustLevel.TRUSTED_FOR_CATEGORY
    review = not (trusted and profile.risk == Risk.LOW and profile.validation_available)
    why = [f"{chosen.id}: {level.value} for {profile.category}"]
    if not profile.validation_available:
        why.append("no objective validator, so review is required")
    elif profile.risk != Risk.LOW:
        why.append(f"{profile.risk.value} risk always requires review")
    elif not trusted:
        why.append("supervised trial; evidence still being gathered")
    why.append(f"plan {rplan.strategy}")
    return RouteDecision(
        action="run_local", provider="ollama", model_id=chosen.id, plan=rplan, trust=level,
        review_required=review, reason="; ".join(why + notes),
        escalation_provider=cfg.escalation_provider.get(profile.category, "codex"),
    )
