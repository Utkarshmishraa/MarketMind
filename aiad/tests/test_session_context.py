"""One context for every request (user, 8 Oct 2026) and the measured KV cache of hybrid models (AI resource panel F2/F3).

Before: normal requests used num_ctx 4096 and the thinking retry 8192, so every thinking retry reloaded the model twice;
the planner charged 160 KiB of KV cache per token for qwen3.5:9b, whose real figure is 32 KiB (8 attention layers).
"""
from __future__ import annotations

from datetime import UTC, datetime

from aiad.core import staging
from aiad.core.router import TaskProfile
from aiad.hardware.detector import CpuInfo, GpuInfo, HardwareSnapshot, RamInfo
from aiad.hardware.planner import (
    GIB,
    KV_BYTES_PER_TOKEN,
    OVERHEAD_BYTES,
    SESSION_CTX,
    estimated_need,
    kv_bytes_per_token,
    plan,
)
from aiad.models.registry import ModelDefinition


def snap(vram_free_gb: float, vram_gb: float = 12.0) -> HardwareSnapshot:
    gpu = GpuInfo(vendor="nvidia", name="GPU", index=0, vram_total=int(vram_gb * GIB),
                  vram_free=int(vram_free_gb * GIB), vram_used=int((vram_gb - vram_free_gb) * GIB), source="test")
    return HardwareSnapshot(taken_at=datetime.now(UTC), environment="wsl", cpu=CpuInfo(utilization_percent=5.0),
                            ram=RamInfo(total=16 * GIB, available=12 * GIB), gpus=[gpu])


def q8(**kw) -> ModelDefinition:
    return ModelDefinition(id="qwen3.5:9b-q8_0", digest="d", size_bytes=int(8.4 * GIB), local_verified=True,
                           declared_capabilities=["text", "coding"], **kw)


def test_every_request_and_the_thinking_retry_use_the_same_context():
    assert SESSION_CTX == 8192
    assert TaskProfile(category="text").num_ctx == SESSION_CTX
    assert staging.THINK_CTX == SESSION_CTX
    assert staging.think_options()["runtime_options"]["num_ctx"] == SESSION_CTX


def test_thinking_retry_reuses_the_model_loaded_at_the_session_context():
    loaded = q8(resident=True, resident_context=SESSION_CTX, resident_vram_bytes=int(8.7 * GIB))
    ok, reason = staging.thinking_available([loaded], loaded.id, snap(vram_free_gb=1.5))
    assert ok and reason is None
    p = plan(snap(1.5), loaded, num_ctx=staging.THINK_CTX, allow_reload=True)
    assert p.strategy == "reuse_resident"           # no reload between a normal request and its thinking retry


def test_kv_estimate_is_measured_for_qwen35_9b_and_conservative_otherwise():
    assert kv_bytes_per_token("qwen3.5:9b-q8_0") == 32 * 1024 == kv_bytes_per_token("qwen3.5:9b")
    assert kv_bytes_per_token("qwen3:14b") == KV_BYTES_PER_TOKEN
    assert kv_bytes_per_token("qwen3.5:27b") == KV_BYTES_PER_TOKEN   # not measured: conservative default
    m = q8()
    assert estimated_need(m, 8192) == m.size_bytes + 256 * 1024**2 + OVERHEAD_BYTES   # 8k context = 256 MiB
    assert estimated_need(ModelDefinition(id="x"), 8192) is None


def test_planner_admits_q8_at_8k_on_the_gpu_with_the_measured_kv():
    # 12 GiB GPU, 10.5 GiB free, 1 GiB reserve: 8.4 + 0.25 + 0.5 = 9.15 GiB fits. With the old 160 KiB/token
    # (1.25 GiB at 8k) it would need 10.15 GiB and drop to a partial CPU offload.
    p = plan(snap(vram_free_gb=10.5), q8(), num_ctx=SESSION_CTX)
    assert p.outcome == "admit" and p.strategy == "gpu"
    assert p.est_vram_bytes == estimated_need(q8(), SESSION_CTX)
