"""T-1172 (owner 21 Oct 2026, docs/CURRENT_STATE.md section 5, steps 2 and 3): services on demand.

* Tier 3 (ai; T-1225 retired its ai-web page) sits behind the compose profile 'ai': a plain `up` no longer starts it;
  `scripts/mm.ps1 ai on|off|status` starts and stops only that service through Run-Docker.ps1, from the images the last full deploy built.
  "AI off" is a normal state for the watchdog and the morning go / no-go; a deploy or rollback redeploys AI if it runs.
* Tier 1 gets memory / CPU limits of about 2x the measured peak, source in a comment (T-1417: every container has one;
  tests/ops/test_t1417_container_limits.py).
Behaviour of `mm ai` with a stubbed docker is tested on Windows by deploy/docker/tests/Test-MmAi.ps1; this checks the
compose policy and the wiring on any platform. No Docker is called."""
import importlib.util
import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
COMPOSE = ROOT / "deploy" / "docker" / "compose.yaml"
RUNNER = ROOT / "deploy" / "docker" / "Run-Docker.ps1"
LINUX_RUNNER = ROOT / "deploy" / "docker" / "run-docker.sh"
MM = ROOT / "scripts" / "mm.ps1"
COMMANDS = ROOT / "docs" / "COMMANDS.md"
AI = {"ai"}
# Peak RSS (MiB) and CPU (% of one core) of 10 459 one-minute /api/runtime samples, 14-22 Oct 2026, in
# local-data/docker/orchestrator-state/orchestrator-observability.sqlite3 (operational_reports). T-1417: decisions hit its old
# cap (2 708 MiB) and is limited by the VM, not 2x: tests/ops/test_t1417_container_limits.py checks it.
MEASURED = {"trades": (90, 26.3), "market-data": (327, 70.59), "server": (476, 7.84)}

spec = importlib.util.spec_from_file_location("docker_watchdog_t1172", ROOT / "deploy" / "docker" / "watchdog.py")
wd = importlib.util.module_from_spec(spec)
spec.loader.exec_module(wd)


def services():
    return yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))["services"]


def mib(value) -> float:
    m = re.fullmatch(r"(\d+(?:\.\d+)?)([mg])", str(value).lower())
    assert m, value
    return float(m.group(1)) * (1024 if m.group(2) == "g" else 1)


# ── tier 3: the 'ai' profile ─────────────────────────────────────────────────────────────────────────────────────────
def test_ai_services_are_only_in_the_ai_profile_and_everything_else_starts_by_default():
    svc = services()
    assert {name for name, s in svc.items() if s.get("profiles")} == AI
    assert all(svc[name]["profiles"] == ["ai"] for name in AI)


def test_no_default_service_waits_on_an_ai_service():
    # a plain `up` must not pull AI back in through depends_on
    for name, s in services().items():
        if name not in AI:
            assert not AI & set(s.get("depends_on") or {}), name


def test_run_docker_has_ai_on_and_off_that_never_build_and_never_touch_other_services():
    text = RUNNER.read_text(encoding="utf-8")
    actions = text.split("[ValidateSet('up'", 1)[1].split(")]", 1)[0]
    assert "'ai-on'" in actions and "'ai-off'" in actions
    assert "$Action -in @('up', 'build', 'down', 'snapshot', 'ai-on', 'ai-off')" in text   # the T-897 lock
    block = text.split("if ($Action -in @('ai-on', 'ai-off')) {", 1)[1].split("        return\n    }", 1)[0]
    assert "$AiServices = @('ai')" in text and "$aiProfile = @('--profile', 'ai')" in text
    assert "& docker @dockerArgs @aiProfile up --detach --no-build @AiServices" in block
    assert "& docker @dockerArgs @aiProfile rm --stop --force @AiServices" in block
    assert "docker image ls -q $image" in block            # a missing gated image is refused, never built here
    assert " build" not in block.replace("--no-build", "").replace("never builds", "")
    assert "down" not in block and "--volumes" not in block and "-v" not in block.split()


def test_a_deploy_builds_the_ai_images_and_redeploys_ai_only_when_it_is_running():
    text = RUNNER.read_text(encoding="utf-8")
    up = text.split("        'up' {", 1)[1].split("        'down'", 1)[0]
    assert "$buildProfile = if ($Stack -eq 'prod' -and ($Service.Count -eq 0 -or $aiNamed)) { $aiProfile } else { @() }" in up
    assert "& docker @dockerArgs @buildProfile build @Service" in up
    # T-1550: the one coverage rule (DeployImages.ps1 Get-MmDeployServices) decides the ai profile; mm.ps1 checks the same list
    assert "Get-MmDeployServices -AllServices $AllServices -Service $Service -AiAlways $aiAlways -AiRunning $aiRunning" in up
    assert "if (@($upServices | Where-Object { $_ -in $AiServices }).Count -gt 0) { $dockerArgs += $aiProfile }" in up
    assert up.index("$dockerArgs += $aiProfile") < up.index("@('up', '--detach', '--no-build', '--remove-orphans')")
    # AI running is read from the live project before the deploy changes anything
    helper = (RUNNER.parent / "DeployImages.ps1").read_text(encoding="utf-8-sig")
    assert '--filter "label=com.docker.compose.service=$ai"' in helper.split("function Test-MmAiRunning", 1)[1]
    assert "Test-MmAiRunning -Project $Project" in text
    assert text.index("$aiRunning = $true") < text.index("        'up' {")
    # down, build, ps and logs include the AI services (T-1575: the one-time switch from the old project is retired)
    assert "marketmind-local" not in text
    for line in ("'down' { $dockerArgs += $aiProfile + @('down', '--remove-orphans') }",
                 "'build' { $dockerArgs += $aiProfile + @('build') }",
                 "'ps' { $dockerArgs += $aiProfile + @('ps') }",
                 "'logs' { $dockerArgs += $aiProfile + @('logs', '--follow') }"):
        assert line in text, line
    token = text.split("if ($Action -eq 'aiad-token')", 1)[1].split("switch ($Action)", 1)[0]
    assert re.search(r"@aiProfile build ai\s*$", token, re.M) and token.count("@aiProfile run --rm --no-deps ai ai-router") == 2


