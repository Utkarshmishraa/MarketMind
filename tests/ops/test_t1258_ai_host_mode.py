"""T-1258 (owner 22 Oct 2026: "lets keep some ai active so it dont cause an issue for system"; "aiad can be turned on
and off based on system but on this system let them have internet access as well").

One per-host setting (local-data ai-mode, deploy/docker/AiMode.ps1) read by Run-Docker.ps1, scripts/mm.ps1, the
watchdog and the morning check:
* always: ai starts with the stack (compose.ai-always.yaml: internet egress, small limits) and is required; `mm ai
  on|off` only warms / unloads the model, never stops the container (it writes the news).
* on-demand (default when unset): the T-1172 profile; news is written while AI runs.
T-1257: the AI app is the one news writer; the news-writer setting is deleted (a leftover file is ignored)."""
from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
DOCKER = ROOT / "deploy" / "docker"
spec = importlib.util.spec_from_file_location("docker_watchdog_t1258", DOCKER / "watchdog.py")
wd = importlib.util.module_from_spec(spec)
spec.loader.exec_module(wd)


def host(tmp_path, mode=None, writer=None):
    if mode is not None:
        (tmp_path / "ai-mode").write_text(mode, encoding="utf-8")
    if writer is not None:
        (tmp_path / "news-writer").write_text(writer, encoding="utf-8")
    return wd.ai_host_mode(tmp_path)


@pytest.mark.parametrize("mode,writer,want", [
    (None, None, ("on-demand", False)),        # a new machine: safe default
    ("always", None, ("always", False)),       # this PC
    ("on-demand", "aiad", ("on-demand", False)),   # a leftover news-writer file is ignored (T-1257)
    ("always", "server", ("always", False)),
    ("sometimes", None, ("on-demand", True)),
])
def test_the_host_setting(tmp_path, mode, writer, want):
    got = host(tmp_path, mode, writer)
    assert (got["mode"], bool(got["error"])) == want and "news_writer" not in got


def rows(*services, status="running"):
    return [{"name": f"marketmind-prod-{s}", "service": s, "status": status, "health": "healthy"} for s in services]


TIER1 = tuple(s["name"] for s in wd.SERVICES if s["tier"] == 1)   # T-1495: services.json


def test_watchdog_requires_ai_only_on_an_always_host(tmp_path):
    assert wd.on_demand_services(tmp_path) == {"ai"}
    actions, _ = wd.decide(rows(*TIER1), {}, 1.0, on_demand=wd.on_demand_services(tmp_path))
    assert actions == []                                               # on demand: AI off is normal
    host(tmp_path, "always")
    assert wd.on_demand_services(tmp_path) == set()
    actions, _ = wd.decide(rows(*TIER1), {}, 1.0, on_demand=set())
    assert [(a["service"], a["action"]) for a in actions] == [("ai", "report")]   # missing = reported
    stopped = rows(*TIER1) + rows("ai", status="exited")
    actions, _ = wd.decide(stopped, {}, 1.0, on_demand=set())
    assert [(a["service"], a["action"]) for a in actions] == [("ai", "report")]


def test_always_overlay_gives_ai_internet_egress_and_small_limits():
    overlay = yaml.safe_load((DOCKER / "compose.ai-always.yaml").read_text(encoding="utf-8"))
    ai = overlay["services"]["ai"]
    assert set(ai["networks"]) == {"backend", "ollama-egress", "ai-egress"}
    assert overlay["networks"]["ai-egress"].get("internal") is not True     # outbound internet for the news feeds
    assert "mem_limit" not in ai and "cpus" not in ai   # T-1417: the one limit is in compose.yaml, for both AI modes
    text = (DOCKER / "compose.ai-always.yaml").read_text(encoding="utf-8")
    assert "cannot filter by domain" in text
    base = yaml.safe_load((DOCKER / "compose.yaml").read_text(encoding="utf-8"))["services"]
    assert base["ai"]["profiles"] == ["ai"] and "ai-egress" not in base["ai"]["networks"]   # on-demand stays as T-1172
    assert base["ai"]["mem_limit"] and float(base["ai"]["cpus"]) <= 1.0   # small: the model runs in Ollama on Windows
    for svc in ("broker", "ai"):   # T-1257: no writer switch in either service's environment
        assert "MARKETMIND_NEWS_WRITER" not in base[svc]["environment"], svc


def test_run_docker_reads_the_setting_adds_the_overlay_and_never_stops_ai_on_an_always_host():
    ps1 = (DOCKER / "Run-Docker.ps1").read_text(encoding="utf-8")
    assert ". (Join-Path $PSScriptRoot 'AiMode.ps1')" in ps1 and "Resolve-AiHostMode -DataRoot $dataRoot" in ps1
    assert "if ($aiAlways) { $dockerArgs += @('--file', 'compose.ai-always.yaml') }" in ps1
    assert "if ($aiAlways) { $aiRunning = $true }" in ps1
    # T-3495 (owner 13 Nov 2026): with the stack up an always host still only loads / unloads the model; the container
    # is started or stopped only while it rests with the stack (AiMode.ps1 Get-MmAiSwitch, Test-AiSwitch.ps1)
    block = ps1.split("        if ($aiSwitch -eq 'model') {\n            # T-1258", 1)[1].split("            return\n", 1)[0]
    assert "ai-router @warmArgs" in block and "rm --stop" not in block and " up " not in block
    rule = (DOCKER / "AiMode.ps1").read_text(encoding="utf-8")
    assert "news-writer" not in rule.split("function Resolve-AiHostMode", 1)[1].split("\n}", 1)[0]


def test_mm_ai_status_reports_container_and_model_on_an_always_host():
    mm = (ROOT / "scripts" / "mm.ps1").read_text(encoding="utf-8")
    status = mm.split("function AiStatus {", 1)[1].split("\n}\n", 1)[0]
    assert "AiHostMode" in status and "ModelStatus" in status and "MISSING but required" in status
    assert "/api/ps" in mm.split("function ModelStatus {", 1)[1].split("\n}\n", 1)[0]
