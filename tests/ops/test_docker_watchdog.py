"""T-765 (C-07): the Docker watchdog's ideas on fake `docker inspect` / disk data. No Docker is called."""
import importlib.util
import json
import os
import re
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("docker_watchdog", ROOT / "deploy" / "docker" / "watchdog.py")
wd = importlib.util.module_from_spec(spec)
spec.loader.exec_module(wd)


def row(service, status="running", health="healthy"):
    return {"Name": f"/marketmind-local-{service}-1", "Config": {"Labels": {"com.docker.compose.service": service}},
            "State": {"Status": status, "Health": {"Status": health} if health else None}}


def test_inspect_rows_are_read_with_compose_service_names():
    rows = wd.containers([row("ideas", health="unhealthy"), row("web", health=None)])
    assert rows == [{"name": "marketmind-local-ideas-1", "service": "ideas", "status": "running", "health": "unhealthy"},
                    {"name": "marketmind-local-web-1", "service": "web", "status": "running", "health": None}]


def test_one_off_run_containers_are_never_watched():
    # T-814: `docker compose run` (the nightly snapshot) carries the orchestrator's service label and healthcheck but
    # serves nothing, so it reads unhealthy. Counted as 'ideas' it would be SIGUSR1'd and restarted mid-snapshot,
    # and its count would mask (or be masked by) the real Orchestrator's, depending on inspect order.
    snap = row("ideas", health="unhealthy")
    snap["Name"] = "/marketmind-local-orchestrator-run-7c2c628c778b"
    snap["Config"]["Labels"]["com.docker.compose.oneoff"] = "True"
    live = row("ideas")
    for order in ([snap, live], [live, snap]):
        rows = wd.containers(order)
        assert [r["name"] for r in rows] == ["marketmind-local-ideas-1"]
        state = {}
        for n in range(5):
            actions, state = wd.decide(rows, state, 1000.0 + n)
            assert actions == [] and state["fails"] == {}


def test_unhealthy_is_restarted_only_after_the_fail_limit_and_the_orchestrator_is_diagnosed_first():
    rows = wd.containers([row("ideas", health="unhealthy"), row("broker")])
    state, now = {}, 1000.0
    for n in (1, 2):
        actions, state = wd.decide(rows, state, now + n, fail_limit=3, budget=3)
        assert [a["action"] for a in actions] == ["wait"] and state["fails"]["ideas"] == n
    actions, state = wd.decide(rows, state, now + 3, fail_limit=3, budget=3)
    assert actions == [{"service": "ideas", "name": "marketmind-local-ideas-1", "action": "restart",
                        "diagnose": True, "reason": "unhealthy for 3 runs"}]
    assert state["fails"]["ideas"] == 0 and state["restarts"]["ideas"] == [now + 3]


def test_the_restart_budget_hands_over_to_a_human_and_resets_after_an_hour():
    rows = wd.containers([row("trades", health="unhealthy")])
    state = {"restarts": {"trades": [100.0, 200.0, 300.0]}, "fails": {"trades": 2}}
    actions, _ = wd.decide(rows, state, 400.0, fail_limit=3, budget=3)
    assert actions[0]["action"] == "handover"
    actions, new = wd.decide(rows, state, 100.0 + 3601, fail_limit=3, budget=3)   # the oldest restart left the hour
    assert actions[0]["action"] == "restart" and actions[0]["diagnose"] is False and len(new["restarts"]["trades"]) == 3


def test_a_recovered_or_exited_container_resets_its_count_and_exited_is_only_reported():
    state = {"fails": {"broker": 2, "web": 1}}
    actions, new = wd.decide(wd.containers([row("broker"), row("web", status="exited", health=None)]), state, 1.0)
    assert new["fails"] == {} and actions == [{"service": "web", "action": "report",
                                         "reason": "container exited (exit code unknown) and Docker will not restart it "
                                                   "(restart policy unknown)"}]


def docker_row(service, status, exit_code=0, oom=False, policy="unless-stopped", finished="2026-10-23T19:27:40Z"):
    r = row(service, status=status, health=None)
    r["State"].update(ExitCode=exit_code, OOMKilled=oom, FinishedAt=finished)
    r["HostConfig"] = {"RestartPolicy": {"Name": policy, "MaximumRetryCount": 0}}
    return r


