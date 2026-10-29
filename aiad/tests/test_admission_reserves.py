"""T-221: proportional/configurable reserves, host-side Ollama under WSL, warm reports admission, and the disk
projection is honest on a WSL virtual disk. All values SIMULATED."""
import json
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest

from aiad.core import warm as warm_mod
from aiad.hardware import detector
from aiad.hardware.detector import (
    CpuInfo,
    GpuInfo,
    HardwareSnapshot,
    RamInfo,
    detect_ollama_host,
)
from aiad.hardware.planner import GIB, Reserves, plan
from aiad.models.registry import ModelDefinition
from aiad.storage import disk
from aiad.storage.db import connect, migrate

ENV = ("AIAD_RESERVE_RAM_GIB", "AIAD_RESERVE_RAM_PERCENT", "AIAD_RESERVE_VRAM_GIB", "AIAD_MAX_CPU_PERCENT",
       "AIAD_RESERVE_HOST_RAM_GIB", "AIAD_OLLAMA_HOST", "AIAD_DISK_HOST_PATH")
QWEN8 = ModelDefinition(id="qwen3:8b", digest="d", size_bytes=int(4.9 * GIB), local_verified=True)


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for name in ENV:
        monkeypatch.delenv(name, raising=False)


def wsl_snap(total_gb=5.8, free_gb=4.5, vram_free_gb=5.2, host="unknown"):
    """The RTX 2060 machine as the 5 Oct committee saw it: a 5.8 GiB WSL VM, 6 GB GPU."""
    return HardwareSnapshot(
        taken_at=datetime.now(UTC), environment="wsl", ollama_host=host, cpu=CpuInfo(utilization_percent=5.0),
        ram=RamInfo(total=int(total_gb * GIB), available=int(free_gb * GIB)),
        gpus=[GpuInfo(vendor="nvidia", name="RTX 2060", index=0, vram_total=6 * GIB,
                      vram_free=int(vram_free_gb * GIB), source="test")],
    )


# ---- reserves ----

@pytest.mark.parametrize(("total_gb", "expected_gb"), [(5.8, 1.45), (32, 6.0), (2, 1.0), (16, 4.0)])
def test_ram_reserve_is_a_quarter_of_total_between_1_and_6_gib(total_gb, expected_gb):
    res = Reserves.for_snapshot(wsl_snap(total_gb=total_gb, free_gb=1))
    assert res.ram_bytes == pytest.approx(expected_gb * GIB, rel=0.01)
    assert res.vram_bytes == GIB and res.max_cpu_percent == 85.0 and res.host_ram_bytes == 0


