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

from aiad.core.preferred import auto_model, configured_model_id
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
    # Tie-break only: among equally trusted candidates, prefer these model families (by name
    # prefix). Qwen is the project's first local family, not a hard dependency; it never overrides
    # earned trust, residency, capability or resource safety.
    preferred_families: list[str] = Field(default_factory=lambda: ["qwen"])


class RouteDecision(BaseModel):
    action: Literal["run_local", "escalate", "blocked"]
    provider: str | None = None
    model_id: str | None = None
    plan: ResourcePlan | None = None
    trust: TrustLevel | None = None
    review_required: bool = False
    requires_approval: bool = False
    reason: str
    fallbacks: list[str] = Field(default_factory=list)
    escalation_provider: str | None = None


_TRUST_RANK = {TrustLevel.TRUSTED_FOR_CATEGORY: 2, TrustLevel.OBSERVED: 1, TrustLevel.UNPROVEN: 0}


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

    needed = set(cfg.category_capabilities.get(profile.category, ["text"]))
    candidates = [
        m for m in models
        if m.local_verified and m.installed and needed <= set(m.declared_capabilities)
    ]
    if not candidates:
        return _escalate(
            profile, cfg, "no installed local model with the required capabilities "
            f"({', '.join(sorted(needed))})",
        )

    configured_id = configured_model_id()
    # The hardware pick only chooses among the preferred families; RouterConfig(preferred_families=[]) turns it off.
    family = [m for m in candidates if any(m.id.lower().startswith(f.lower()) for f in cfg.preferred_families)]
    auto = None if configured_id else auto_model(family, snap)
    scored: list[tuple[tuple[int, int, int, int, int, int], ModelDefinition, ResourcePlan, TrustLevel]] = []
    rejected: list[str] = []
    for m in candidates:
        rp = plan(snap, m, num_ctx=num_ctx)
        if rp.outcome == "reject":
            rejected.append(f"{m.id}: {rp.reasons[0]}")
            continue
        level = assess(conn, model_key(m.digest, m.id), profile.category, cfg.trust_policy).level
        # A configured preferred model (AIAD_PREFERRED_LOCAL_MODEL) wins when it fits; then higher trust, then
        # no-new-memory (resident), then the model chosen from the GPU when unset/"auto" (largest instruct Qwen
        # that fits fully, e.g. qwen3:14b on 12 GB: it never evicts a resident model), then preferred family,
        # then smaller.
        preferred = any(m.id.lower().startswith(f.lower()) for f in cfg.preferred_families)
        pinned = configured_id is not None and m.id == configured_id
        hardware_pick = auto is not None and m.id == auto.id
        scored.append((
            (0 if pinned else 1, -_TRUST_RANK[level], 0 if m.resident else 1, 0 if hardware_pick else 1,
             0 if preferred else 1, m.size_bytes or 0),
            m, rp, level,
        ))
    if not scored:
        return _escalate(
            profile, cfg, "no local model can run safely now (" + "; ".join(rejected) + ")"
        )

    scored.sort(key=lambda t: t[0])
    _, chosen, rplan, level = scored[0]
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
        fallbacks=[t[1].id for t in scored[1:]],
        escalation_provider=cfg.escalation_provider.get(profile.category, "codex"),
    )
