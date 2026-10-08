"""ResourcePlanner (AI-011, basic): pure, deterministic admission over a snapshot.

Estimates are rough and marked as such. No GPU/RAM ratio is promised; Ollama decides actual
layer placement and the observed placement is recorded after the run.

Reserves (T-221, 5 Oct 2026). A fixed 6 GiB RAM reserve exceeded the whole WSL VM (5.8 GiB on the RTX 2060
machine), so every cold text model was refused. The RAM kept free for the OS and other services is now
proportional to the measured total, with a floor and a cap:

    RAM reserve = min(6 GiB, max(1 GiB, AIAD_RESERVE_RAM_PERCENT (default 25) % of total RAM))

or exactly AIAD_RESERVE_RAM_GIB when that is set. AIAD_RESERVE_VRAM_GIB (default 1) and AIAD_MAX_CPU_PERCENT
(default 85) set the other reserves. Invalid or negative values fall back to the defaults.

Where the runtime runs (HardwareSnapshot.ollama_host): under WSL with Ollama served from Windows, the RAM
measured here is the WSL VM's, while a partial offload lands in Windows host RAM. The WSL reserve protects
WSL's own services, so it is *not* applied to a host-side offload; AIAD_RESERVE_HOST_RAM_GIB (default 0)
applies instead, and WSL free RAM stands in as a conservative proxy for host free RAM (the host has more).
When the location is unknown the WSL reserve applies (fail safe).
"""
from __future__ import annotations

import os
from typing import Literal

from pydantic import BaseModel, Field

from aiad.hardware.detector import HardwareSnapshot
from aiad.models.registry import ModelDefinition

GIB = 1024**3
MIB = 1024**2
# Crude KV-cache estimate per token (fp16, ~8B-class GQA model). Unknown architectures are
# not measured here, so the plan carries uncertainty="high".
KV_BYTES_PER_TOKEN = 160 * 1024
# Measured per-model KV cache (f16), by tag prefix (AI resource panel F3, 8 Oct 2026). Qwen3.5-9B is a hybrid model:
# only 8 of its 32 blocks are attention layers (full_attention_interval 4), 4 KV heads x 256 dim, so
# 2 (K+V) x 8 x 4 x 256 x 2 bytes = 32 KiB per token, confirmed by Ollama's "KV self size = 128 MiB" at 4096 context on
# the live laptop. The weight quantisation (q8_0 / Q4_K_M) does not change it. Unknown models keep the conservative
# KV_BYTES_PER_TOKEN.
KV_BYTES_BY_PREFIX: dict[str, int] = {"qwen3.5:9b": 2 * 8 * 4 * 256 * 2}
# One context for every request, the thinking retry and the warm load (user, 8 Oct), so a thinking retry never
# reloads the model; Ollama's default for callers that send none is set to the same value (OLLAMA_CONTEXT_LENGTH).
SESSION_CTX = 8192
OVERHEAD_BYTES = GIB // 2
MIN_HYBRID_VRAM = GIB
MAX_RAM_RESERVE = 6 * GIB
MIN_RAM_RESERVE = GIB
DEFAULT_RAM_RESERVE_PERCENT = 25.0
HOST_SIDE_NOTE = ("Ollama runs on the Windows host: the offload uses host RAM, so the WSL RAM reserve is not "
                  "applied (WSL free RAM is used as a conservative proxy)")


def kv_bytes_per_token(model_id: str) -> int:
    """KV-cache bytes per context token for this model: the measured value when known, else the crude default."""
    name = model_id.lower()
    for prefix in sorted(KV_BYTES_BY_PREFIX, key=len, reverse=True):
        if name.startswith(prefix):
            return KV_BYTES_BY_PREFIX[prefix]
    return KV_BYTES_PER_TOKEN


def estimated_need(model: ModelDefinition, num_ctx: int) -> int | None:
    """Weights + KV cache for num_ctx + overhead; None when the model size is unknown."""
    if not model.size_bytes:
        return None
    return model.size_bytes + num_ctx * kv_bytes_per_token(model.id) + OVERHEAD_BYTES


def _env_number(name: str) -> float | None:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return None
    try:
        value = float(raw)
    except ValueError:
        return None
    return value if value >= 0 else None


class Reserves(BaseModel):
    ram_bytes: int = MAX_RAM_RESERVE
    vram_bytes: int = GIB
    max_cpu_percent: float = 85.0
    # Used instead of ram_bytes when the runtime offloads into another host's RAM (WSL -> Windows Ollama).
    host_ram_bytes: int = 0
    source: str = "fixed"

    @classmethod
    def for_snapshot(cls, snap: HardwareSnapshot) -> Reserves:
        """This machine's reserves: configured, else proportional to total RAM (see the module docstring)."""
        fixed = _env_number("AIAD_RESERVE_RAM_GIB")
        if fixed is not None:
            ram, source = int(fixed * GIB), "AIAD_RESERVE_RAM_GIB"
        else:
            pct = _env_number("AIAD_RESERVE_RAM_PERCENT")
            share = (pct if pct is not None and pct <= 100 else DEFAULT_RAM_RESERVE_PERCENT) / 100
            total = snap.ram.total
            if total is None:
                ram, source = MAX_RAM_RESERVE, "total RAM unknown: 6 GiB"
            else:
                ram = min(MAX_RAM_RESERVE, max(MIN_RAM_RESERVE, int(total * share)))
                source = f"{share * 100:g}% of total RAM (1-6 GiB)"
        vram = _env_number("AIAD_RESERVE_VRAM_GIB")
        cpu = _env_number("AIAD_MAX_CPU_PERCENT")
        host = _env_number("AIAD_RESERVE_HOST_RAM_GIB")
        return cls(ram_bytes=ram, vram_bytes=int(vram * GIB) if vram is not None else GIB,
                   max_cpu_percent=cpu if cpu is not None and 0 < cpu <= 100 else 85.0,
                   host_ram_bytes=int(host * GIB) if host is not None else 0, source=source)

    def ram_reserve_for(self, snap: HardwareSnapshot) -> int:
        """The RAM reserve that applies to an offload: the host's when Ollama runs on the Windows host."""
        return self.host_ram_bytes if snap.ollama_host == "windows_host" else self.ram_bytes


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
    res = reserves or Reserves.for_snapshot(snap)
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
    need = estimated_need(model, num_ctx) or 0
    host_side = snap.ollama_host == "windows_host"
    free_ram = snap.ram.available - res.ram_reserve_for(snap)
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
            reasons=note + ["partial offload; actual split is chosen by the runtime and will be measured"]
            + ([HOST_SIDE_NOTE] if host_side else []),
        )
    if need <= free_ram:
        return ResourcePlan(
            **base, outcome="admit", strategy="cpu", est_ram_bytes=need,
            reasons=note + ["insufficient free VRAM; CPU/RAM execution will be slow"]
            + ([HOST_SIDE_NOTE] if host_side else []),
        )
    return _reject(
        model,
        f"needs ~{need / GIB:.1f} GB; free VRAM {max(free_vram, 0) / GIB:.1f} GB, "
        f"free RAM {max(free_ram, 0) / GIB:.1f} GB after reserves "
        f"(RAM reserve {res.ram_reserve_for(snap) / GIB:.1f} GB, VRAM reserve {res.vram_bytes / GIB:.1f} GB)",
        "try a smaller model or context, or free memory; no cloud fallback was used",
    )
