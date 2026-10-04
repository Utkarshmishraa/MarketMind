"""ResourcePlanner (AI-011, basic): pure, deterministic admission over a snapshot.

Estimates are rough and marked as such. No GPU/RAM ratio is promised; Ollama decides actual
layer placement and the observed placement is recorded after the run.
"""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from aiad.hardware.detector import HardwareSnapshot
from aiad.models.registry import ModelDefinition

GIB = 1024**3
MIB = 1024**2
# Crude KV-cache estimate per token (fp16, ~8B-class GQA model). Unknown architectures are
# not measured here, so the plan carries uncertainty="high".
KV_BYTES_PER_TOKEN = 160 * 1024
OVERHEAD_BYTES = GIB // 2
MIN_HYBRID_VRAM = GIB


class Reserves(BaseModel):
    ram_bytes: int = 6 * GIB
    vram_bytes: int = GIB
    max_cpu_percent: float = 85.0


class ResourcePlan(BaseModel):
    model_id: str
    outcome: Literal["admit", "reject"]
    strategy: Literal["reuse_resident", "gpu", "hybrid", "cpu", "none"]
    num_ctx: int | None  # None: do not override (a different value may force a model reload)
    est_vram_bytes: int = 0
    est_ram_bytes: int = 0
    uncertainty: Literal["low", "high"] = "high"
    reasons: list[str] = Field(default_factory=list)


def _reject(model: ModelDefinition, *reasons: str) -> ResourcePlan:
    return ResourcePlan(
        model_id=model.id, outcome="reject", strategy="none", num_ctx=None, reasons=list(reasons)
    )


def plan(
    snap: HardwareSnapshot,
    model: ModelDefinition,
    num_ctx: int = 4096,
    reserves: Reserves | None = None,
    *,
    allow_reload: bool = False,
) -> ResourcePlan:
    res = reserves or Reserves()
    cpu = snap.cpu.utilization_percent
    if cpu is not None and cpu > res.max_cpu_percent:
        return _reject(model, f"CPU load {cpu:.0f}% exceeds limit {res.max_cpu_percent:.0f}%")
    if snap.ram.available is None:
        return _reject(model, "RAM availability unknown; refusing to guess")

    # A resident model normally needs no new memory. With allow_reload, a request for a larger
    # context than the loaded one is planned as a reload: the loaded instance's own memory is
    # freed first, so it counts as available. Callers use this only when they accept replacing it.
    reload = (
        allow_reload and model.resident and bool(model.resident_context)
        and (model.resident_context or 0) < num_ctx
    )
    if model.resident and not reload:
        # Already loaded (possibly by another application): no new memory, keep its context.
        note = "model already resident; reusing it without reload or unload"
        if model.resident_context and model.resident_context < num_ctx:
            note += f" (loaded context {model.resident_context} < requested {num_ctx})"
        return ResourcePlan(
            model_id=model.id, outcome="admit", strategy="reuse_resident",
            num_ctx=None, uncertainty="low", reasons=[note],
        )

    if not model.size_bytes:
        return _reject(model, "model size unknown; cannot estimate memory")
    need = model.size_bytes + num_ctx * KV_BYTES_PER_TOKEN + OVERHEAD_BYTES
    free_ram = snap.ram.available - res.ram_bytes
    reclaim = (model.resident_vram_bytes or 0) if reload else 0
    # Never pool VRAM across GPUs: use the single best device.
    free_vram = max(
        ((g.vram_free or 0) + reclaim - res.vram_bytes for g in snap.gpus if g.vram_free is not None),
        default=-1,
    )
    base = {"model_id": model.id, "num_ctx": num_ctx}
    note = ["reloads the loaded model with a larger context (replaces the loaded instance)"] if reload else []
    if free_vram >= need:
        return ResourcePlan(
            **base, outcome="admit", strategy="gpu", est_vram_bytes=need,
            reasons=note + [f"fits in free VRAM after reserve ({free_vram / GIB:.1f} GB free)"],
        )
    if free_vram >= MIN_HYBRID_VRAM and need <= free_vram + free_ram:
        return ResourcePlan(
            **base, outcome="admit", strategy="hybrid", est_vram_bytes=max(free_vram, 0),
            est_ram_bytes=need - free_vram,
            reasons=note + ["partial offload; actual split is chosen by the runtime and will be measured"],
        )
    if need <= free_ram:
        return ResourcePlan(
            **base, outcome="admit", strategy="cpu", est_ram_bytes=need,
            reasons=note + ["insufficient free VRAM; CPU/RAM execution will be slow"],
        )
    return _reject(
        model,
        f"needs ~{need / GIB:.1f} GB; free VRAM {max(free_vram, 0) / GIB:.1f} GB, "
        f"free RAM {max(free_ram, 0) / GIB:.1f} GB after reserves",
        "try a smaller model or context, or free memory; no cloud fallback was used",
    )
