"""Local run: snapshot -> discover -> choose model -> plan -> bounded chat -> validate -> record.

Never calls a cloud provider and never loads/unloads models on its own.
"""
from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable, Mapping
from contextlib import nullcontext
from typing import Any

import httpx
from pydantic import BaseModel

from aiad.core.preferred import instruct_qwens, preferred_model_id
from aiad.core.types import FailureType
from aiad.hardware.detector import GpuInfo, HardwareSnapshot, snapshot
from aiad.hardware.planner import ResourcePlan, max_model_weight_for_gguf_probe, plan, should_probe_gguf
from aiad.hardware.sampler import GpuPeakSampler, PeakUsage
from aiad.models.registry import ModelDefinition, build_registry
from aiad.providers.ollama_discovery import DEFAULT_ENDPOINT, discover
from aiad.providers.ollama_provider import ChatResult, ProviderError, chat
from aiad.storage.observations import Observation, record

GIB = 1024**3
HEALTH_PROMPT = 'Reply with exactly this JSON and nothing else: {"status": "ok"}'


class RunReport(BaseModel):
    model_id: str | None = None
    plan: ResourcePlan | None = None
    result: ChatResult | None = None
    outcome: str  # pass | fail | completed | error | rejected
    failure_type: FailureType | None = None
    validator: str | None = None
    message: str | None = None
    observation_id: int | None = None


def _vram_fraction(r) -> float | None:
    if r is None or not r.size_bytes or r.size_vram_bytes is None:
        return None
    return r.size_vram_bytes / r.size_bytes


def hardware_profile(snap: HardwareSnapshot) -> str:
    gpu: GpuInfo | None = snap.gpus[0] if snap.gpus else None
    ram = f"{(snap.ram.total or 0) / GIB:.0f}GB-RAM"
    if gpu is None or gpu.vram_total is None:
        return f"cpu-only/{ram}"
    return f"{gpu.name}/{gpu.vram_total / GIB:.0f}GB-VRAM/{ram}"


def pick_model(models: list[ModelDefinition], requested: str | None = None,
               snap: HardwareSnapshot | None = None) -> ModelDefinition | None:
    """Prefer an explicit choice; else a resident local Qwen (no new memory), else the machine's preferred
    model (configured, or chosen from the GPU: see `aiad.core.preferred`), else the smallest instruct Qwen.
    Base (completion-only) models are never a default: one answered an 'OK' prompt with unrelated text."""
    local = [m for m in models if m.local_verified and "text" in m.declared_capabilities]
    if requested:
        return next((m for m in local if m.id == requested), None)
    qwen = instruct_qwens(local)
    resident = [m for m in qwen if m.resident]
    if resident:
        return resident[0]
    preferred = preferred_model_id(qwen, snap)
    pinned = next((m for m in qwen if m.id == preferred), None)
    if pinned:
        return pinned
    return min(qwen, key=lambda m: m.size_bytes or 0, default=None)


def validate_health(text: str) -> bool:
    try:
        data = json.loads(text)
    except ValueError:
        return False
    return isinstance(data, dict) and data.get("status") == "ok"


