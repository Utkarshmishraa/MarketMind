from datetime import UTC, datetime

import httpx
import pytest

from aiad.core.local_run import pick_model, run_health, run_task, validate_health
from aiad.core.types import FailureType
from aiad.hardware.detector import MIB, CpuInfo, GpuInfo, HardwareSnapshot, RamInfo
from aiad.hardware.planner import GIB, plan
from aiad.models.registry import ModelDefinition
from aiad.providers.ollama_provider import ProviderError, chat, strip_thinking
from aiad.storage.db import connect, migrate
from aiad.storage.observations import Observation, record, summary


def snap(vram_gb=None, vram_free_gb=None, ram_gb=32, ram_free_gb=None, cpu=10.0, gpus=1):
    gpu_list = []
    if vram_gb is not None:
        free = vram_gb if vram_free_gb is None else vram_free_gb
        gpu_list = [
            GpuInfo(vendor="nvidia", name="GPU", index=i, vram_total=int(vram_gb * GIB),
                    vram_free=int(free * GIB), vram_used=int((vram_gb - free) * GIB), source="test")
            for i in range(gpus)
        ]
    free_ram = ram_gb if ram_free_gb is None else ram_free_gb
    return HardwareSnapshot(
        taken_at=datetime.now(UTC), environment="windows", cpu=CpuInfo(utilization_percent=cpu),
        ram=RamInfo(total=ram_gb * GIB, available=int(free_ram * GIB)), gpus=gpu_list,
    )


def model(size_gb=4.9, resident=False, ctx=None):
    return ModelDefinition(id="qwen3:8b", digest="d1", size_bytes=int(size_gb * GIB),
                           local_verified=True, resident=resident, resident_context=ctx)


@pytest.mark.parametrize(
    ("vram", "ram", "strategy"),
    [
        (6, 16, "hybrid"),   # RTX 2060-class: 8B does not fit once reserve and KV are counted
        (8, 32, "gpu"),
        (12, 32, "gpu"),
        (24, 64, "gpu"),
        (None, 32, "cpu"),   # CPU-only degrades, does not fail
    ],
)
def test_plan_matrix_for_8b(vram, ram, strategy):
    p = plan(snap(vram, ram_gb=ram), model())
    assert p.outcome == "admit" and p.strategy == strategy


def test_plan_14b_on_small_machines():
    big = model(size_gb=9.0)
    assert plan(snap(12, ram_gb=32), big).strategy == "gpu"
    assert plan(snap(6, ram_gb=32), big).strategy == "hybrid"
    assert plan(snap(None, ram_gb=16, ram_free_gb=10), big).outcome == "reject"  # 10 - 6 reserve


def test_plan_rejects_busy_cpu_and_unknown_ram_and_unknown_size():
    # T-2451: a busy CPU refuses only a run that uses the CPU (hybrid / cpu); a model that fits in VRAM is admitted
    assert plan(snap(6, cpu=95), model()).outcome == "reject"       # hybrid
    assert plan(snap(None, cpu=95), model()).outcome == "reject"    # CPU only
    assert plan(snap(12, cpu=95), model()).strategy == "gpu"
    s = snap(12)
    s.ram.available = None
    assert plan(s, model()).outcome == "reject"
    assert plan(snap(12), ModelDefinition(id="x", local_verified=True)).outcome == "reject"


def test_plan_resident_model_reuses_without_overriding_context():
    s = snap(6, vram_free_gb=0.2)  # GPU is full because the model is already loaded
    p = plan(s, model(resident=True, ctx=4096), num_ctx=8192)
    assert p.strategy == "reuse_resident" and p.num_ctx is None
    assert "4096" in p.reasons[0]


def test_plan_does_not_pool_vram_across_gpus():
    p = plan(snap(6, gpus=2), model(size_gb=9.0), num_ctx=4096)
    assert p.strategy == "hybrid"  # each GPU alone is too small; not summed to 12 GB


