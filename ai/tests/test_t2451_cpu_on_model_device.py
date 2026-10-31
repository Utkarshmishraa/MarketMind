"""T-2451 item 4: CPU load is judged on the device the model runs on, over a short smoothed window.

Old code: one 0.2 s CPU sample above 85 % refused every local run (`planner.plan` first line), although the model ran
fully on the GPU, so a busy decisions service in session refused AI answers. Now a model resident fully in VRAM, or a
new load that fits in free VRAM, is admitted whatever the CPU; a run that uses the CPU is still refused; and the CPU
figure is the mean of the detector's recent samples. Nothing is unloaded. Fixed clock, mocked Ollama; no orders."""
from __future__ import annotations

import json

import pytest

from aiad.hardware.detector import CpuWindow
from aiad.hardware.planner import fully_in_vram, plan
from aiad.intelligence.contracts import IntelligenceRequest
from aiad.intelligence.runner import run_intelligence
from aiad.models.registry import ModelDefinition
from aiad.storage.db import connect, migrate
from tests.test_agent import capture_handler
from tests.test_intelligence_market import FIXTURE, GOOD, NOW
from tests.test_phase2 import GIB, ollama, snap

SIZE = int(5.6 * GIB)


def resident(vram: int | None, size: int | None = SIZE) -> ModelDefinition:
    return ModelDefinition(id="qwen3:8b", digest="d1", size_bytes=int(4.9 * GIB), local_verified=True, resident=True,
                           resident_vram_bytes=vram, resident_size_bytes=size, resident_context=8192)


def test_a_model_fully_in_vram_is_not_refused_for_a_busy_cpu():
    p = plan(snap(8, vram_free_gb=1.0, cpu=97), resident(SIZE))
    assert p.outcome == "admit" and p.strategy == "reuse_resident"   # old code: "CPU load 97% exceeds limit 85%"


@pytest.mark.parametrize("vram, size", [(int(SIZE * 0.7), SIZE), (SIZE, None), (None, SIZE)])
def test_a_model_partly_on_the_cpu_or_of_unknown_placement_is_still_refused(vram, size):
    p = plan(snap(8, vram_free_gb=1.0, cpu=97), resident(vram, size))
    assert p.outcome == "reject" and "CPU load 97%" in p.reasons[0] and "CPU" in p.reasons[0]
    assert not fully_in_vram(resident(vram, size))


def test_a_new_load_that_fits_in_vram_ignores_the_cpu_but_an_offload_does_not():
    fresh = ModelDefinition(id="qwen3:8b", digest="d1", size_bytes=int(4.9 * GIB), local_verified=True)
    assert plan(snap(12, cpu=97), fresh).strategy == "gpu"
    assert plan(snap(6, cpu=97), fresh).outcome == "reject"      # hybrid: part of it computes on the CPU
    assert plan(snap(6, cpu=50), fresh).strategy == "hybrid"


def test_the_cpu_figure_is_a_smoothed_window_not_one_sample():
    now = [0.0]
    window = CpuWindow(seconds=30.0, size=5, clock=lambda: now[0])
    for t, pct in ((0, 20.0), (10, 20.0), (20, 20.0)):
        now[0] = t
        window.add(pct)
    now[0] = 25
    assert window.add(97.0) == pytest.approx(39.2)          # one spike: below the 85 % limit
    now[0] = 70                                             # all earlier samples are older than the window
    assert window.add(90.0) == 90.0
    for _ in range(6):
        window.add(10.0)
    assert window.add(10.0) == 10.0                         # at most `size` samples count


def test_a_busy_cpu_does_not_refuse_the_analysis_when_the_model_is_on_the_gpu(tmp_path):
    conn = connect(tmp_path / "t.sqlite3")
    migrate(conn)
    bodies: list = []
    on_gpu = [{"name": "qwen3:8b", "digest": "d1", "size": SIZE, "size_vram": SIZE, "context_length": 8192}]
    t = ollama(capture_handler([json.dumps(GOOD)] * 3, bodies), running=on_gpu)
    req = IntelligenceRequest(domain="market", task="explain_decision", context=FIXTURE)
    r = run_intelligence(req, conn, now=NOW, transport=t, snap=snap(8, vram_free_gb=1.0, cpu=97))
    assert r.status == "ok" and len(bodies) >= 1                 # old code: unavailable, no model call
    assert not any("CPU load" in w for w in r.warnings)
