import json
import sqlite3

import httpx
from fastapi.testclient import TestClient

from aiad.api.app import create_app
from aiad.hardware import detector
from aiad.hardware.planner import OVERHEAD_BYTES, estimated_need
from aiad.models.registry import build_registry
from aiad.providers.ollama_discovery import MAX_SHOW_RESPONSE_BYTES, discover
from aiad.security.env import build_child_env
from aiad.security.redact import REDACTED, redact
from aiad.storage.db import MIGRATIONS, connect, migrate

SMI = "0, NVIDIA GeForce RTX 2060, 6144, 5828, 316, 12, 610.47\n"


def _runner(cmd, timeout):
    if cmd == ["nvidia-smi"]:
        return "| NVIDIA-SMI 610.47   Driver Version: 610.47   CUDA Version: 13.2 |"
    return SMI


def test_snapshot_parses_gpu_and_cuda():
    s = detector.snapshot(_runner, cpu_sample_seconds=0)
    assert s.gpus[0].vram_total == 6144 * detector.MIB
    assert s.gpus[0].cuda_driver_version == "13.2"
    assert s.ram.total and s.cpu.logical_cores


def test_snapshot_without_nvidia_reports_unknown_not_zero():
    def boom(cmd, timeout):
        raise FileNotFoundError

    s = detector.snapshot(boom, cpu_sample_seconds=0)
    assert s.gpus == [] and any("nvidia" in m for m in s.missing)


def test_multi_gpu_parsing():
    gpus = detector.parse_nvidia_smi("0, A, 8192, 1, 8191, 0, 1\n1, B, 4096, 1, 4095, 0, 1\n")
    assert [g.index for g in gpus] == [0, 1]


def _ollama(handler):
    return httpx.MockTransport(handler)


def _ok(request):
    p = request.url.path
    if p == "/api/version":
        return httpx.Response(200, json={"version": "0.35.1"})
    if p == "/api/tags":
        return httpx.Response(200, json={"models": [
            {"name": "qwen3:8b", "digest": "abc", "size": 5, "details": {"quantization_level": "Q4_K_M"}},
            {"name": "gpt-oss:120b-cloud", "digest": "def", "size": 1, "details": {}},
        ]})
    return httpx.Response(200, json={"models": [{"name": "qwen3:8b", "digest": "abc", "size_vram": 4}]})


def test_discovery_and_registry_flags_cloud_and_resident():
    d = discover(transport=_ollama(_ok))
    assert d.status == "ok" and d.version == "0.35.1"
    reg = {m.id: m for m in build_registry(d)}
    assert reg["qwen3:8b"].resident and reg["qwen3:8b"].local_verified
    assert not reg["gpt-oss:120b-cloud"].local_verified
    assert reg["qwen3:8b"].verified_capabilities == []


def test_loopback_show_metadata_flows_through_registry_into_memory_estimate():
    # Deliberately use a tag absent from KV_BYTES_BY_PREFIX so this fails without /api/show.
    tag = "custom-qwen-hybrid:latest"
    info = {
        "general.architecture": "qwen3.5",
        "qwen3.5.block_count": 32,
        "qwen3.5.full_attention_interval": 4,
        "qwen3.5.attention.head_count": 16,
        "qwen3.5.attention.head_count_kv": 4,
        "qwen3.5.attention.key_length": 256,
        "qwen3.5.attention.value_length": 256,
    }
    seen = []

    def handler(request):
        seen.append((request.method, request.url.path))
        if request.url.path == "/api/version":
            return httpx.Response(200, json={"version": "0.35.1"})
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": tag, "digest": "abc", "size": 8 * 1024**3,
                                                            "details": {}}]})
        if request.url.path == "/api/ps":
            return httpx.Response(200, json={"models": []})
        if request.url.path == "/api/show":
            assert request.method == "POST"
            assert json.loads(request.content) == {"model": tag, "verbose": False}
            return httpx.Response(200, json={"model_info": info})
        raise AssertionError(f"unexpected Ollama path: {request.url.path}")

    disc = discover(transport=_ollama(handler), include_gguf=True)
    model = build_registry(disc)[0]
    assert ("POST", "/api/show") in seen
    assert estimated_need(model, 4096) == model.size_bytes + 128 * 1024**2 + OVERHEAD_BYTES