def test_reserves_come_from_env_and_bad_values_fall_back(monkeypatch):
    monkeypatch.setenv("AIAD_RESERVE_RAM_GIB", "2")
    monkeypatch.setenv("AIAD_RESERVE_VRAM_GIB", "0.5")
    monkeypatch.setenv("AIAD_MAX_CPU_PERCENT", "70")
    monkeypatch.setenv("AIAD_RESERVE_HOST_RAM_GIB", "3")
    res = Reserves.for_snapshot(wsl_snap())
    assert (res.ram_bytes, res.vram_bytes, res.max_cpu_percent, res.host_ram_bytes) == (2 * GIB, GIB // 2, 70.0, 3 * GIB)
    monkeypatch.delenv("AIAD_RESERVE_RAM_GIB")
    monkeypatch.setenv("AIAD_RESERVE_RAM_PERCENT", "50")
    assert Reserves.for_snapshot(wsl_snap(total_gb=8)).ram_bytes == 4 * GIB
    for bad in ("-1", "abc", "500"):
        monkeypatch.setenv("AIAD_RESERVE_RAM_PERCENT", bad)
        monkeypatch.setenv("AIAD_MAX_CPU_PERCENT", bad)
        res = Reserves.for_snapshot(wsl_snap(total_gb=8))
        assert res.ram_bytes == 2 * GIB and res.max_cpu_percent == 85.0


def test_cold_8b_is_admitted_on_the_wsl_machine_that_used_to_refuse_everything():
    snap = wsl_snap()
    old = plan(snap, QWEN8, reserves=Reserves())          # the fixed 6 GiB reserve > the whole VM
    assert old.outcome == "reject" and "free RAM 0.0 GB" in old.reasons[0]
    new = plan(snap, QWEN8)
    assert new.outcome == "admit" and new.strategy == "hybrid"
    assert new.est_ram_bytes <= snap.ram.available - Reserves.for_snapshot(snap).ram_bytes


def test_windows_hosted_ollama_does_not_charge_the_wsl_reserve_to_a_host_offload():
    # Tight VM: 3.0 GiB free, proportional reserve 1.45 GiB leaves too little for the offload ...
    local = plan(wsl_snap(free_gb=3.0, vram_free_gb=4.5), QWEN8)
    assert local.outcome == "reject"
    # ... but the offload lands in Windows host RAM, so the WSL reserve does not apply.
    host = plan(wsl_snap(free_gb=3.0, vram_free_gb=4.5, host="windows_host"), QWEN8)
    assert host.outcome == "admit" and host.strategy == "hybrid"
    assert any("Windows host" in r for r in host.reasons)
    # A configured host reserve still applies.
    res = Reserves.for_snapshot(wsl_snap()).model_copy(update={"host_ram_bytes": 2 * GIB})
    assert plan(wsl_snap(free_gb=3.0, vram_free_gb=4.5, host="windows_host"), QWEN8, reserves=res).outcome == "reject"


def test_reject_reason_names_the_reserves():
    p = plan(wsl_snap(free_gb=1.0, vram_free_gb=1.5), QWEN8)
    assert p.outcome == "reject" and "RAM reserve 1.4 GB" in p.reasons[0] and "VRAM reserve 1.0 GB" in p.reasons[0]


# ---- where Ollama runs ----

def test_ollama_host_detection(monkeypatch):
    assert detect_ollama_host("windows") == "local" and detect_ollama_host("linux") == "local"
    assert detect_ollama_host("wsl", listening=lambda: {22, 11434}) == "local"
    assert detect_ollama_host("wsl", listening=lambda: {22, 8766}) == "windows_host"
    assert detect_ollama_host("wsl", listening=lambda: None) == "unknown"
    monkeypatch.setenv("AIAD_OLLAMA_HOST", "windows_host")
    assert detect_ollama_host("linux") == "windows_host"
    monkeypatch.setenv("AIAD_OLLAMA_HOST", "local")
    assert detect_ollama_host("wsl", listening=lambda: set()) == "local"


def test_listening_ports_parse_proc_net_tcp(tmp_path):
    table = tmp_path / "tcp"
    table.write_text(
        "  sl  local_address rem_address   st tx_queue rx_queue tr tm->when retrnsmt   uid  timeout inode\n"
        "   0: 0100007F:2CAA 00000000:0000 0A 00000000:00000000 00:00000000 00000000   999        0 1\n"
        "   1: 0100007F:223E 0100007F:9C40 01 00000000:00000000 00:00000000 00000000  1000        0 2\n",
        encoding="ascii")
    assert detector._listening_ports((table,)) == {11434}          # 0x223E is ESTABLISHED, not listening
    assert detector._listening_ports((tmp_path / "missing",)) is None


# ---- warm reports admission ----

def _ollama(calls):
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/api/version":
            return httpx.Response(200, json={"version": "0.0-test"})
        if path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": "qwen3:8b", "digest": "d", "size": int(4.9 * GIB),
                                                          "details": {"parameter_size": "8B"}}]})
        if path == "/api/ps":
            return httpx.Response(200, json={"models": []})
        if path == "/api/show":
            return httpx.Response(200, json={"model_info": {}})
        calls.append(json.loads(request.content))
        return httpx.Response(200, json={"done": True})
    return httpx.MockTransport(handler)


@pytest.mark.parametrize(("free_gb", "vram_gb", "outcome"), [(4.5, 5.2, "admit"), (0.5, 2.0, "reject")])
def test_warm_reports_the_admission_plan_and_still_loads(monkeypatch, free_gb, vram_gb, outcome):
    monkeypatch.setattr(warm_mod, "snapshot", lambda: wsl_snap(free_gb=free_gb, vram_free_gb=vram_gb))
    calls = []
    out = warm_mod.warm("http://127.0.0.1:11434", transport=_ollama(calls))
    assert out["status"] == "loaded" and out["model"] == "qwen3:8b" and calls and calls[0]["model"] == "qwen3:8b"
    assert out["admission"]["outcome"] == outcome and out["admission"]["reasons"]
    assert ("admission_override" in out) == (outcome == "reject")


def test_warm_unload_does_not_plan(monkeypatch):
    monkeypatch.setattr(warm_mod, "snapshot", lambda: wsl_snap())
    calls = []
    out = warm_mod.warm("http://127.0.0.1:11434", unload=True, transport=_ollama(calls))
    assert out["status"] == "unloaded" and "admission" not in out and calls[0]["keep_alive"] == 0


