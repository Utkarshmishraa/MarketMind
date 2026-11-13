"""T-3484 (review 13 Nov 2026): the collector's compose had restart: unless-stopped, so Docker itself restarted a crashed
collector, against the owner rule that a collector problem is an incident and never an automatic restart (T-2123).

Now its restart policy is "no". Nothing relied on Docker's policy for the morning start (the night rest removes the
containers; ``mm start`` runs feed-up -StartOnly); after a PC or Docker restart the watchdog's start step sees the
collector not running and starts it the same way. A collector that stopped while Docker kept running (a crash) is not
started again by the watchdog inside the change freeze: it stays an incident. Fake docker inspect rows, fixed clocks,
temp folders: no Docker, nothing launched."""
from __future__ import annotations

import importlib.util
from pathlib import Path

from stack_compose import stack_services

ROOT = Path(__file__).resolve().parents[2]


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


rc = _load("rest_cycle_t3484", ROOT / "deploy" / "docker" / "rest_cycle.py")
wd = _load("watchdog_t3484", ROOT / "deploy" / "docker" / "watchdog.py")
DAY = "2026-11-13"
WINDOW = {"day": DAY, "session": True, "verified": True, "start": "08:00", "clock": "10:30"}
NOW = 1_794_546_000.0   # 13 Nov 2026 10:30 IST


def row(service: str, status: str, *, started: str = "", finished: str = "", policy: str = "unless-stopped") -> dict:
    project = wd.FEED_PROJECT if service in wd.FEED else wd.PROJECT
    return {"Name": f"/{wd.PROJECT}-{service}",
            "Config": {"Labels": {"com.docker.compose.project": project, "com.docker.compose.service": service}},
            "State": {"Status": status, "StartedAt": started, "FinishedAt": finished, "ExitCode": 1 if status != "running" else 0,
                      "Health": {"Status": "healthy"} if status == "running" else None},
            "HostConfig": {"RestartPolicy": {"Name": policy, "MaximumRetryCount": 0}}}


def app_rows(started: str) -> list[dict]:
    return [row(s, "running", started=started) for s in rc.TIER1 if s not in wd.FEED]


def test_the_collector_compose_never_restarts_it():
    assert stack_services()["collector"]["restart"] == "no"


def test_a_collector_that_went_down_with_the_pc_is_not_a_crash():
    # PC restart at 10:00: the collector finished at shutdown, Docker started the app containers again afterwards
    raw = app_rows("2026-11-13T04:32:00Z") + [row("collector", "exited", finished="2026-11-13T04:29:00Z", policy="no")]
    assert wd.collector_crashed(raw) is False


def test_a_collector_that_stopped_while_docker_ran_is_a_crash():
    raw = app_rows("2026-11-13T02:30:00Z") + [row("collector", "exited", finished="2026-11-13T04:40:00Z", policy="no")]
    assert wd.collector_crashed(raw) is True
    # nothing of the app runs (a rest, Docker not yet up): never read as a crash; a running collector is no crash either
    assert wd.collector_crashed([row("collector", "exited", finished="2026-11-13T04:40:00Z", policy="no")]) is False
    assert wd.collector_crashed(app_rows("2026-11-13T02:30:00Z") + [row("collector", "running", started="2026-11-13T02:31:00Z")]) is False


def _rows(raw):
    return wd.containers(raw)


def test_after_a_pc_restart_in_session_the_watchdog_starts_the_collector(tmp_path):
    raw = app_rows("2026-11-13T04:32:00Z") + [row("collector", "exited", finished="2026-11-13T04:29:00Z", policy="no")]
    launched = []
    out = rc.start_step({}, {}, NOW, window=WINDOW, rested=None, rows=_rows(raw), maintenance=False, dry_run=False,
                        launch=launched.append, state_dir=tmp_path, crashed_feed=wd.collector_crashed(raw))
    assert out["action"] == "start" and launched == [rc.START_ARGV]   # mm start -> feed-up -StartOnly


def test_a_crashed_collector_in_session_is_an_incident_never_a_start(tmp_path):
    raw = app_rows("2026-11-13T02:30:00Z") + [row("collector", "exited", finished="2026-11-13T04:40:00Z", policy="no")]
    launched, state, new = [], {}, {}
    for minute in range(0, 120, 2):   # two hours of watchdog runs: never a start, never a start_failed row
        out = rc.start_step(state, new, NOW + minute * 60, window=WINDOW, rested=None, rows=_rows(raw), maintenance=False,
                            dry_run=False, launch=launched.append, state_dir=tmp_path, crashed_feed=wd.collector_crashed(raw))
        state, new = new, {}
        assert out["action"] == "none" and out["actions"] == []
    assert launched == [] and not (tmp_path / rc.REST_LOG).exists()
    # the collector's own container row is the incident (restart policy "no": Docker will not restart it)
    actions, _ = wd.decide(_rows(raw), {}, NOW)
    collector = [a for a in actions if a["service"] == "collector"]
    assert collector and collector[0]["action"] == "report" and "restart policy no" in collector[0]["reason"]


def test_the_watchdog_passes_the_crash_only_inside_the_change_freeze():
    text = (ROOT / "deploy" / "docker" / "watchdog.py").read_text(encoding="utf-8")
    block = text.split("start_note = REST.start_step(", 1)[1].split(")\n", 1)[0]
    assert "crashed_feed=freeze_held and collector_crashed(raw)" in block