def test_gguf_show_includes_running_model_and_prioritizes_preferred_under_cap():
    from aiad.providers.ollama_discovery import MAX_SHOW_REQUESTS

    tags = [
        {"name": f"model-{index:02d}", "digest": f"digest-{index:02d}",
         "size": (index + 1) * 1024, "details": {}}
        for index in range(MAX_SHOW_REQUESTS + 4)
    ]
    requested = [f"model-{MAX_SHOW_REQUESTS + 3:02d}"]
    active = f"model-{MAX_SHOW_REQUESTS + 2:02d}"
    show_tags = []

    def handler(request):
        if request.url.path == "/api/version":
            return httpx.Response(200, json={"version": "0.35.1"})
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": tags})
        if request.url.path == "/api/ps":
            return httpx.Response(200, json={"models": [{"name": active, "digest": f"digest-{MAX_SHOW_REQUESTS + 2:02d}"}]})
        if request.url.path == "/api/show":
            show_tags.append(json.loads(request.content)["model"])
            return httpx.Response(200, json={"model_info": {"general.architecture": "test"}})
        raise AssertionError(f"unexpected Ollama path: {request.url.path}")

    result = discover(
        transport=_ollama(handler), include_gguf=True, preferred_tags=requested,
    )
    assert result.status == "ok"
    assert len(show_tags) == MAX_SHOW_REQUESTS
    assert show_tags[:2] == [requested[0], active]
    assert f"model-{MAX_SHOW_REQUESTS - 2:02d}" not in show_tags


def test_gguf_show_includes_running_model_over_new_admission_weight_bound():
    tag = "resident-model:latest"
    shown = []

    def handler(request):
        if request.url.path == "/api/version":
            return httpx.Response(200, json={"version": "0.35.1"})
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [
                {"name": tag, "digest": "resident-digest", "size": 8 * 1024**3, "details": {}}
            ]})
        if request.url.path == "/api/ps":
            return httpx.Response(200, json={"models": [
                {"name": tag, "digest": "resident-digest", "size": 8 * 1024**3}
            ]})
        if request.url.path == "/api/show":
            shown.append(json.loads(request.content)["model"])
            return httpx.Response(200, json={"model_info": {"general.architecture": "test"}})
        raise AssertionError(f"unexpected Ollama path: {request.url.path}")

    result = discover(
        transport=_ollama(handler), include_gguf=True, max_model_weight_bytes=1024,
    )
    assert result.status == "ok"
    assert shown == [tag]


def test_gguf_show_malformed_and_oversize_responses_keep_fallback():
    tag = "custom-unmeasured:latest"
    for body in (b"{not-json", b" " * (MAX_SHOW_RESPONSE_BYTES + 1)):
        def handler(request):
            if request.url.path == "/api/version":
                return httpx.Response(200, json={"version": "0.35.1"})
            if request.url.path == "/api/tags":
                return httpx.Response(200, json={"models": [{"name": tag, "size": 4096, "details": {}}]})
            if request.url.path == "/api/ps":
                return httpx.Response(200, json={"models": []})
            if request.url.path == "/api/show":
                return httpx.Response(200, content=body)
            raise AssertionError(f"unexpected Ollama path: {request.url.path}")

        result = discover(transport=_ollama(handler), include_gguf=True)
        assert result.status == "ok"
        assert result.installed[0].gguf_metadata is None


def test_discovery_unreachable_has_actionable_error():
    def refuse(request):
        raise httpx.ConnectError("no")

    d = discover(transport=_ollama(refuse))
    assert d.status == "unreachable" and "cloud fallback" in d.error


def test_discovery_malformed_json():
    d = discover(transport=_ollama(lambda r: httpx.Response(200, content=b"not json")))
    assert d.status == "error"


def test_child_env_strips_secrets():
    env = build_child_env(source={"PATH": "x", "ANTHROPIC_API_KEY": "sk-secret", "OPENAI_API_KEY": "k"})
    assert env == {"PATH": "x"}


def test_redaction():
    text = "Authorization: Bearer abcdef123456\nAPI_KEY=hunter2hunter2\npostgres://u:p4ss@h/db\nsk-abcdefghijklmnopqrstuv"
    out = redact(text)
    for leaked in ("abcdef123456", "hunter2", "p4ss", "sk-abcdefghijklmnop"):
        assert leaked not in out
    assert REDACTED in out


def test_migrations_idempotent(tmp_path):
    conn = connect(tmp_path / "t.sqlite3")
    newest = max(version for version, _sql in MIGRATIONS)
    assert migrate(conn) == newest and migrate(conn) == newest
    conn.execute("SELECT * FROM meta")
    conn.close()
    assert isinstance(sqlite3.sqlite_version, str)


def test_api_requires_token_host_and_origin():
    c = TestClient(create_app("tok"), base_url="http://127.0.0.1:8765")
    assert c.get("/v1/hardware").status_code == 401
    assert c.get("/v1/hardware", headers={"X-AIAD-Token": "bad"}).status_code == 401
    assert c.get("/v1/hardware", headers={"X-AIAD-Token": "tok", "Origin": "http://evil.example"}).status_code == 403
    assert c.get("/v1/hardware", headers={"X-AIAD-Token": "tok", "Host": "evil.example"}).status_code == 403
    r = c.get("/v1/hardware", headers={"X-AIAD-Token": "tok"})
    assert r.status_code == 200 and "cpu" in json.loads(r.text)


