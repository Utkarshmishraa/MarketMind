"""T-2666 (live 1-2 Nov 2026): the planned night rest was counted as 108 'docker not answering: 0 containers' incident
runs (05:46-07:48 IST). `mm rest` writes the resting marker before its `docker compose down`; a watchdog run during the
down saw the marker and containers still running and cleared it as 'started again without mm start'. Now only a
container started AFTER the marker's ``since`` ends the rest. Fixed stamps, no Docker. Fails on the old code (no
started_since_rest; the run cleared the marker whenever any container ran)."""
from __future__ import annotations

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("watchdog_t2666", ROOT / "deploy" / "docker" / "watchdog.py")
wd = importlib.util.module_from_spec(spec)
spec.loader.exec_module(wd)

MARKER = {"session": "2026-10-30", "since": "2026-11-01T10:48:20.000000+00:00", "by": "mm rest"}


def _container(service: str, started: str, status: str = "running") -> dict:
    return {"Name": f"/marketmind-prod-{service}", "Id": "abc",
            "Config": {"Labels": {"com.docker.compose.service": service}},
            "State": {"Status": status, "StartedAt": started}}


def test_containers_still_stopping_after_the_marker_keep_the_rest():
    stopping = [_container("ideas", "2026-11-01T02:19:25.066778563Z"), _container("web", "2026-11-01T02:19:36.1Z")]
    assert wd.started_since_rest(MARKER, stopping) is False


def test_a_container_started_after_the_rest_ends_it():
    again = [_container("web", "2026-11-02T02:19:36.696754121Z")]
    assert wd.started_since_rest(MARKER, again) is True


def test_no_container_and_stopped_ones_keep_the_rest():
    assert wd.started_since_rest(MARKER, []) is False
    assert wd.started_since_rest(MARKER, [_container("web", "2026-11-02T02:19:36Z", status="exited")]) is False


def test_an_unreadable_since_keeps_the_old_rule():
    assert wd.started_since_rest({"session": "x"}, [_container("web", "2026-11-01T02:19:36Z")]) is True


def test_the_run_reads_the_rule_not_any_running_container():
    text = (ROOT / "deploy" / "docker" / "watchdog.py").read_text(encoding="utf-8")
    assert 'started_since_rest(resting, raw)' in text
    assert 'if resting and any(r["status"] == "running" for r in rows)' not in text
