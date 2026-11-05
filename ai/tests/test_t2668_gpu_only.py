"""T-2668 (owner 6 Nov 2026: "Ollama only on GPU"). Every chat request and the warm load ask Ollama for all layers on
the GPU (num_gpu from one place, AIAD_NUM_GPU), explicit runtime_options still win, and the model state flags a model
that is not all in VRAM in plain words. Fails on the old code: no num_gpu was sent and /api/ps size was not read.
Mocked HTTP only, no Ollama."""
import json

import httpx
import pytest

from aiad.api.model_warm import ModelWarmer, gpu_placement, loaded_models
from aiad.core import warm as warm_mod
from aiad.hardware.detector import CpuInfo, GpuInfo, HardwareSnapshot, RamInfo
from aiad.hardware.planner import GIB
from aiad.providers.ollama_provider import ALL_LAYERS_ON_GPU, _build_body, chat

MSG = [{"role": "user", "content": "hi"}]


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for name in ("AIAD_NUM_GPU", "AIAD_NUM_THREAD"):
        monkeypatch.delenv(name, raising=False)


def _body(**kw):
    args = {"max_tokens": 10, "num_ctx": 8192, "json_mode": False, "runtime_options": None, "stream": False}
    args.update(kw)
    return _build_body("qwen3:8b", MSG, **args)


def test_every_request_asks_for_all_layers_on_the_gpu():
    assert _body()["options"]["num_gpu"] == ALL_LAYERS_ON_GPU == 999


def test_explicit_runtime_options_win():
    assert _body(runtime_options={"num_gpu": 20})["options"]["num_gpu"] == 20


@pytest.mark.parametrize(("raw", "expected"), [("12", 12), ("0", 0), ("junk", 999), ("-1", 999), ("", 999)])
def test_aiad_num_gpu_sets_the_value(monkeypatch, raw, expected):
    monkeypatch.setenv("AIAD_NUM_GPU", raw)
    assert _body()["options"]["num_gpu"] == expected


def test_auto_leaves_placement_to_ollama(monkeypatch):
    monkeypatch.setenv("AIAD_NUM_GPU", "auto")
    assert "num_gpu" not in _body()["options"]


def test_chat_sends_num_gpu_over_http():
    sent = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content))
        return httpx.Response(200, json={"message": {"content": "ok"}, "done": True})
    chat("qwen3:8b", MSG, endpoint="http://ollama", transport=httpx.MockTransport(handler))
    assert sent[0]["options"]["num_gpu"] == 999


def test_warm_load_sends_the_same_num_gpu_as_chat(monkeypatch):
    from datetime import UTC, datetime
    snap = HardwareSnapshot(taken_at=datetime.now(UTC), environment="wsl", cpu=CpuInfo(utilization_percent=5.0),
                            ram=RamInfo(total=16 * GIB, available=8 * GIB),
                            gpus=[GpuInfo(vendor="nvidia", name="RTX 5070 Ti", index=0, vram_total=12 * GIB,
                                          vram_free=11 * GIB, source="test")])
    monkeypatch.setattr(warm_mod, "snapshot", lambda: snap)
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/api/version":
            return httpx.Response(200, json={"version": "0.0-test"})
        if path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": "qwen3:8b", "digest": "d", "size": 5_225_388_164,
                                                          "details": {"parameter_size": "8B"}}]})
        if path == "/api/ps":
            return httpx.Response(200, json={"models": []})
        if path == "/api/show":
            return httpx.Response(200, json={"model_info": {}})
        calls.append(json.loads(request.content))
        return httpx.Response(200, json={"done": True})
    out = warm_mod.warm("http://127.0.0.1:11434", transport=httpx.MockTransport(handler))
    assert out["status"] == "loaded", out
    assert calls[0]["options"]["num_gpu"] == _body()["options"]["num_gpu"] == 999


def test_placement_words():
    assert gpu_placement(100, 100) == (100, None)
    assert gpu_placement(100, 62)[0] == 62
    assert "partly on main memory (62% GPU)" in gpu_placement(100, 62)[1]
    assert "main memory only (0% GPU)" in gpu_placement(100, 0)[1]
    assert gpu_placement(1000, 999)[0] == 99   # rounded down: almost all is not all
    assert gpu_placement(None, 5) == (None, None)


def test_ps_parse_flags_partial_offload_and_the_state_shows_it():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"models": [
            {"name": "qwen3:8b", "size": 8_000, "size_vram": 4_960},
            {"name": "qwen3:1.7b", "size": 2_000, "size_vram": 2_000}]})
    rows = loaded_models("http://ollama", transport=httpx.MockTransport(handler))
    assert [(r["name"], r["gpu_percent"]) for r in rows] == [("qwen3:8b", 62), ("qwen3:1.7b", 100)]
    assert rows[1]["placement_warning"] is None
    state = ModelWarmer(lambda: {}, lambda: rows).state()
    assert state["placement_warning"] == ("qwen3:8b: Local AI partly on main memory (62% GPU): answers are slower "
                                          "and it uses host RAM")


def test_all_on_gpu_has_no_warning():
    rows = [{"name": "qwen3:8b", "size": 10, "size_vram": 10, "gpu_percent": 100, "placement_warning": None}]
    assert "placement_warning" not in ModelWarmer(lambda: {}, lambda: rows).state()
