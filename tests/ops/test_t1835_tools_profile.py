"""T-1835: the capped TOOLS container for one-off jobs (deploy/docker/compose.tools.yaml) exists beside the stack and the
TEST container and is unused: only in the `tools` profile, the decisions image, the stack's service user, no network, no
capabilities, a read-only root, capped without swap, and only an EXISTING (external) data volume. Reads files only; no
Docker is called."""
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
DOCKER = ROOT / "deploy" / "docker"
TOOLS_COMPOSE = DOCKER / "compose.tools.yaml"


def spec() -> dict:
    return yaml.safe_load(TOOLS_COMPOSE.read_text(encoding="utf-8"))


def test_tools_container_is_only_in_the_tools_profile_and_not_in_the_stack_or_the_test_file():
    services = spec()["services"]
    assert list(services) == ["tools"] and services["tools"]["profiles"] == ["tools"]
    for other in ("compose.yaml", "compose.test.yaml"):
        stack = yaml.safe_load((DOCKER / other).read_text(encoding="utf-8"))["services"]
        assert "tools" not in stack and not any("tools" in (s.get("profiles") or []) for s in stack.values()), other


def test_tools_runs_the_decisions_image_as_the_stack_user_without_network_or_privileges():
    svc = spec()["services"]["tools"]
    stack = yaml.safe_load((DOCKER / "compose.yaml").read_text(encoding="utf-8"))["services"]
    decisions_image = next(s["image"] for s in stack.values() if str(s.get("image", "")).startswith("marketmind/decisions:"))
    assert svc["image"].split(":")[0] == decisions_image.split(":")[0] and "MARKETMIND_IMAGE_TAG:?" in svc["image"]
    assert svc["user"] == "10001:10001" and svc["init"] is True
    assert svc["network_mode"] == "none" and svc["cap_drop"] == ["ALL"]
    assert svc["security_opt"] == ["no-new-privileges:true"] and svc["read_only"] is True


def test_capped_without_swap_and_only_an_existing_data_volume():
    doc = spec()
    svc = doc["services"]["tools"]
    assert svc["mem_limit"] == svc["memswap_limit"] and svc["cpus"] > 0 and svc["pids_limit"] > 0
    assert [v["source"] for v in svc["volumes"]] == ["tools-data"]
    volume = doc["volumes"]["tools-data"]
    assert volume["external"] is True and "MARKETMIND_TOOLS_VOLUME:?" in volume["name"]   # never creates a volume


def test_nothing_loads_the_tools_compose_file_yet():
    users = [p for p in (list((ROOT / "scripts").glob("*")) + list(DOCKER.glob("*.ps1")))
             if p.is_file() and "compose.tools.yaml" in p.read_text(encoding="utf-8", errors="ignore")]
    assert users == [], users