def test_plan_busy_gpu_with_little_free_goes_cpu_not_hybrid():
    p = plan(snap(6, vram_free_gb=0.5, ram_gb=32), model())
    assert p.strategy == "cpu"


def ollama(chat_handler, running=None):
    def handler(request):
        path = request.url.path
        if path == "/api/version":
            return httpx.Response(200, json={"version": "0.35.1"})
        if path == "/api/tags":
            return httpx.Response(200, json={"models": [
                {"name": "qwen3:8b", "digest": "d1", "size": int(4.9 * GIB), "details": {}}]})
        if path == "/api/ps":
            return httpx.Response(200, json={"models": running if running is not None else [
                {"name": "qwen3:8b", "digest": "d1", "size": 100, "size_vram": 70,
                 "context_length": 4096}]})
        if path == "/api/show":
            # Generic fixtures have no GGUF metadata; keep optional probes out of chat handlers.
            return httpx.Response(404, json={"error": "fixture has no model metadata"})
        return chat_handler(request)
    return httpx.MockTransport(handler)


def ok_chat(content='{"status": "ok"}'):
    return lambda r: httpx.Response(200, json={
        "message": {"content": content}, "done_reason": "stop", "prompt_eval_count": 10,
        "eval_count": 5, "eval_duration": int(0.5e9), "total_duration": int(1e9),
        "load_duration": 0})


def test_strip_thinking():
    assert strip_thinking("<think>secret plan</think>\nanswer") == "answer"


def test_chat_sends_bounded_non_thinking_request_and_parses_usage():
    seen = {}

    def handler(request):
        import json
        seen.update(json.loads(request.content))
        return ok_chat("<think>x</think>hi")(request)

    res = chat("m", [{"role": "user", "content": "q"}], max_tokens=7, transport=httpx.MockTransport(handler))
    assert seen["think"] is False and seen["stream"] is False
    assert seen["options"]["num_predict"] == 7 and "num_ctx" not in seen["options"]
    assert res.content == "hi" and res.tokens_per_second == 10.0


@pytest.mark.parametrize(
    ("handler", "ftype"),
    [
        (lambda r: httpx.Response(500, text="llama runner: out of memory"), FailureType.RESOURCE_FAILURE),
        (lambda r: httpx.Response(404, text="model not found"), FailureType.ENVIRONMENT_FAILURE),
        (lambda r: httpx.Response(200, content=b"not json"), FailureType.ENVIRONMENT_FAILURE),
        (lambda r: httpx.Response(200, json={"message": {"content": 5}}), FailureType.ENVIRONMENT_FAILURE),
    ],
)
def test_chat_failure_classification(handler, ftype):
    with pytest.raises(ProviderError) as exc:
        chat("m", [], transport=httpx.MockTransport(handler))
    assert exc.value.failure_type == ftype


def test_chat_timeout_is_resource_failure_and_connect_is_environment():
    def timeout(request):
        raise httpx.ReadTimeout("slow")

    def refuse(request):
        raise httpx.ConnectError("no")

    with pytest.raises(ProviderError) as t:
        chat("m", [], transport=httpx.MockTransport(timeout))
    with pytest.raises(ProviderError) as c:
        chat("m", [], transport=httpx.MockTransport(refuse))
    assert t.value.failure_type == FailureType.RESOURCE_FAILURE
    assert c.value.failure_type == FailureType.ENVIRONMENT_FAILURE


@pytest.fixture
def conn(tmp_path):
    c = connect(tmp_path / "t.sqlite3")
    migrate(c)
    return c


def test_health_pass_is_recorded_with_validator(conn):
    r = run_health(conn, transport=ollama(ok_chat()), snap=snap(6))
    assert r.outcome == "pass" and r.validator == "json-status-ok"
    row = summary(conn)[0]
    assert (row["task_category"], row["passed"], row["failed"], row["infra_errors"]) == ("health", 1, 0, 0)


def test_health_validation_failure_is_not_model_failure(conn):
    r = run_health(conn, transport=ollama(ok_chat("hello")), snap=snap(6))
    assert r.outcome == "fail" and r.failure_type == FailureType.VALIDATION_FAILURE