def test_the_rollback_path_is_the_same_deploy_so_it_redeploys_running_ai_too():
    mm = MM.read_text(encoding="utf-8")
    smoke = mm.split("function DeployWithSmoke(", 1)[1].split("\n}\n", 1)[0]
    assert "Deploy $prev $service" in smoke                                   # rollback = Run-Docker -Action up
    deploy = mm.split("function Deploy(", 1)[1].split("\n}\n", 1)[0]
    assert "'-Action', 'up'" in deploy


def test_linux_runner_matches_build_ai_always_up_and_rollback_only_when_running():
    text = LINUX_RUNNER.read_text(encoding="utf-8")
    assert "compose --profile ai build" in text
    assert text.count("compose $(ai_profile) up --detach --no-build --remove-orphans") == 1   # rollback
    up = text.split("    build|up)", 1)[1].split(";;", 1)[0]
    assert up.index('profile="$(ai_profile)"') < up.index("compose $profile up --detach --no-build --remove-orphans")
    for line in ("down) compose --profile ai down --remove-orphans ;;", "ps|status) compose --profile ai ps ;;",
                 "logs) compose --profile ai logs --follow ;;"):
        assert line in text, line


def test_mm_has_ai_on_off_status_through_run_docker_and_commands_doc_lists_it():
    mm = MM.read_text(encoding="utf-8")
    block = mm.split("    'ai' {", 1)[1].split("    default {", 1)[0]
    assert "'-Action', \"ai-$act\"" in block and "Run-Docker.ps1" in block
    assert "if ($act -eq 'status') { exit (AiStatus) }" in block
    assert "Say 'usage: ai on|off|status'; exit 2" in block
    assert "ai on|off|status" in mm.split("#>", 1)[0]                         # the runner's own help
    status = mm.split("function AiStatus {", 1)[1].split("\n}\n", 1)[0]
    assert "AI is off" in status and "return 0" in status                     # off is exit 0, a normal state
    assert "| `ai on\\|off\\|status` |" in COMMANDS.read_text(encoding="utf-8")
    assert (ROOT / "deploy" / "docker" / "tests" / "Test-MmAi.ps1").is_file()   # the stubbed-docker behaviour test


# ── AI off is a normal state for the watchdog; tier 1 is checked as before ──────────────────────────────────────────
def row(service, status="running", health="healthy"):
    return {"Name": f"/marketmind-prod-{service}", "Config": {"Labels": {"com.docker.compose.service": service}},
            "State": {"Status": status, "Health": {"Status": health} if health else None}}


def test_watchdog_reads_absent_or_stopped_ai_as_off_with_no_action():
    tier1 = [row(s["name"]) for s in wd.SERVICES if s["tier"] == 1]   # T-1495: services.json
    rows = wd.containers(tier1)
    actions, _ = wd.decide(rows, {}, 1.0)
    assert actions == [] and wd.ai_state(rows) == "off"
    rows = wd.containers(tier1 + [row("ai", status="exited", health=None)])
    actions, _ = wd.decide(rows, {}, 1.0)
    assert actions == [] and wd.ai_state(rows) == "off"


def test_watchdog_still_reports_tier1_and_heals_running_ai():
    rows = wd.containers([row("decisions", status="exited", health=None)])
    assert wd.decide(rows, {}, 1.0)[0] == [{"service": "decisions", "action": "report",
                                             "reason": "container exited (exit code unknown) and Docker will not "
                                                       "restart it (restart policy unknown)"}]
    rows = wd.containers([row("ai", health="unhealthy")])
    actions, _ = wd.decide(rows, {"fails": {"ai": 2}}, 1.0)
    assert actions[0]["action"] == "restart" and wd.ai_state(rows) == "on"


# ── tier 1 limits from measured peaks ───────────────────────────────────────────────────────────────────────────────
def test_tier1_limits_exist_where_a_peak_was_measured_and_are_about_twice_it():
    svc = services()
    for name, (peak_mib, peak_cpu) in MEASURED.items():
        s = svc[name]
        assert "mem_limit" in s and "cpus" in s, name
        assert 1.9 * peak_mib <= mib(s["mem_limit"]) <= 2.3 * peak_mib, (name, s["mem_limit"])
        # about 2x the CPU peak, never below one full core (start-up imports use one core at 100%)
        assert float(s["cpus"]) >= max(1.0, 2 * peak_cpu / 100), (name, s["cpus"])


def test_each_limit_names_its_measurement_source():
    text = COMPOSE.read_text(encoding="utf-8")
    for name in MEASURED:
        block = re.split(r"\n  [a-z-]+:\n", text.split(f"\n  {name}:\n", 1)[1], maxsplit=1)[0]
        before = block.split("    mem_limit:", 1)[0]
        assert "orchestrator-observability.sqlite3" in before and "Peak RSS" in before, name