def test_child_env_keeps_program_files_for_nvml():
    env = build_child_env(source={"ProgramFiles": "/pf", "AWS_SECRET_ACCESS_KEY": "x"})
    assert env == {"ProgramFiles": "/pf"}


def test_cuda_version_new_driver_wording():
    out = "| NVIDIA-SMI 610.47  KMD Version: 610.47  CUDA UMD Version: 13.3 |"
    assert detector._cuda_version(lambda c, t: out) == "13.3"


def test_discovery_is_read_only_and_bounded():
    seen = []

    def handler(request):
        seen.append((request.method, request.url.path))
        return _ok(request)

    discover(transport=_ollama(handler))
    assert {m for m, _ in seen} == {"GET"}
    assert {p for _, p in seen} <= {"/api/version", "/api/tags", "/api/ps"}


def test_doctor_warns_on_non_loopback_endpoint(monkeypatch):
    from aiad.core import doctor

    monkeypatch.setattr(doctor, "snapshot", lambda: detector.snapshot(_runner, 0))
    monkeypatch.setattr(
        doctor, "discover", lambda endpoint: discover(endpoint, transport=_ollama(_ok))
    )
    report = doctor.run_doctor("http://192.168.1.50:11434")
    assert any("not loopback" in w for w in report.warnings)
    assert not any("not loopback" in w for w in doctor.run_doctor().warnings)


def test_cli_doctor_exit_codes(monkeypatch):
    from typer.testing import CliRunner

    from aiad.cli import main

    def refuse(request):
        raise httpx.ConnectError("no")

    for handler, code in ((_ok, 0), (refuse, 1)):
        monkeypatch.setattr(
            main, "run_doctor", lambda endpoint, h=handler: _report(h)
        )
        result = CliRunner().invoke(main.app, ["doctor"])
        assert result.exit_code == code, result.output
        assert "Ollama" in result.output


def _report(handler):
    from aiad.core.doctor import DoctorReport

    disc = discover(transport=_ollama(handler))
    return DoctorReport(
        hardware=detector.snapshot(_runner, 0), ollama=disc, models=build_registry(disc)
    )


def test_discovery_malformed_shapes_become_error_not_exception():
    for body in ([], {"models": "x"}, {"models": [1, 2]}):
        d = discover(transport=_ollama(lambda r, b=body: httpx.Response(200, json=b)))
        assert d.status == "error" and d.error
    d = discover(transport=_ollama(lambda r: httpx.Response(200, json={"version": 5, "models": []})))
    assert d.version is None


def test_remote_endpoint_models_are_not_local_verified():
    seen = []

    def handler(request):
        seen.append(request.url.path)
        return _ok(request)

    d = discover("http://192.168.1.50:11434", transport=_ollama(handler), include_gguf=True)
    assert not d.loopback
    # GGUF probing is local-only; remote endpoints never receive /api/show requests.
    assert "/api/show" not in seen
    assert not any(m.local_verified for m in build_registry(d))


def test_gpu_name_with_comma_parses_correctly():
    g = detector.parse_nvidia_smi('0, "NVIDIA RTX, Test", 8192, 1, 8191, 0, 1\n')[0]
    assert g.name == "NVIDIA RTX, Test" and g.vram_total == 8192 * detector.MIB


def test_child_env_extra_rejects_secret_like_names():
    import pytest

    for name in ("ANTHROPIC_API_KEY", "GH_TOKEN", "db_password", "AUTHORIZATION"):
        with pytest.raises(ValueError):
            build_child_env({name: "x"}, source={})
    assert build_child_env({"AIAD_MODE": "x"}, source={}) == {"AIAD_MODE": "x"}


def test_health_warnings_are_redacted(monkeypatch):
    from aiad.api import app as api_app
    from aiad.core.doctor import DoctorReport

    rep = _report(_ok)
    rep.warnings.append("probe failed password=hunter2hunter2")
    monkeypatch.setattr(api_app, "run_doctor", lambda: rep)
    c = TestClient(create_app("tok"), base_url="http://127.0.0.1:8765")
    body = c.get("/v1/health", headers={"X-AIAD-Token": "tok"}).text
    assert "hunter2" not in body and DoctorReport


def test_discovery_non_object_details_is_error():
    for tags in ({"models": [{"name": "a", "details": "oops"}]}, {"models": [{"name": "a", "details": [1]}]}):
        d = discover(transport=_ollama(lambda r, b=tags: httpx.Response(200, json=b)))
        assert d.status == "error"


def test_child_env_extra_cannot_bypass_allowlist():
    import pytest

    for name in ("LD_PRELOAD", "NODE_OPTIONS", "PYTHONPATH", "PATH", "HTTPS_PROXY"):
        with pytest.raises(ValueError):
            build_child_env({name: "x"}, source={"PATH": "/bin"})
    assert build_child_env({"AIAD_MODE": "x"}, source={}) == {"AIAD_MODE": "x"}