def test_infrastructure_error_recorded_separately(conn):
    t = ollama(lambda r: httpx.Response(500, text="out of memory"))
    r = run_health(conn, transport=t, snap=snap(6))
    assert r.outcome == "error" and r.failure_type == FailureType.RESOURCE_FAILURE
    row = summary(conn)[0]
    assert (row["passed"], row["failed"], row["infra_errors"]) == (0, 0, 1)


def test_unvalidated_adhoc_run_makes_no_pass_claim(conn):
    r = run_task("hi", conn, transport=ollama(ok_chat("hello")), snap=snap(6))
    assert r.outcome == "completed" and r.validator is None
    row = summary(conn)[0]
    assert row["passed"] == 0 and row["unvalidated"] == 1


def test_rejected_plan_makes_no_call_and_no_cloud_fallback(conn):
    calls = []

    def spy(request):
        calls.append(request)
        return ok_chat()(request)

    r = run_task("hi", conn, transport=ollama(spy, running=[]), snap=snap(None, ram_gb=8, ram_free_gb=7))
    assert r.outcome == "rejected" and "cloud" in (r.plan.reasons[-1])
    assert calls == [] and summary(conn) == []


def test_placement_change_is_reported(conn):
    state = {"n": 0}

    def handler(request):
        if request.url.path == "/api/ps":
            state["n"] += 1
            vram = 100 if state["n"] == 1 else 70
            return httpx.Response(200, json={"models": [
                {"name": "qwen3:8b", "digest": "d1", "size": 100, "size_vram": vram,
                 "context_length": 4096}]})
        return ollama(ok_chat()).handle_request(request)

    r = run_task("hi", conn, transport=httpx.MockTransport(handler), snap=snap(6))
    assert r.message and "100% -> 70%" in r.message


def test_pick_model_prefers_resident_local_qwen_and_excludes_cloud():
    a = model(size_gb=9.0)
    a.id = "qwen3:14b"
    a.declared_capabilities = ["text", "coding"]
    b = model(resident=True)
    b.declared_capabilities = ["text", "coding"]
    cloud = model()
    cloud.id = "qwen3-coder:480b-cloud"
    cloud.local_verified = False
    cloud.declared_capabilities = ["text", "coding"]
    assert pick_model([a, b, cloud]).id == "qwen3:8b"
    assert pick_model([a, cloud]).id == "qwen3:14b"
    assert pick_model([cloud]) is None
    assert pick_model([a, b], "qwen3:14b").id == "qwen3:14b"


def _cold_models():
    out = []
    for tag, gb in (("qwen3:14b", 8.6), ("qwen3-server:latest", 8.6001), ("qwen3:8b", 4.9),
                    ("qwen2.5-coder:1.5b-base", 0.9)):
        m = model(size_gb=gb)
        m.id = tag
        m.declared_capabilities = ["text", "coding"]
        out.append(m)
    return out


@pytest.mark.parametrize(("vram", "expected"), [
    (12, "qwen3:14b"),   # RTX 5070 Ti: 14B fits; plain tag beats the alias even when the alias is a few bytes larger
    (8, "qwen3:8b"),     # 14B does not fit 8 GB after reserve, 8B does
    (6, "qwen3:8b"),     # RTX 2060: nothing fits fully -> smallest instruct Qwen (planned hybrid), never the base
    (None, "qwen3:8b"),  # CPU only
])
def test_pick_model_cold_chooses_from_hardware_and_skips_base_models(monkeypatch, vram, expected):
    monkeypatch.delenv("AIAD_PREFERRED_LOCAL_MODEL", raising=False)
    assert pick_model(_cold_models(), snap=snap(vram)).id == expected
    monkeypatch.setenv("AIAD_PREFERRED_LOCAL_MODEL", "auto")
    assert pick_model(_cold_models(), snap=snap(vram)).id == expected


