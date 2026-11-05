"""4 Nov 2026 21:35 IST: an agent's ad-hoc `docker run --rm marketmind/jobs:prod` (a backtest variant) while the stack
rested for the night cleared the resting marker and wrote "jobs recreated" and "ai container missing (run a deploy)"
incident rows. Root cause: compose bakes com.docker.compose.project/service into the IMAGE labels, so the watchdog's
project filter matched any container of that image. Only Compose stamps its containers with a container-number.
Fails on the old code: the ad-hoc container was counted and the marker read as "started again"."""
from __future__ import annotations

import importlib.util
import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("watchdog_adhoc", ROOT / "deploy" / "docker" / "watchdog.py")
wd = importlib.util.module_from_spec(spec)
spec.loader.exec_module(wd)

IMAGE_LABELS = {"com.docker.compose.project": "marketmind-prod", "com.docker.compose.service": "jobs",
                "com.docker.compose.version": "5.6.0"}
ADHOC = {"Id": "adhoc", "Name": "/infallible_einstein", "Config": {"Labels": dict(IMAGE_LABELS)},
         "State": {"Status": "running", "StartedAt": "2026-11-04T16:05:41Z"}}
SERVICE = {"Id": "svc", "Name": "/marketmind-prod-jobs",
           "Config": {"Labels": {**IMAGE_LABELS, "com.docker.compose.container-number": "1",
                                 "com.docker.compose.config-hash": "abc", "com.docker.compose.oneoff": "False"}},
           "State": {"Status": "running", "StartedAt": "2026-11-05T02:30:00Z"}}
MARKER = {"session": "2026-11-04", "since": "2026-11-04T11:41:58+00:00"}


def test_an_adhoc_run_of_a_service_image_is_not_a_service_container():
    assert wd.compose_made([ADHOC, SERVICE]) == [SERVICE]
    assert wd.containers(wd.compose_made([ADHOC])) == []


def test_an_adhoc_run_never_reads_as_the_stack_started_again():
    assert wd.started_since_rest(MARKER, wd.compose_made([ADHOC])) is False
    assert wd.started_since_rest(MARKER, wd.compose_made([ADHOC, SERVICE])) is True


def test_inspect_project_drops_adhoc_containers(monkeypatch):
    def docker(*args, timeout=60):
        if args[0] == "ps":
            return subprocess.CompletedProcess(args, 0, "adhoc svc\n" if "marketmind-prod" in args[-1] and
                                               not args[-1].endswith("-feed") else "", "")
        return subprocess.CompletedProcess(args, 0, json.dumps([ADHOC, SERVICE]), "")

    monkeypatch.setattr(wd, "_docker", docker)
    assert [c["Id"] for c in wd.inspect_project()] == ["svc"]
