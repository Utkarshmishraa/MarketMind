"""T-1137 (owner 20 Oct 2026: "localhost for you and production docker build for me to debug ... one login can logout
another"): Run-Docker -Stack dev is a second stack that can never touch production or its Kite session."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RUN = (ROOT / "deploy" / "docker" / "Run-Docker.ps1").read_text(encoding="utf-8-sig")
COMPOSE = (ROOT / "deploy" / "docker" / "compose.yaml").read_text(encoding="utf-8")
SERVICES = json.loads((ROOT / "deploy" / "docker" / "services.json").read_text(encoding="utf-8"))["services"]   # T-1495


def test_dev_stack_has_its_own_project_data_images_port_and_role():
    # owner 20 Oct: the two stacks are prod and dev (production was 'marketmind-local')
    assert "$Project = if ($Stack -eq 'dev') { 'marketmind-dev' } else { 'marketmind-prod' }" in RUN
    assert "--project-name marketmind-local --file compose.yaml --profile ai down" in RUN   # one-time switchover (T-1172: + AI)
    assert "'--project-name', $Project" in RUN and "'--project-name', 'marketmind-local'" not in RUN
    assert "'local-data\docker-dev'" in RUN
    dev = RUN[RUN.index("$env:MARKETMIND_NAME_PREFIX = 'marketmind-dev'"):]
    dev = dev[:dev.index("} else {")]
    # role dev: the server refuses Kite login, keys and token exchange (T-490); own image tag, own port, replay data
    for want in ("MARKETMIND_ROLE = 'dev'", "MARKETMIND_IMAGE_TAG = 'dev'", "MARKETMIND_WEB_PORT = '3400'",
                 "MARKETMIND_MARKET_SOURCE = 'replay'"):
        assert want in dev
    assert "$DevServices = Get-MmServices -Kind dev" in RUN   # T-1495: services.json; no jobs, no ai in dev
    assert not {s["name"] for s in SERVICES if s["dev"]} & {"jobs", "ai"}
    assert "${MARKETMIND_IMAGE_TAG:-prod}" in COMPOSE and "127.0.0.1:${MARKETMIND_WEB_PORT:-3300}:3000" in COMPOSE


def test_production_keeps_the_capture_hold_and_dev_never_finds_production_containers():
    assert "-not $AllowInSession -and $Stack -eq 'prod'" in RUN
    assert '"label=com.docker.compose.project=$Project"' in RUN and '"$($env:MARKETMIND_NAME_PREFIX)-web"' in RUN
    # T-972: containers say what they do; the prefix keeps the two stacks' names apart
    assert "MARKETMIND_NAME_PREFIX = 'marketmind-dev'" in RUN and "MARKETMIND_NAME_PREFIX = 'marketmind-prod'" in RUN
    for purpose in (s["name"] for s in SERVICES):
        assert f"container_name: ${{MARKETMIND_NAME_PREFIX:-marketmind-prod}}-{purpose}" in COMPOSE


def test_the_live_mirror_is_an_opt_in_read_only_add_on():
    mirror = (ROOT / "deploy" / "docker" / "compose.dev-mirror.yaml").read_text(encoding="utf-8")
    assert "MARKETMIND_MARKET_SOURCE: mirror" in mirror and "name: marketmind-prod_backend" in mirror and "external: true" in mirror
    assert "image:" not in mirror and "volumes:" not in mirror   # adds a network and two settings, nothing else
    assert "if ($Stack -eq 'dev' -and $Mirror) {" in RUN and "'--file', 'compose.dev-mirror.yaml'" in RUN


def test_replay_default_copies_production_recordings_only_reading_production():
    block = RUN[RUN.index("T-1137 (owner decision 20 Oct: replay by default)"):]
    block = block[:block.index("Write-Host \"Dev stack: recorded sessions copied")]
    # T-946 (owner 22 Oct: live data in Docker volumes): the copy goes from production's replay volume (the D: folder
    # before the migration), mounted READ-ONLY, into the dev stack's own replay volume, inside the 'up' of the dev stack
    assert "if ($Stack -eq 'dev') {" in block and "'up' {" in RUN[:RUN.index("T-1137 (owner decision 20 Oct: replay by default)")]
    assert '"${prodSource}:/prod:ro"' in block and "cp -a /prod/" in block
    assert "/MIR" not in block and "/MOVE" not in block and "Remove-Item" not in block and "rm -r" not in block   # production is only read
    assert "backtest" not in block.split("$subs = ", 1)[1].split("\n", 1)[0]