def run_task(
    prompt: str,
    conn: sqlite3.Connection,
    *,
    category: str = "adhoc",
    model: str | None = None,
    endpoint: str = DEFAULT_ENDPOINT,
    validator: Callable[[str], bool] | None = None,
    validator_name: str | None = None,
    json_mode: bool = False,
    max_tokens: int = 512,
    timeout: float = 180.0,
    runtime_options: Mapping[str, Any] | None = None,
    think: bool = False,
    sampler: Callable[[], GpuPeakSampler] | None = None,
    transport: httpx.BaseTransport | None = None,
    snap: HardwareSnapshot | None = None,
) -> RunReport:
    snap = snap or snapshot()
    disc = discover(endpoint, transport=transport, include_gguf=should_probe_gguf(snap),
                    max_model_weight_bytes=max_model_weight_for_gguf_probe(snap),
                    preferred_tags=(model,) if model else ())
    if disc.status != "ok":
        return RunReport(
            outcome="error", failure_type=FailureType.ENVIRONMENT_FAILURE, message=disc.error
        )
    chosen = pick_model(build_registry(disc), model, snap)
    if chosen is None:
        return RunReport(
            outcome="rejected",
            message="No suitable installed local model" + (f" named {model}" if model else "") + ".",
        )
    rplan = plan(snap, chosen)
    if rplan.outcome == "reject":
        return RunReport(
            model_id=chosen.id, plan=rplan, outcome="rejected", message="; ".join(rplan.reasons)
        )
    base = {
        "model_id": chosen.id, "model_digest": chosen.digest, "runtime_version": disc.version,
        "hardware_profile": hardware_profile(snap), "task_category": category,
        "num_ctx": rplan.num_ctx or chosen.resident_context, "strategy": rplan.strategy,
        "mode": "think" if think else "fast",
    }
    before = next((r for r in disc.running if r.digest == chosen.digest), None)
    fraction_before = _vram_fraction(before)
    peak = PeakUsage()
    try:
        with (sampler() if sampler else nullcontext()) as samp:
            res = chat(
                chosen.id, [{"role": "user", "content": prompt}], endpoint=endpoint,
                num_ctx=rplan.num_ctx, max_tokens=max_tokens, json_mode=json_mode,
                timeout=timeout, runtime_options=runtime_options, think=think, transport=transport,
            )
        if samp is not None:
            peak = samp.result()
    except ProviderError as exc:
        oid = record(conn, Observation(**base, outcome="error", failure_type=exc.failure_type))
        return RunReport(
            model_id=chosen.id, plan=rplan, outcome="error", failure_type=exc.failure_type,
            message=str(exc), observation_id=oid,
        )
    after = discover(endpoint, transport=transport)
    run = next((r for r in after.running if r.digest == chosen.digest), None)
    fraction = _vram_fraction(run)
    note = None
    if fraction_before is not None and fraction is not None and abs(fraction - fraction_before) > 0.05:
        note = (
            f"Placement changed by this request: {fraction_before:.0%} -> {fraction:.0%} of the "
            "model in VRAM. Ollama reloads a model when runtime options differ, so another "
            "application's resident model may have been reloaded with a different placement."
        )
    truncated = res.done_reason == "length"
    passed = None if (validator is None or truncated) else validator(res.content)
    if truncated:
        # Output budget exhausted: our harness limit, not evidence about the model's quality.
        outcome, ftype = "error", FailureType.CONTEXT_FAILURE
        note = (note + " " if note else "") + (
            f"Output was truncated at {res.completion_tokens} tokens; raise the budget or split the task."
        )
    else:
        outcome = "completed" if passed is None else ("pass" if passed else "fail")
        ftype = FailureType.VALIDATION_FAILURE if outcome == "fail" else None
    oid = record(conn, Observation(
        **base, outcome=outcome, validator=validator_name if validator and not truncated else None,
        failure_type=ftype, latency_seconds=res.total_seconds,
        tokens_per_second=res.tokens_per_second, prompt_tokens=res.prompt_tokens,
        completion_tokens=res.completion_tokens, observed_vram_fraction=fraction,
        peak_vram_bytes=peak.peak_vram_used_bytes, peak_gpu_util_percent=peak.peak_gpu_util_percent,
    ))
    return RunReport(
        model_id=chosen.id, plan=rplan, result=res, outcome=outcome, failure_type=ftype,
        validator=validator_name if validator else None, observation_id=oid, message=note,
    )


def run_health(conn: sqlite3.Connection, **kw) -> RunReport:
    """Bounded health trial. Health is evidence of operation, not of engineering competence."""
    return run_task(
        HEALTH_PROMPT, conn, category="health", validator=validate_health,
        validator_name="json-status-ok", json_mode=True, max_tokens=32, **kw,
    )