def test_live_23_oct_an_intended_stop_is_not_read_as_a_crash():
    """Live 23 Oct 19:28Z - 24 Oct 00:26Z: 299 runs said "container exited (Docker restarts it)" for six services the
    owner had stopped; Docker restarted none of them. Under restart: unless-stopped Docker restarts a crash itself, so a
    container that stays exited was stopped on purpose: action 'stopped', never an incident row, still shown as not
    running on System. Fails on the old code (action 'report' -> an incident row every run)."""
    rows = wd.containers([docker_row("trades", "exited", exit_code=0), docker_row("web", "exited", exit_code=137)])
    actions, _ = wd.decide(rows, {}, 1.0)
    assert [a["action"] for a in actions] == ["stopped", "stopped"]
    assert actions[0]["reason"].startswith("container stopped on purpose (exit code 0, stopped at 2026-10-23T19:27:40Z)")
    assert "stopped" not in wd.INCIDENT_ACTIONS
    report = {"at": "20261023T192843Z", "actions": actions, "disk": {"level": "ok"}}
    assert json.loads(wd.incident_key(report))[0] == []                    # nothing that makes an incident
    assert wd.status_body(report, interval_seconds=60)["required_failing"] == "trades web"


def test_a_crash_is_still_reported_with_its_exit_code():
    rows = wd.containers([docker_row("trades", "restarting", exit_code=1),
                          docker_row("broker", "exited", exit_code=137, oom=True),
                          docker_row("jobs", "exited", exit_code=2, policy="no")])
    actions, _ = wd.decide(rows, {}, 1.0)
    assert [a["action"] for a in actions] == ["report", "report", "report"]
    assert actions[0]["reason"] == "container crashed and Docker is restarting it (last exit code 1)"
    assert actions[1]["reason"] == "container exited: killed for running out of memory (exit code 137)"
    assert actions[2]["reason"] == ("container exited (exit code 2) and Docker will not restart it (restart policy no)")


def test_disk_levels_follow_ops_conf_thresholds():
    assert wd.disk_state(25 * wd.GIB, warn_gb=20, fail_gb=10)["level"] == "ok"
    assert wd.disk_state(15 * wd.GIB, warn_gb=20, fail_gb=10)["level"] == "warn"
    assert wd.disk_state(5 * wd.GIB, warn_gb=20, fail_gb=10) == {"level": "fail", "free_gb": 5.0, "warn_gb": 20, "fail_gb": 10}
    conf = wd.POLICY.load_conf()
    assert conf["DISK_WARN_GB"] == "60" and conf["READY_FAIL_LIMIT"] == "3" and conf["RESTART_BUDGET"] == "3"


def test_maintenance_pauses_healing_for_two_hours_only(tmp_path):
    flag = tmp_path / "maintenance"
    assert wd.maintenance_active(flag, time.time()) is False
    flag.write_text("deploy", encoding="utf-8")
    assert wd.maintenance_active(flag, time.time()) is True
    old = time.time() - 7300
    os.utime(flag, (old, old))
    assert wd.maintenance_active(flag, time.time()) is False


