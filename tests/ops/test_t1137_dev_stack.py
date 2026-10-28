"""T-1137 (owner 20 Oct 2026: "localhost for you and production docker build for me to debug ... one login can logout
another"): Run-Docker -Stack dev is a second stack that can never touch production or its Kite session."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RUN = (ROOT / "deploy" / "docker" / "Run-Docker.ps1").read_text(encoding="utf-8-sig")
COMPOSE = (ROOT / "deploy" / "docker" / "compose.yaml").read_text(encoding="utf-8") + (ROOT / "deploy" / "docker" / "compose.feed.yaml").read_text(encoding="utf-8")   # T-2123: both projects
SERVICES = json.loads((ROOT / "deploy" / "docker" / "services.json").read_text(encoding="utf-8"))["services"]   # T-1495
ENVS = json.loads((ROOT / "deploy" / "docker" / "environments.json").read_text(encoding="utf-8"))["environments"]   # T-1575


def test_dev_stack_has_its_own_project_data_images_port_and_role():
    # T-1575: the identity of both stacks comes from deploy/docker/environments.json (one list), never a literal here
    assert "$StackEnv = Get-MmEnvironment $Stack" in RUN and "$Project = $StackEnv.name" in RUN
    assert "'--project-name', $Project" in RUN and "marketmind-local" not in RUN   # the 20 Oct switchover code is gone
    for want in ("$env:MARKETMIND_NAME_PREFIX = $StackEnv.name", "$env:MARKETMIND_IMAGE_TAG = $StackEnv.image_tag",
                 "$env:MARKETMIND_WEB_PORT = [string]$StackEnv.port", "$env:MARKETMIND_MARKET_SOURCE = $StackEnv.market_source",
                 "if (-not $StackEnv.kite_login) { $env:MARKETMIND_ROLE = 'dev' }", "$StackEnv.data_dir"):
        assert want in RUN, want
    # role dev: the server refuses Kite login, keys and token exchange (T-490); own image tag, own port, replay data
    assert ENVS["dev"] == {**ENVS["dev"], "name": "marketmind-dev", "image_tag": "dev", "port": 3000, "kite_login": False,
                           "market_source": "replay", "data_dir": "local-data/docker-dev"}
    assert ENVS["prod"]["data_dir"] != ENVS["dev"]["data_dir"] and ENVS["prod"]["image_tag"] != ENVS["dev"]["image_tag"]
    assert "$DevServices = @(Get-MmServices -Kind dev | Where-Object { $_ -in $AllServices })" in RUN   # T-1495: services.json; no jobs, no ai in dev
    assert not {s["name"] for s in SERVICES if s["dev"]} & {"jobs", "ai"}
    assert "${MARKETMIND_IMAGE_TAG:-prod}" in COMPOSE and "127.0.0.1:${MARKETMIND_WEB_PORT:-4000}:3000" in COMPOSE


def test_production_keeps_the_capture_hold_and_dev_never_finds_production_containers():
    # T-1487: the hold is computed for every production up/build/down; -AllowInSession now needs a reason inside it
    assert "if ($Action -in @('up', 'build', 'down') -and $Stack -eq 'prod') {" in RUN
    assert '"label=com.docker.compose.project=$Project"' in RUN and '--prefix $env:MARKETMIND_NAME_PREFIX' in RUN
    # T-972: containers say what they do; the prefix keeps the two stacks' names apart
    assert ENVS["prod"]["name"] != ENVS["dev"]["name"]
    for purpose in (s["name"] for s in SERVICES):
        assert f"container_name: ${{MARKETMIND_NAME_PREFIX:-marketmind-prod}}-{purpose}" in COMPOSE


def test_the_live_mirror_is_an_opt_in_read_only_add_on():
    mirror = (ROOT / "deploy" / "docker" / "compose.dev-mirror.yaml").read_text(encoding="utf-8")
    assert "MARKETMIND_MARKET_SOURCE: mirror" in mirror and "external: true" in mirror
    assert "image:" not in mirror and "volumes:" not in mirror   # adds a network and two settings, nothing else


def test_the_mirror_reaches_production_market_data_only():
    """Owner 25 Oct 2026: the dev web joins production's market-data-only network, never its whole backend (which
    holds server, decisions and trades: broker and account reads). Old behaviour: it joined marketmind-prod_backend."""
    import yaml
    mirror = yaml.safe_load((ROOT / "deploy" / "docker" / "compose.dev-mirror.yaml").read_text(encoding="utf-8"))
    compose = yaml.safe_load((ROOT / "deploy" / "docker" / "compose.yaml").read_text(encoding="utf-8"))   # the app project
    external ={k: v["name"] for k, v in mirror["networks"].items() if v.get("external")}
    assert list(external.values()) == ["marketmind-prod_market-mirror"]
    assert "marketmind-prod_backend" not in json.dumps(mirror)
    joined = [n for n in mirror["services"]["web"]["networks"] if n in external]
    assert joined == list(external)
    assert compose["networks"]["market-mirror"]["internal"] is True
    on_mirror = [n for n, s in compose["services"].items() if "market-mirror" in (s.get("networks") or [])]
    assert on_mirror == ["market-data"]
    # the dev web's market data still resolves: production's market-data container by its name on that network
    url = mirror["services"]["web"]["environment"]["INSIGHT_DATA_INTERNAL_URL"]
    assert "marketmind-prod-market-data:8004" in url
    assert "${MARKETMIND_NAME_PREFIX:-marketmind-prod}-market-data" in COMPOSE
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
