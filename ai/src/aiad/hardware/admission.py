"""Model admission status for the UI (board T-117): which local models can run now, at which context size,
and why not. Read-only: it plans over the current snapshot and never loads, unloads or runs a model.

On the RTX 2060 (6 GB) the planner refuses qwen3:8b when free VRAM plus free RAM after reserves cannot hold
the weights plus the KV cache of a larger context; this view shows that reason instead of a silent failure.
"""
from __future__ import annotations

import sqlite3
from typing import Any

from aiad.core.router import PrivacyMode, Risk, TaskProfile, route
from aiad.core.staging import THINK_CTX
from aiad.hardware.detector import HardwareSnapshot
from aiad.hardware.planner import (
    GIB,
    KV_BYTES_PER_TOKEN,
    OVERHEAD_BYTES,
    SESSION_CTX,
    Reserves,
    estimated_need,
    plan,
)
from aiad.intelligence import market, text
from aiad.models.registry import ModelDefinition

CONTEXTS = (4096, THINK_CTX, 16384)
# Routing categories of the service capabilities (market explain; text generation, also used by the trade desk).
CATEGORIES = {"market/explain_decision": market.CATEGORY_EXPLAIN, "text/generate": text.CATEGORY}


def status(snap: HardwareSnapshot, models: list[ModelDefinition], conn: sqlite3.Connection) -> dict[str, Any]:
    res = Reserves.for_snapshot(snap)
    rows = []
    for m in models:
        if not m.installed:
            continue
        plans = []
        for ctx in CONTEXTS:
            p = plan(snap, m, num_ctx=ctx, allow_reload=ctx > SESSION_CTX)
            need = estimated_need(m, ctx)
            plans.append({"num_ctx": ctx, "outcome": p.outcome, "strategy": p.strategy,
                          "estimated_need_bytes": need, "reasons": p.reasons})
        rows.append({"id": m.id, "parameter_size": m.parameter_size, "size_bytes": m.size_bytes,
                     "resident": m.resident, "resident_vram_bytes": m.resident_vram_bytes,
                     "resident_context": m.resident_context, "local_verified": m.local_verified,
                     "capabilities": m.declared_capabilities, "plans": plans})
    decisions = {}
    for capability, category in CATEGORIES.items():
        d = route(TaskProfile(category=category, risk=Risk.LOW, validation_available=True,
                              privacy_mode=PrivacyMode.LOCAL_ONLY), models, snap, conn)
        decisions[capability] = {"action": d.action, "model_id": d.model_id, "reason": d.reason,
                                 "strategy": d.plan.strategy if d.plan else None, "fallbacks": d.fallbacks}
    gpus = [{"name": g.name, "vram_total": g.vram_total, "vram_used": g.vram_used, "vram_free": g.vram_free,
             "utilization_percent": g.utilization_percent} for g in snap.gpus]
    return {
        "gpus": gpus,
        "ram": {"total": snap.ram.total, "available": snap.ram.available},
        "cpu_percent": snap.cpu.utilization_percent,
        "reserves": {"ram_bytes": res.ram_bytes, "vram_bytes": res.vram_bytes, "max_cpu_percent": res.max_cpu_percent,
                     "host_ram_bytes": res.host_ram_bytes, "applied_ram_bytes": res.ram_reserve_for(snap),
                     "source": res.source},
        "ollama_host": snap.ollama_host,
        "loaded": [m.id for m in models if m.resident],
        "models": rows,
        "decisions": decisions,
        "note": ("Estimates: weights + KV cache (measured per model, e.g. 32 KB per token for "
                 f"qwen3.5:9b; ~{KV_BYTES_PER_TOKEN // 1024} KB when unknown) + "
                 f"{OVERHEAD_BYTES / GIB:.1f} GB "
                 "overhead, against free VRAM/RAM after reserves. Rough by design; the runtime decides layer placement."),
    }