def test_pick_model_configured_model_and_resident_win(monkeypatch):
    monkeypatch.setenv("AIAD_PREFERRED_LOCAL_MODEL", "qwen3:8b")
    assert pick_model(_cold_models(), snap=snap(12)).id == "qwen3:8b"  # explicit setting overrides auto
    models = _cold_models()
    models[1].resident = True
    assert pick_model(models, snap=snap(12)).id == "qwen3-server:latest"  # a resident model still wins


def test_keep_alive_comes_from_env_only_when_not_given(monkeypatch, tmp_path):
    from aiad.core.warm import DEFAULT_IDLE_KEEP_ALIVE
    from aiad.providers.ollama_provider import _build_body
    kw = dict(max_tokens=8, num_ctx=None, json_mode=False, runtime_options=None, stream=False)
    # No session end told in this data dir (else the session keep-alive applies and the test depends on the clock).
    monkeypatch.setenv("AIAD_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.delenv("AIAD_KEEP_ALIVE", raising=False)
    assert _build_body("m", [], **kw)["keep_alive"] == DEFAULT_IDLE_KEEP_ALIVE   # always bounded, never Ollama-unset
    monkeypatch.setenv("AIAD_KEEP_ALIVE", "2h")
    assert _build_body("m", [], **kw)["keep_alive"] == "2h"
    monkeypatch.setenv("AIAD_KEEP_ALIVE", "-1")                                   # never stay loaded forever
    assert _build_body("m", [], **kw)["keep_alive"] == DEFAULT_IDLE_KEEP_ALIVE
    assert _build_body("m", [], **{**kw, "runtime_options": {"keep_alive": "5m"}})["keep_alive"] == "5m"


def test_validate_health():
    assert validate_health('{"status": "ok"}')
    assert not validate_health("ok") and not validate_health('{"status": "bad"}')
    assert not validate_health("[1]")


def test_observation_store_only_records_what_it_is_given(conn):
    record(conn, Observation(model_id="m", task_category="c", outcome="pass", validator="v"))
    assert conn.execute("SELECT tokens_per_second, failure_type FROM capability_observations").fetchone() == (None, None)
    assert MIB == 1024 * 1024


def test_larger_context_on_a_loaded_model_is_a_reload_and_counts_its_own_memory():
    loaded = ModelDefinition(id="qwen3:8b", digest="d", size_bytes=int(4.9 * GIB), local_verified=True,
                             resident=True, resident_context=4096, resident_vram_bytes=int(4.4 * GIB))
    gpu_full = snap(6, vram_free_gb=0.1, ram_gb=32, ram_free_gb=16)  # the GPU looks full: the model is on it
    default = plan(gpu_full, loaded, num_ctx=8192)
    assert default.strategy == "reuse_resident" and default.num_ctx is None  # existing behavior unchanged
    reload_plan = plan(gpu_full, loaded, num_ctx=8192, allow_reload=True)
    assert reload_plan.outcome == "admit" and reload_plan.num_ctx == 8192
    assert reload_plan.strategy in {"gpu", "hybrid"} and "reloads the loaded model" in reload_plan.reasons[0]


def test_reload_is_refused_when_even_the_freed_memory_is_not_enough():
    loaded = ModelDefinition(id="big", digest="d", size_bytes=int(9.0 * GIB), local_verified=True,
                             resident=True, resident_context=4096, resident_vram_bytes=int(1 * GIB))
    tight = snap(6, vram_free_gb=0.1, ram_gb=16, ram_free_gb=8)  # 2 GB RAM left after the 6 GB reserve
    assert plan(tight, loaded, num_ctx=8192, allow_reload=True).outcome == "reject"


def test_allow_reload_does_nothing_when_the_context_is_not_larger():
    loaded = ModelDefinition(id="m", digest="d", size_bytes=int(4.9 * GIB), local_verified=True,
                             resident=True, resident_context=8192, resident_vram_bytes=int(4.4 * GIB))
    p = plan(snap(6, vram_free_gb=0.1), loaded, num_ctx=4096, allow_reload=True)
    assert p.strategy == "reuse_resident"
