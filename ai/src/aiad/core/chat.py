"""The router's model choice with an optional explicit model (used by the analysis runner and the agent).

T-2458 (lead decision 1 Nov 2026): the old browser chat (POST /v1/chat, the retired AIAD web app's MVP) is deleted with
its streaming helper and history trimming; questions go through Ask MarketMind (POST /v1/ask). Local only.
"""
from __future__ import annotations

import sqlite3

from aiad.core.router import RouteDecision, TaskProfile, route
from aiad.hardware.detector import HardwareSnapshot
from aiad.hardware.planner import plan
from aiad.models.registry import ModelDefinition


def decide_model(
    model: str | None,
    profile: TaskProfile,
    registry: list[ModelDefinition],
    snap: HardwareSnapshot,
    conn: sqlite3.Connection,
) -> RouteDecision:
    """Router choice by default; an explicit model is honored only if it is safe and local."""
    if model is None:
        return route(profile, registry, snap, conn)
    chosen = next((m for m in registry if m.id == model and m.installed), None)
    if chosen is None:
        return RouteDecision(action="blocked", reason=f"model {model!r} is not installed")
    if not chosen.local_verified:
        return RouteDecision(action="blocked", reason=f"{model} is not a verified local model")
    if "text" not in chosen.declared_capabilities:
        return RouteDecision(action="blocked", reason=f"{model} is not a chat model")
    rp = plan(snap, chosen)
    if rp.outcome == "reject":
        return RouteDecision(action="blocked", plan=rp, reason=f"{model}: " + "; ".join(rp.reasons))
    return RouteDecision(
        action="run_local", provider="ollama", model_id=model, plan=rp,
        reason=f"{model}: chosen by you; plan {rp.strategy}",
    )
