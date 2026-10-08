import json
import time

import httpx
import pytest

from aiad.core.local_run import run_task
from aiad.hardware.detector import MIB
from aiad.hardware.sampler import GpuPeakSampler
from aiad.providers.ollama_provider import chat
from aiad.storage.db import connect, migrate
from tests.test_phase2 import ok_chat, ollama, snap


def smi(used_mib, util):
    return f"0, GPU, 6144, {used_mib}, {6144 - used_mib}, {util}, 1.0\n"


def test_sampler_reports_peak_not_last_sample():
    seq = iter([smi(1000, 5), smi(5000, 90), smi(2000, 10)] + [smi(2000, 10)] * 50)
    s = GpuPeakSampler(runner=lambda cmd, t: next(seq), interval=0.01)
    with s:
        time.sleep(0.08)
    r = s.result()
    assert r.samples >= 3 and r.peak_vram_used_bytes == 5000 * MIB and r.peak_gpu_util_percent == 90


def test_sampler_degrades_to_no_samples_when_nvidia_smi_fails():
    def boom(cmd, t):
        raise FileNotFoundError

    s = GpuPeakSampler(runner=boom, interval=0.01)
    with s:
        pass
    r = s.result()
    assert r.samples == 0 and r.peak_vram_used_bytes is None  # unknown, never 0


def test_sampler_unknown_values_stay_none():
    s = GpuPeakSampler(runner=lambda c, t: "0, GPU, [N/A], [N/A], [N/A], [N/A], 1.0\n", interval=0.01)
    with s:
        pass
    assert s.result().peak_vram_used_bytes is None


@pytest.fixture
def conn(tmp_path):
    c = connect(tmp_path / "t.sqlite3")
    migrate(c)
    return c


def test_run_task_records_peak_usage(conn):
    seq = iter([smi(3000, 40)] * 100)
    r = run_task("hi", conn, transport=ollama(ok_chat("hello")), snap=snap(6),
                 sampler=lambda: GpuPeakSampler(runner=lambda c, t: next(seq), interval=0.01))
    assert r.outcome == "completed"
    row = conn.execute("SELECT peak_vram_bytes, peak_gpu_util_percent FROM capability_observations").fetchone()
    assert row == (3000 * MIB, 40.0)


def test_run_task_without_sampler_records_null_not_zero(conn):
    run_task("hi", conn, transport=ollama(ok_chat("hello")), snap=snap(6))
    row = conn.execute("SELECT peak_vram_bytes, peak_gpu_util_percent FROM capability_observations").fetchone()
    assert row == (None, None)


def test_runtime_options_passthrough_matches_resident_settings():
    seen = {}

    def handler(request):
        seen.update(json.loads(request.content))
        return ok_chat("x")(request)

    chat("m", [], runtime_options={"num_gpu": 99, "num_ctx": 4096, "num_batch": 512, "keep_alive": "30m"},
         transport=httpx.MockTransport(handler))
    assert seen["options"]["num_gpu"] == 99 and seen["options"]["num_batch"] == 512
    assert seen["options"]["num_ctx"] == 4096 and seen["keep_alive"] == "30m"


def test_runtime_options_reject_unknown_keys():
    for key in ("model", "format", "stream", "system", "template", "raw"):
        with pytest.raises(ValueError):
            chat("m", [], runtime_options={key: "x"}, transport=httpx.MockTransport(ok_chat("x")))


def _seen_options(monkeypatch, value, runtime_options=None):
    if value is None:
        monkeypatch.delenv("AIAD_NUM_THREAD", raising=False)
    else:
        monkeypatch.setenv("AIAD_NUM_THREAD", value)
    seen = {}

    def handler(request):
        seen.update(json.loads(request.content))
        return ok_chat("x")(request)

    chat("m", [], runtime_options=runtime_options, transport=httpx.MockTransport(handler))
    return seen["options"]


def test_num_thread_from_env_caps_cpu_threads_for_offloaded_layers(monkeypatch):
    """User 8 Oct: the off-GPU part may use up to half the CPU; AIAD_NUM_THREAD goes on every request."""
    assert _seen_options(monkeypatch, "6")["num_thread"] == 6
    assert "num_thread" not in _seen_options(monkeypatch, None)          # unset: Ollama's default
    for bad in ("", "0", "-2", "half"):
        assert "num_thread" not in _seen_options(monkeypatch, bad)
    assert _seen_options(monkeypatch, "6", {"num_thread": 3})["num_thread"] == 3   # explicit option wins
