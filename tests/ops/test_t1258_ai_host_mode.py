"""T-1258 (owner 22 Oct 2026: "lets keep some ai active so it dont cause an issue for system"; "aiad can be turned on
and off based on system but on this system let them have internet access as well").

One per-host setting (local-data ai-mode / news-writer, deploy/docker/AiMode.ps1) read by Run-Docker.ps1, run-docker.sh,
scripts/mm.ps1, the watchdog and the morning check:
* always: ai starts with the stack (compose.ai-always.yaml: internet egress, small limits) and is required; `mm ai
  on|off` only warms / unloads the model, never stops the container (it writes the news).
* on-demand (default when unset): the T-1172 profile; the server writes the news.
* on-demand + news writer aiad is refused (news would stop whenever AI is off)."""
from __future__ import annotations

import importlib.util
import shutil
import subprocess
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
    (None, None, ("on-demand", "server", False)),        # a new machine: safe default
    ("always", None, ("always", "aiad", False)),         # this PC
    ("always", "server", ("always", "server", False)),   # always on, server still the writer (allowed)
    ("on-demand", "server", ("on-demand", "server", False)),
    ("on-demand", "aiad", ("on-demand", "aiad", True)),  # refused pair
    ("sometimes", None, ("on-demand", "server", True)),
    ("always", "both", ("always", "both", True)),
])
def test_the_host_setting_and_the_consistency_rule(tmp_path, mode, writer, want):
    got = host(tmp_path, mode, writer)
    assert (got["mode"], got["news_writer"], bool(got["error"])) == want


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
    for svc in ("server", "ai"):   # one writer value for both
        assert base[svc]["environment"]["MARKETMIND_NEWS_WRITER"] == "${MARKETMIND_NEWS_WRITER:-aiad}", svc


def test_run_docker_reads_the_setting_adds_the_overlay_and_never_stops_ai_on_an_always_host():
    ps1 = (DOCKER / "Run-Docker.ps1").read_text(encoding="utf-8")
    assert ". (Join-Path $PSScriptRoot 'AiMode.ps1')" in ps1 and "Resolve-AiHostMode -DataRoot $dataRoot" in ps1
    assert "$env:MARKETMIND_NEWS_WRITER = $aiHost.NewsWriter" in ps1
    assert "if ($aiAlways) { $dockerArgs += @('--file', 'compose.ai-always.yaml') }" in ps1
    assert "if ($aiAlways) { $aiRunning = $true }" in ps1
    block = ps1.split("        if ($aiAlways) {\n            # T-1258", 1)[1].split("            return\n", 1)[0]
    assert "ai-router @warmArgs" in block and "rm --stop" not in block and " up " not in block
    rule = (DOCKER / "AiMode.ps1").read_text(encoding="utf-8")
    assert "$mode -eq 'on-demand' -and $writer -eq 'aiad'" in rule and "throw" in rule


def test_mm_ai_status_reports_container_and_model_on_an_always_host():
    mm = (ROOT / "scripts" / "mm.ps1").read_text(encoding="utf-8")
    status = mm.split("function AiStatus {", 1)[1].split("\n}\n", 1)[0]
    assert "AiHostMode" in status and "ModelStatus" in status and "MISSING but required" in status
    assert "/api/ps" in mm.split("function ModelStatus {", 1)[1].split("\n}\n", 1)[0]


BASH = shutil.which("bash")


@pytest.mark.skipif(BASH is None, reason="no bash")
@pytest.mark.parametrize("mode,writer,code,want", [
    ("", "", 0, "on-demand server"), ("always", "", 0, "always aiad"), ("on-demand", "aiad", 1, "refused")])
def test_linux_runner_applies_the_same_rule(tmp_path, mode, writer, code, want):
    script = (DOCKER / "run-docker.sh").as_posix()
    state = tmp_path.as_posix()
    cmd = (f'die() {{ echo "$*"; exit 1; }}; DEPLOY_STATE="{state}"; AI_MODE="{mode}"; NEWS_WRITER="{writer}"; '
           f'eval "$(sed -n \'/^ai_host_mode() {{/,/^}}/p\' "{script}")"; ai_host_mode; '
           'echo "$MARKETMIND_AI_MODE $MARKETMIND_NEWS_WRITER"')
    out = subprocess.run([BASH, "-c", cmd], capture_output=True, text=True)
    assert out.returncode == code and want in out.stdout, out.stdout + out.stderr