def test_a_dry_run_changes_nothing_and_restarts_nothing(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(wd, "inspect_project", lambda: [row("ideas", health="unhealthy")])
    monkeypatch.setattr(wd, "_docker", lambda *a, **k: calls.append(a))
    monkeypatch.setattr(wd.shutil, "disk_usage", lambda p: type("U", (), {"free": 200 * wd.GIB})())   # host disk is not under test
    state_dir = tmp_path / "watchdog"
    state_dir.mkdir()
    (state_dir / "state.json").write_text(json.dumps({"fails": {"ideas": 2}}), encoding="utf-8")
    report = wd.run(dry_run=True, data_root=tmp_path)
    assert report["actions"][0]["action"] == "restart" and report["actions"][0]["skipped"] == "dry run"
    assert calls == [] and json.loads((state_dir / "state.json").read_text(encoding="utf-8")) == {"fails": {"ideas": 2}}
    assert wd.exit_code(report) == 1


def test_a_real_run_dumps_the_orchestrator_stacks_before_the_restart(tmp_path, monkeypatch):
    calls = []

    class Done:
        returncode, stdout, stderr = 0, "log line\n", ""
    monkeypatch.setattr(wd, "inspect_project", lambda: [row("ideas", health="unhealthy")])
    monkeypatch.setattr(wd, "_docker", lambda *a, **k: calls.append(a) or Done())
    monkeypatch.setattr(wd.time, "sleep", lambda s: None)
    (tmp_path / "watchdog").mkdir()
    (tmp_path / "watchdog" / "state.json").write_text(json.dumps({"fails": {"ideas": 2}}), encoding="utf-8")
    report = wd.run(data_root=tmp_path)
    assert [c[0] for c in calls] == ["kill", "logs", "restart"] and calls[0][:3] == ("kill", "-s", "USR1")
    assert Path(report["actions"][0]["diagnostics"]).read_text(encoding="utf-8") == "log line\n"
    assert (tmp_path / "watchdog" / "incidents.jsonl").read_text(encoding="utf-8").count("\n") == 1


def test_t1276_every_real_run_writes_the_status_the_watchdog_card_reads(tmp_path, monkeypatch):
    """T-1276: the ideas Watchdog card read a WSL path and said 'the watchdog has never run' under Docker. Each
    real run now leaves <data>/watchdog/status.json (checked_at, interval, failing services); a dry run leaves none."""
    monkeypatch.setattr(wd, "inspect_project", lambda: [row("ideas"), row("trades", status="exited", health=None)])
    monkeypatch.setattr(wd.shutil, "disk_usage", lambda p: type("U", (), {"free": 200 * wd.GIB})())
    monkeypatch.setattr(wd, "read_ready", lambda name: {"ready": True, "degraded": []})   # no Docker under test
    wd.run(dry_run=True, data_root=tmp_path)
    assert not (tmp_path / "watchdog" / "status.json").exists()
    report = wd.run(data_root=tmp_path)
    body = json.loads((tmp_path / "watchdog" / "status.json").read_text(encoding="utf-8"))
    assert body["source"] == "docker" and body["required_failing"] == "trades" and body["platform"] == "warn"
    assert body["checked_at"].startswith(f"{report['at'][:4]}-{report['at'][4:6]}-{report['at'][6:8]}T")
    assert body["interval_seconds"] == 60 * int(wd.POLICY.load_conf().get("WIN_WATCHDOG_INTERVAL_MINUTES", 2))
    assert not (tmp_path / "watchdog" / "status.json.tmp").exists()


def test_the_watchdog_never_deletes_and_never_touches_brokers():
    text = (ROOT / "deploy" / "docker" / "watchdog.py").read_text(encoding="utf-8")
    for word in ("unlink(", "rmtree", "remove(", "place_order", "kite.trade", "docker rm", '"rm"', "prune"):
        assert word not in text, word
    # a bare `rm` command anywhere (word-bounded, so "warm window" in a G9 comment is not a delete)
    assert re.search(r"(?<![\w-])rm\s", text) is None, "rm "


def test_a_deploy_pauses_healing_and_the_installer_runs_the_watchdog_only():
    runner = (ROOT / "deploy" / "docker" / "Run-Docker.ps1").read_text(encoding="utf-8")
    assert "watchdog\maintenance" in runner and "Remove-Item -LiteralPath $maintenance" in runner
    installer = (ROOT / "deploy" / "docker" / "Install-DockerWatchdog.ps1").read_text(encoding="utf-8")
    assert "deploy\docker\watchdog.py" in installer and "WIN_WATCHDOG_INTERVAL_MINUTES" in installer
    assert "RunLevel Highest" not in installer and "-User SYSTEM" not in installer   # current user, no elevation


def test_t810_storage_budget_comes_from_measured_daily_growth_only():
    assert wd.storage_budget([], 100 * wd.GIB)["state"] == "UNKNOWN"
    assert wd.storage_budget([{"day": "2026-10-15", "total": 1}], 100 * wd.GIB)["state"] == "UNKNOWN"   # one sample: no guess
    mb = 2 ** 20
    samples = [{"day": "2026-10-15", "total": 1000 * mb}, {"day": "2026-10-16", "total": 1400 * mb},
               {"day": "2026-10-19", "total": 1700 * mb}]                                   # weekend: 300 MB over 3 days
    b = wd.storage_budget(samples, 100 * wd.GIB)
    assert b["peak_growth_mb_per_day"] == 400.0 and b["budget_gb"] == round(7 * 400 * mb * 1.5 / wd.GIB, 2)
    assert b["state"] == "ok" and b["covers_days"] == round(100 * wd.GIB / (400 * mb), 1)
    assert wd.storage_budget(samples, 3 * wd.GIB)["state"] == "warn"                       # free space below the budget


def test_t810_one_size_sample_per_day_is_recorded(tmp_path, monkeypatch):
    (tmp_path / "replay-data").mkdir()
    (tmp_path / "replay-data" / "a.bin").write_bytes(b"x" * 1000)
    monkeypatch.setattr(wd, "inspect_project", lambda: [])
    monkeypatch.setattr(wd.shutil, "disk_usage", lambda p: type("U", (), {"free": 200 * wd.GIB})())
    wd.run(data_root=tmp_path)
    wd.run(data_root=tmp_path)                                                              # same day: no second sample
    lines = (tmp_path / "watchdog" / "sizes.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1 and json.loads(lines[0])["folders"]["replay-data"] == 1000


def test_kernel_guard_names_a_runaway_handle_holder_and_stays_quiet_when_normal():
    """20 Oct 2026: a background `find /` held 8.88 M handles and 6.2 GB of paged pool for 5.5 h (RAM 82% off market)."""
    runaway = wd.kernel_state(int(6.23 * 1024 ** 3), 8_881_582, {"name": "find.exe", "pid": 16524, "handles": 8_881_582})
    assert runaway["level"] == "warn" and runaway["top"]["name"] == "find.exe"
    assert wd.kernel_state(int(1.35 * 1024 ** 3), 154_676) == {"level": "ok", "paged_pool_gb": 1.35, "handles": 154_676}
    assert wd.kernel_state(int(1.0 * 1024 ** 3), 2_500_000)["level"] == "warn"      # handles alone
    assert wd.kernel_state(None, None) == {"level": "unknown"}                        # not Windows / call failed
    assert wd.exit_code({"disk": {"level": "ok"}, "storage": {}, "kernel": {"level": "warn"}, "actions": []}) == 1


def test_a_healthy_container_whose_published_port_refuses_is_restarted_others_are_left_alone():
    """20 Oct 2026: after `wsl --shutdown` the live port refused from Windows while the web container reported healthy."""
    rows = [{"name": "marketmind-prod-web", "service": "web", "status": "running", "health": "healthy"},
            {"name": "marketmind-prod-ideas", "service": "ideas", "status": "running", "health": "healthy"}]
    # T-3499: on the third refusing run in a row (READY_FAIL_LIMIT), within the hourly budget
    acts = wd.port_actions(rows, {"fails": {"web:port": 2}}, 1000.0, probe=lambda port: port != wd.PROD["port"])
    assert [(a["name"], a["action"]) for a in acts] == [("marketmind-prod-web", "restart")]
    assert wd.port_actions(rows, {}, 1000.0, probe=lambda port: True) == []
    starting = [{**rows[0], "health": "starting"}]
    assert wd.port_actions(starting, {}, 1000.0, probe=lambda port: False) == []   # not yet healthy: health checks handle it


def test_t1117_a_one_day_spike_is_not_growth():
    # live 19 Oct: 81 GB for one day between 4.4 GB days made the forecast warn every minute for days
    samples = [{"day": "2026-10-18", "total": 4_200_000_000}, {"day": "2026-10-19", "total": 81_258_968_986},
               {"day": "2026-10-20", "total": 4_433_414_686}, {"day": "2026-10-21", "total": 4_608_109_335},
               {"day": "2026-10-22", "total": 4_975_354_099}]
    out = wd.storage_budget(samples, 147 * wd.GIB)
    assert out["state"] == "ok" and out["dropped_spikes"] == ["2026-10-19"]
    assert out["peak_growth_mb_per_day"] < 400
    grown = samples[:-1] + [{"day": "2026-10-22", "total": 60_000_000_000}]   # the newest jump is real growth: kept
    real = wd.storage_budget(grown, 147 * wd.GIB)
    assert "2026-10-22" not in real["dropped_spikes"] and real["state"] == "warn"


def test_p4_a_degraded_decisions_loop_becomes_one_incident_row_and_never_a_restart(tmp_path, monkeypatch):
    """Engineering review 23 Oct P4: 13:27-14:06 every ideas fast pass failed while /health/ready stayed ready. The
    ideas readiness body now names degraded loops; the watchdog reports them (incident row, Watchdog card warn)
    and never restarts a live container for it. A body without degraded loops adds nothing."""
    calls = []
    monkeypatch.setattr(wd, "inspect_project", lambda: [row("ideas")])
    monkeypatch.setattr(wd, "_docker", lambda *a, **k: calls.append(a))
    monkeypatch.setattr(wd.shutil, "disk_usage", lambda p: type("U", (), {"free": 200 * wd.GIB})())
    degraded = {"ready": True, "degraded": ["ideas_fast_pass"],
                "degraded_detail": [{"name": "ideas_fast_pass", "reason": "3 fast passes in a row failed"}]}
    report = wd.run(data_root=tmp_path, ready_reader=lambda name: degraded)
    [action] = report["actions"]
    assert action["service"] == "ideas" and action["action"] == "report" and action["degraded"] == ["ideas_fast_pass"]
    assert action["reason"] == "degraded: ideas_fast_pass (3 fast passes in a row failed)"
    assert not [c for c in calls if c and c[0] == "restart"]
    rows = (tmp_path / "watchdog" / "incidents.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(rows) == 1 and json.loads(rows[0])["actions"][0]["degraded"] == ["ideas_fast_pass"]
    status = json.loads((tmp_path / "watchdog" / "status.json").read_text(encoding="utf-8"))
    assert status["required_failing"] == "ideas" and status["platform"] == "warn"
    # one good pass later the body has no degraded loop: no action, no new incident row
    report = wd.run(data_root=tmp_path, ready_reader=lambda name: {"ready": True, "degraded": [], "degraded_detail": []})
    assert report["actions"] == []
    assert len((tmp_path / "watchdog" / "incidents.jsonl").read_text(encoding="utf-8").splitlines()) == 1
    # an unreadable body (None) or an unhealthy container is not a degraded report
    assert wd.degraded_actions("ideas", None) == []
    assert wd.ready_actions([{"name": "d", "service": "ideas", "status": "running", "health": "unhealthy"}],
                            reader=lambda n: degraded) == []
