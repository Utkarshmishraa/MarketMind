"""T-3598 (14 Nov 2026 14:59, a Saturday: `wsl --shutdown` for the 22 GB change): Docker started the app containers again
(unless-stopped) but the collector (restart "no", its own project) stayed down; SERVICE_DOWN at 15:00, charts 'Engine
bars unavailable', until `mm start -NoWait` by hand. The watchdog's start step only acts on a session morning, so a
Docker / WSL restart off a session morning left it down. Now the watchdog treats it like a PC restart: a collector
container STOPPED because Docker restarted under it is started once from its existing image (feed-up -StartOnly), on any
day; never a crash (stays an incident), never a removed one (rest / deploy), never while resting or in a deploy. Fake
docker inspect rows, fixed clocks, temp folders: no Docker, nothing launched for real. Fails on the old code: no
collector_down_with_docker / vm_restart_feed_step."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


rc = _load("rest_cycle_t3598", ROOT / "deploy" / "docker" / "rest_cycle.py")
wd = _load("watchdog_t3598", ROOT / "deploy" / "docker" / "watchdog.py")
NOW = 1_794_651_000.0   # Sat 14 Nov 2026 ~15:40 IST
SHA = "cd68eab9f"


def row(service: str, status: str, *, started: str = "", finished: str = "") -> dict:
    project = wd.FEED_PROJECT if service in wd.FEED else wd.PROJECT
    return {"Name": f"/{wd.PROJECT}-{service}",
            "Config": {"Labels": {"com.docker.compose.project": project, "com.docker.compose.service": service}},
            "State": {"Status": status, "StartedAt": started, "FinishedAt": finished,
                      "ExitCode": 255 if status != "running" else 0}}


def app_rows(started: str) -> list[dict]:
    return [row(s, "running", started=started) for s in rc.TIER1 if s not in wd.FEED]


AFTER_WSL_RESTART = app_rows("2026-11-14T09:30:30Z") + [row("collector", "exited", finished="2026-11-14T09:29:50Z")]


def _smoke(tmp_path: Path) -> Path:
    smoke = tmp_path / "deploy-smoke"
    smoke.mkdir()
    (smoke / rc.DESIRED_COLLECTOR_FILE).write_text(json.dumps({"services": {"collector": {"sha8": SHA[:8]}}}),
                                                   encoding="utf-8")
    return smoke


def _step(tmp_path, state, new, *, down_at, launched, now=NOW, **kw):
    args = dict(resting=False, maintenance=False, deploying="", morning_start=False, dry_run=False)
    args.update(kw)
    return rc.vm_restart_feed_step(state, new, now, down_at=down_at, launch=launched.append, state_dir=tmp_path,
                                   smoke_dir=_smoke(tmp_path) if not (tmp_path / "deploy-smoke").exists()
                                   else tmp_path / "deploy-smoke", **args)


def test_a_collector_stopped_by_a_docker_restart_is_told_apart_from_a_crash_and_a_rest():
    assert wd.collector_down_with_docker(AFTER_WSL_RESTART) is not None
    crash = app_rows("2026-11-14T03:00:00Z") + [row("collector", "exited", finished="2026-11-14T09:29:50Z")]
    assert wd.collector_down_with_docker(crash) is None and wd.collector_crashed(crash)
    assert wd.collector_down_with_docker(app_rows("2026-11-14T09:30:30Z")) is None          # removed: a rest / deploy
    running = app_rows("2026-11-14T09:30:30Z") + [row("collector", "running", started="2026-11-14T09:31:00Z")]
    assert wd.collector_down_with_docker(running) is None
    assert wd.collector_down_with_docker([row("collector", "exited", finished="2026-11-14T09:29:50Z")]) is None


def test_after_a_wsl_restart_the_collector_starts_once_from_its_existing_image(tmp_path):
    launched, state, new = [], {}, {}
    down_at = wd.collector_down_with_docker(AFTER_WSL_RESTART)
    out = _step(tmp_path, state, new, down_at=down_at, launched=launched)
    assert out["action"] == "start-collector", out
    assert launched == [rc.run_docker("feed-up", "-Ref", SHA[:8], "-StartOnly")]   # never a build or a recreate
    log = [json.loads(line) for line in (tmp_path / rc.REST_LOG).read_text(encoding="utf-8").splitlines()]
    assert log[-1]["event"] == "vm_restart_collector_start" and log[-1]["sha"] == SHA[:8]
    # the next watchdog runs (the same stopped container, e.g. a start that failed): never started again
    for minute in range(1, 60):
        state, new = new, {}
        out = _step(tmp_path, state, new, down_at=down_at, launched=launched, now=NOW + minute * 60)
        assert out["action"] == "none" and "already started once" in out["reason"]
    assert len(launched) == 1


def test_never_while_resting_in_a_deploy_or_when_the_morning_start_runs(tmp_path):
    down_at = wd.collector_down_with_docker(AFTER_WSL_RESTART)
    for kw, why in ((dict(resting=True), "rests for the night"), (dict(maintenance=True), "maintenance"),
                    (dict(deploying="deploy cd68eab9"), "deploy lock"), (dict(morning_start=True), "morning start")):
        launched = []
        out = _step(tmp_path, {}, {}, down_at=down_at, launched=launched, **kw)
        assert out["action"] == "none" and why in out["reason"] and launched == []
    launched = []
    assert _step(tmp_path, {}, {}, down_at=None, launched=launched)["action"] == "none" and launched == []


def test_the_watchdog_run_calls_the_step():
    src = (ROOT / "deploy" / "docker" / "watchdog.py").read_text(encoding="utf-8")
    assert "REST.vm_restart_feed_step(" in src and "collector_down_with_docker(raw)" in src
