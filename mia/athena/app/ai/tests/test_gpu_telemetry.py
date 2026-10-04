import sys
from pathlib import Path

from fastapi.testclient import TestClient

REPO_ROOT = Path(__file__).resolve().parents[3]
AI_APP_ROOT = Path(__file__).resolve().parents[1]
for candidate in (REPO_ROOT, AI_APP_ROOT):
    if str(candidate) not in sys.path:
        sys.path.insert(0, str(candidate))

from src.app_factory import create_app  # noqa: E402
from src.services import hardware, ollama_client  # noqa: E402


# --- hardware.gpu_utilization -----------------------------------------------

def test_gpu_utilization_parses_nvidia_smi(monkeypatch):
    monkeypatch.setattr(hardware.shutil, "which", lambda _cmd: "/usr/bin/nvidia-smi")
    monkeypatch.setattr(hardware, "_safe_run", lambda _cmd: "17, 2252, 12282, 54")

    snap = hardware.gpu_utilization()

    assert snap["available"] is True
    assert snap["utilizationPct"] == 17.0
    assert snap["memoryUsedMb"] == 2252.0
    assert snap["memoryTotalMb"] == 12282.0
    assert snap["memoryPct"] == round(2252 / 12282 * 100, 1)
    assert snap["temperatureC"] == 54.0


def test_gpu_utilization_no_gpu(monkeypatch):
    monkeypatch.setattr(hardware.shutil, "which", lambda _cmd: None)
    assert hardware.gpu_utilization() == {"available": False}


def test_gpu_sampler_noop_without_gpu(monkeypatch):
    monkeypatch.setattr(hardware.shutil, "which", lambda _cmd: None)
    with hardware.GpuSampler() as sampler:
        pass
    assert sampler.result() == {"available": False, "samples": 0}


# --- ollama_client telemetry -------------------------------------------------

def test_record_telemetry_computes_tokens_per_sec():
    data = {
        "total_duration": 2_000_000_000,   # 2s in ns
        "load_duration": 500_000_000,
        "eval_count": 100,
        "eval_duration": 1_000_000_000,    # 1s in ns → 100 tok/s
    }
    gpu = {"available": True, "peakUtilizationPct": 88.0}
    ollama_client._record_telemetry("llama3.1:8b", data, gpu)

    tel = ollama_client.last_telemetry()
    assert tel["model"] == "llama3.1:8b"
    assert tel["durationMs"] == 2000.0
    assert tel["tokensPerSec"] == 100.0
    assert tel["gpu"]["peakUtilizationPct"] == 88.0


def test_build_options_includes_num_gpu(monkeypatch):
    monkeypatch.setattr(ollama_client, "_NUM_GPU", -1)
    opts = ollama_client._build_options(0.3, 256)
    assert opts["num_gpu"] == -1
    assert opts["temperature"] == 0.3


def test_record_usage_accumulates_by_task(monkeypatch):
    monkeypatch.setattr(ollama_client, "_USAGE_SNAPSHOT", {
        "updatedAt": None,
        "totals": {
            "requests": 0,
            "errors": 0,
            "promptTokens": 0,
            "completionTokens": 0,
            "totalTokens": 0,
            "durationMs": 0.0,
            "loadMs": 0.0,
            "maxTokensRequested": 0,
        },
        "byTask": {},
        "recent": [],
    })
    monkeypatch.setattr(ollama_client, "_persist_usage_snapshot", lambda _payload: None)

    ollama_client._record_usage(
        task="news_consolidate",
        model=["qwen3:8b","qwen3:b"],
        data={
            "prompt_eval_count": 120,
            "eval_count": 80,
            "total_duration": 1_500_000_000,
            "load_duration": 200_000_000,
        },
        max_tokens_requested=256,
        success=True,
    )

    usage = ollama_client.usage_snapshot()
    assert usage["totals"]["requests"] == 1
    assert usage["totals"]["totalTokens"] == 200
    assert usage["byTask"]["news_consolidate"]["promptTokens"] == 120
    assert usage["byTask"]["news_consolidate"]["completionTokens"] == 80
    assert usage["byTask"]["news_consolidate"]["lastModel"] == "qwen3:8b"
    assert usage["recent"][-1]["task"] == "news_consolidate"


# --- /ai/gpu-stats endpoint --------------------------------------------------

def test_gpu_stats_endpoint(monkeypatch):
    from src.controllers import news_controller

    monkeypatch.setattr(
        news_controller,
        "gpu_utilization",
        lambda: {"available": True, "utilizationPct": 42.0, "memoryUsedMb": 5000, "memoryTotalMb": 12282},
    )
    monkeypatch.setattr(
        news_controller.ollama_client,
        "last_telemetry",
        lambda: {"model": "llama3.1:8b", "tokensPerSec": 95.0, "gpu": {"peakUtilizationPct": 90.0}},
    )

    app = create_app()
    client = TestClient(app)

    response = client.get("/ai/gpu-stats")

    assert response.status_code == 200
    body = response.json()
    assert body["live"]["utilizationPct"] == 42.0
    assert body["lastInference"]["tokensPerSec"] == 95.0
    assert body["lastInference"]["gpu"]["peakUtilizationPct"] == 90.0