def test_warm_load_keep_alive_is_bounded_until_the_window_end(monkeypatch, tmp_path):
    """The warm load used AIAD_SESSION_KEEP_ALIVE (-1) and kept ~10 GB loaded after the close (owner, 21 Oct). G9: the
    end comes from the caller (`ai-router warm --until`), not from an AIAD clock rule. T-2206: the load keeps the
    model for the idle keep-alive only (30m), not to the end ("20700s" before)."""
    from datetime import datetime, timedelta, timezone
    monkeypatch.setattr(warm_mod, "snapshot", lambda: wsl_snap())
    monkeypatch.setenv("AIAD_SESSION_KEEP_ALIVE", "-1")
    monkeypatch.setenv("AIAD_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.delenv("AIAD_KEEP_ALIVE", raising=False)
    at_ten = datetime(2026, 10, 5, 10, 0, tzinfo=timezone(timedelta(hours=5, minutes=30)))
    calls = []
    out = warm_mod.warm("http://127.0.0.1:11434", transport=_ollama(calls), now=at_ten, until="15:45")
    assert calls[0]["keep_alive"] == warm_mod.DEFAULT_IDLE_KEEP_ALIVE == out["keep_alive"]
    out = warm_mod.warm("http://127.0.0.1:11434", transport=_ollama(calls), now=at_ten.replace(hour=15, minute=30))
    assert out["keep_alive"] == "900s"                                  # never beyond the told 15:45 end
    out = warm_mod.warm("http://127.0.0.1:11434", transport=_ollama(calls), now=at_ten + timedelta(days=1))
    assert calls[2]["keep_alive"] == warm_mod.DEFAULT_IDLE_KEEP_ALIVE   # not told about the next day: idle


# ---- disk projection on a WSL virtual disk ----

def test_virtual_disk_detection():
    assert disk.is_wsl_virtual_disk(Path("/var/lib/aiad"), "wsl", lambda p: "ext4")
    assert not disk.is_wsl_virtual_disk(Path("/mnt/c/x"), "wsl", lambda p: "9p")
    assert disk.is_wsl_virtual_disk(Path("/x"), "wsl", lambda p: None)            # unknown under WSL: virtual
    assert not disk.is_wsl_virtual_disk(Path("/x"), "linux", lambda p: "ext4")


def _report_with_traffic(tmp_path):
    conn = connect(tmp_path / "aiad.sqlite3")
    migrate(conn)
    conn.execute("INSERT INTO intelligence_requests (created_at, client, request_id, capability, priority, status, "
                 "context_json, result_json, model) VALUES (?,?,?,?,?,?,?,?,?)",
                 (datetime.now(UTC).isoformat(), "mia", "r1", "text/generate", "normal", "ok",
                  '{"prompt": "SIMULATED"}' + " " * 7000, "{}", "qwen3:8b"))
    conn.commit()
    return disk.report(tmp_path, conn, knowledge_db=tmp_path / "none.sqlite3", archive_dir=None)


def test_projection_is_unknown_on_a_virtual_disk_without_host_path(tmp_path, monkeypatch):
    monkeypatch.setattr(disk, "is_wsl_virtual_disk", lambda path: True)
    fs = next(f for f in _report_with_traffic(tmp_path)["filesystems"] if "aiad-db" in f["stores"])
    assert fs["virtual_disk"] and "days_until_full_at_request_rate" not in fs
    assert fs["projection"].startswith("unknown")


def test_projection_uses_the_windows_drive_when_configured(tmp_path, monkeypatch):
    monkeypatch.setattr(disk, "is_wsl_virtual_disk", lambda path: True)
    monkeypatch.setenv("AIAD_DISK_HOST_PATH", str(tmp_path))
    out = _report_with_traffic(tmp_path)
    fs = next(f for f in out["filesystems"] if "aiad-db" in f["stores"])
    assert fs["host"]["free"] > 0 and "projection" not in fs
    assert out["request_log_bytes_per_day"] > 0 and fs["days_until_full_at_request_rate"] > 0


def test_projection_unchanged_off_wsl(tmp_path, monkeypatch):
    monkeypatch.setattr(disk, "is_wsl_virtual_disk", lambda path: False)
    fs = next(f for f in _report_with_traffic(tmp_path)["filesystems"] if "aiad-db" in f["stores"])
    assert "virtual_disk" not in fs and fs["days_until_full_at_request_rate"] > 0


def test_warm_load_sends_the_same_num_thread_as_chat_requests(monkeypatch):
    """A different num_thread would make Ollama reload the model on the first chat after the warm load."""
    monkeypatch.setattr(warm_mod, "snapshot", lambda: wsl_snap(free_gb=4.5, vram_free_gb=5.2))
    monkeypatch.setenv("AIAD_NUM_THREAD", "6")
    calls = []
    warm_mod.warm("http://127.0.0.1:11434", transport=_ollama(calls))
    assert calls[0]["options"] == {"num_ctx": 8192, "num_thread": 6}
    calls.clear()
    warm_mod.warm("http://127.0.0.1:11434", unload=True, transport=_ollama(calls))
    assert "options" not in calls[0]
    monkeypatch.delenv("AIAD_NUM_THREAD")
    calls.clear()
    warm_mod.warm("http://127.0.0.1:11434", transport=_ollama(calls))
    assert calls[0]["options"] == {"num_ctx": 8192}
