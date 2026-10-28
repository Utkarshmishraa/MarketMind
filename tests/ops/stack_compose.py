"""T-2123: the stack's compose services for the ops tests, in ONE reader: the app project (deploy/docker/compose.yaml)
plus the collector's own project (deploy/docker/compose.feed.yaml). Same network and volumes, two projects."""
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
DOCKER = ROOT / "deploy" / "docker"


def app_compose() -> dict:
    return yaml.safe_load((DOCKER / "compose.yaml").read_text(encoding="utf-8"))


def feed_compose() -> dict:
    return yaml.safe_load((DOCKER / "compose.feed.yaml").read_text(encoding="utf-8"))


def stack_services() -> dict:
    """service name -> its compose definition, from both projects."""
    return {**app_compose()["services"], **feed_compose()["services"]}


def stack_text() -> str:
    """Both compose files' text (the text-level contract checks)."""
    return (DOCKER / "compose.yaml").read_text(encoding="utf-8") + "\n" + (DOCKER / "compose.feed.yaml").read_text(encoding="utf-8")
