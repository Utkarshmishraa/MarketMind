"""T-1832: the capped TEST container (deploy/docker/compose.test.yaml) exists alongside the stack and is unused.

It pins the official Playwright image to the version the web app's lock file resolves, is capped at the gate's own
memory limit with no swap, has no network, and nothing loads it yet (the gate keeps running in WSL until the owner
approves the switch). Reads files only; no Docker is called."""
import json
import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
DOCKER = ROOT / "deploy" / "docker"
TEST_COMPOSE = DOCKER / "compose.test.yaml"


def spec() -> dict:
    return yaml.safe_load(TEST_COMPOSE.read_text(encoding="utf-8"))


def ops_conf(key: str) -> str:
    text = (ROOT / "deploy" / "ops.conf").read_text(encoding="utf-8")
    return re.search(rf"^{key}=(\S+)", text, re.M).group(1)


def test_test_container_is_only_in_the_test_profile_and_not_in_the_stack():
    services = spec()["services"]
    assert list(services) == ["test"] and services["test"]["profiles"] == ["test"]
    stack = yaml.safe_load((DOCKER / "compose.yaml").read_text(encoding="utf-8"))["services"]
    assert "test" not in stack and not any("test" in (s.get("profiles") or []) for s in stack.values())


def test_image_is_the_pinned_playwright_version_of_the_web_lock_file():
    lock = json.loads((ROOT / "core" / "web" / "package-lock.json").read_text(encoding="utf-8"))
    version = lock["packages"]["node_modules/playwright"]["version"]
    assert spec()["services"]["test"]["image"] == f"mcr.microsoft.com/playwright:v{version}-noble"


def test_capped_at_the_gate_memory_limit_without_swap_and_without_network():
    svc = spec()["services"]["test"]
    cap = ops_conf("GATE_MEMORY_MAX").lower()
    assert svc["mem_limit"] == svc["memswap_limit"] == cap
    assert svc["cpus"] > 0 and svc["pids_limit"] > 0
    assert svc["network_mode"] == "none" and svc["cap_drop"] == ["ALL"]
    assert svc["user"] != "root" and svc["init"] is True


def test_nothing_loads_the_test_compose_file_yet():
    users = [p for p in (list((ROOT / "scripts").glob("*")) + list(DOCKER.glob("*.ps1")))
             if p.is_file() and "compose.test.yaml" in p.read_text(encoding="utf-8", errors="ignore")]
    assert users == [], users
