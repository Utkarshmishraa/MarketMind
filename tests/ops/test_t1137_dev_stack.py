"""T-1137 (owner 20 Oct 2026: "localhost for you and production docker build for me to debug ... one login can logout
another"): Run-Docker -Stack dev is a second stack that can never touch production or its Kite session."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RUN = (ROOT / "deploy" / "docker" / "Run-Docker.ps1").read_text(encoding="utf-8-sig")
COMPOSE = (ROOT / "deploy" / "docker" / "compose.yaml").read_text(encoding="utf-8")


def test_dev_stack_has_its_own_project_data_images_port_and_role():
    assert "$Project = if ($Stack -eq 'dev') { 'marketmind-dev' } else { 'marketmind-local' }" in RUN
    assert "'--project-name', $Project" in RUN and "'--project-name', 'marketmind-local'" not in RUN
    assert "'local-data\docker-dev'" in RUN
    dev = RUN[RUN.index("$env:MARKETMIND_NAME_PREFIX = 'marketmind-dev'"):]
    dev = dev[:dev.index("} else {")]
    # role dev: the server refuses Kite login, keys and token exchange (T-490); own image tag, own port, replay data
    for want in ("MARKETMIND_ROLE = 'dev'", "MARKETMIND_IMAGE_TAG = 'devstack'", "MARKETMIND_WEB_PORT = '3400'",
                 "MARKETMIND_MARKET_SOURCE = 'replay'"):
        assert want in dev
    assert "$DevServices = @('client', 'athena', 'orchestrator', 'tracker', 'insight-data', 'signal-engine')" in RUN
    assert "${MARKETMIND_IMAGE_TAG:-dev}" in COMPOSE and "127.0.0.1:${MARKETMIND_WEB_PORT:-3300}:3000" in COMPOSE


def test_production_keeps_the_capture_hold_and_dev_never_finds_production_containers():
    assert "-not $AllowInSession -and $Stack -eq 'prod'" in RUN
    assert '"label=com.docker.compose.project=$Project"' in RUN and '"$($env:MARKETMIND_NAME_PREFIX)-web"' in RUN
    # T-972: containers say what they do; the prefix keeps the two stacks' names apart
    assert "MARKETMIND_NAME_PREFIX = 'marketmind-dev'" in RUN and "MARKETMIND_NAME_PREFIX = 'marketmind'" in RUN
    for purpose in ("web", "server", "decisions", "trades", "market-data", "live-signals", "jobs", "ai", "ai-web"):
        assert f"container_name: ${{MARKETMIND_NAME_PREFIX:-marketmind}}-{purpose}" in COMPOSE
