"""AI-012 consumer: runs the ResourcePlanner over the hardware fixtures (spec section 93).

Fixtures come from tests/fixtures/hardware/*.json. qwen_generated.json holds cases Qwen produced
and that passed objective validation; corrected.json holds cases written/corrected by a reviewer
after Qwen failed its bounded attempts. Provenance is by file, never mixed.
"""
import json
from pathlib import Path

import pytest

from aiad.core.fixture_validation import CASES, validate_fixtures
from aiad.hardware.detector import HardwareSnapshot
from aiad.hardware.planner import KV_BYTES_PER_TOKEN, OVERHEAD_BYTES, Reserves, plan
from aiad.models.registry import ModelDefinition

GIB = 1024**3
FIXTURE_DIR = Path(__file__).parent / "fixtures" / "hardware"
MODEL_8B = ModelDefinition(id="qwen3:8b", digest="d", size_bytes=int(4.9 * GIB), local_verified=True)
MODEL_14B = ModelDefinition(id="qwen3:14b", digest="e", size_bytes=int(9.0 * GIB), local_verified=True)


def load_all() -> dict:
    merged: dict = {}
    for f in sorted(FIXTURE_DIR.glob("*.json")):
        overlap = set(merged) & set(json.loads(f.read_text(encoding="utf-8")))
        assert not overlap, f"case defined in two fixture files: {overlap}"
        merged.update(json.loads(f.read_text(encoding="utf-8")))
    return merged


FIXTURES = load_all()


def snap_for(name: str) -> HardwareSnapshot:
    return HardwareSnapshot.model_validate(FIXTURES[name])


def test_fixture_set_is_complete_and_objectively_valid():
    assert validate_fixtures(json.dumps(FIXTURES)) == []


@pytest.mark.parametrize("name", sorted(CASES))
@pytest.mark.parametrize("model", [MODEL_8B, MODEL_14B], ids=["8b", "14b"])
def test_plan_is_safe_and_explained_for_every_fixture(name, model):
    snap = snap_for(name)
    p = plan(snap, model, num_ctx=4096)
    assert p.reasons, "every outcome carries a concise operational reason"
    need = model.size_bytes + 4096 * KV_BYTES_PER_TOKEN + OVERHEAD_BYTES
    res = Reserves.for_snapshot(snap)
    if p.strategy == "gpu":
        best = max(g.vram_free - res.vram_bytes for g in snap.gpus)
        assert best >= need
    if p.strategy in {"hybrid", "cpu"}:
        assert p.est_ram_bytes <= snap.ram.available - res.ram_reserve_for(snap)
    if p.outcome == "reject":
        assert p.strategy == "none" and any("cloud" in r or "CPU" in r or "RAM" in r for r in p.reasons)


def test_busy_cpu_is_judged_on_the_device_the_model_runs_on():
    # T-2451: the 8B model fits the 12 GiB GPU, so the busy CPU does not refuse it; on the CPU-only machine it would run
    # on the CPU and the same load refuses it
    s = snap_for("busy_cpu_vram12_ram32")
    assert plan(s, MODEL_8B).strategy == "gpu"
    cpu_only = snap_for("cpu_only_ram32")
    assert plan(cpu_only, MODEL_8B).strategy == "cpu"
    p = plan(cpu_only.model_copy(update={"cpu": s.cpu}), MODEL_8B)
    assert p.outcome == "reject" and "CPU load" in p.reasons[0]


def test_low_free_ram_leaves_nothing_after_reserve():
    p = plan(snap_for("low_free_ram_vram6"), MODEL_14B)
    assert p.outcome == "reject"


def test_cpu_only_never_picks_a_gpu_strategy():
    assert plan(snap_for("cpu_only_ram32"), MODEL_8B).strategy in {"cpu", "none"}


def test_multi_gpu_vram_is_not_pooled():
    snap = snap_for("multi_gpu_2x8_ram32")
    p = plan(snap, ModelDefinition(id="big", digest="x", size_bytes=11 * GIB, local_verified=True))
    assert p.strategy != "gpu"  # 2 x 8 GiB is not one 16 GiB pool
