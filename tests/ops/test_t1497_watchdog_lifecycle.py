"""T-1497: the Docker watchdog records a deploy's recreation as such (not a crash), notices a Docker stall once, and
writes one row with a count for an ongoing condition instead of one row per run. Fake `docker inspect`, no Docker."""
import importlib.util
import json
import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("watchdog_t1497", ROOT / "deploy" / "docker" / "watchdog.py")
wd = importlib.util.module_from_spec(spec)
spec.loader.exec_module(wd)
TIER1 = [s["name"] for s in wd.SERVICES if s["tier"] == 1]


def inspect_row(service, cid=None, status="running", health="healthy", restarts=0, image=None):
    return {"Id": cid or f"orig-{service}"[:12].ljust(12, "0") + "abcdef", "Name": f"/marketmind-prod-{service}",
            "RestartCount": restarts, "Config": {"Image": image or f"marketmind/{service}:prod",
                                                 "Labels": {"com.docker.compose.service": service, "com.docker.compose.container-number": "1"}},
            "State": {"Status": status, "StartedAt": "2026-10-23T10:00:00Z", "Health": {"Status": health} if health else None}}


def stack(**over):
    return [over.get(s) or inspect_row(s) for s in TIER1]


def quiet(monkeypatch, inspect):
    """inspect: a callable returning this run's inspect rows (or None = Docker not answering)."""
    monkeypatch.setattr(wd, "inspect_project", inspect)
    monkeypatch.setattr(wd.shutil, "disk_usage", lambda p: type("U", (), {"free": 200 * wd.GIB})())
    monkeypatch.setattr(wd, "read_ready", lambda name: {"ready": True, "degraded": []})
    monkeypatch.setattr(wd, "storage_budget", lambda samples, free: {"state": "ok", "samples": 0})
    monkeypatch.setattr(wd, "warm_step", lambda *a, **k: {"action": "none", "reason": "not under test"})
    monkeypatch.setattr(wd, "_docker", lambda *a, **k: (_ for _ in ()).throw(AssertionError(f"docker called: {a}")))


def incidents(root):
    path = root / "watchdog" / "incidents.jsonl"
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []


def test_watchdog_seven_recreations_give_seven_rows_naming_the_image(tmp_path, monkeypatch):
    runs = iter([stack()] + [stack(ideas=inspect_row("ideas", cid=f"new{i:09d}", image=f"marketmind/ideas:sha{i}"))
                             for i in range(7)])
    quiet(monkeypatch, lambda: next(runs))
    for _ in range(8):
        wd.run(data_root=tmp_path)
    rows = incidents(tmp_path)
    assert len(rows) == 7
    for i, r in enumerate(rows):
        (act,) = [a for a in r["actions"] if a["action"] == "recreated"]
        assert act["service"] == "ideas" and act["image"] == f"marketmind/ideas:sha{i}"
        assert "recreated by a deploy" in act["reason"] and f"new container new{i:09d}" in act["reason"]
        assert not any(a["action"] == "report" for a in r["actions"])          # never a crash
    status = json.loads((tmp_path / "watchdog" / "status.json").read_text(encoding="utf-8"))
    assert status["required_failing"] == ""                                  # a recreation is not a failing service


def test_watchdog_sixty_identical_ai_exited_minutes_give_one_row_with_count_60(tmp_path, monkeypatch):
    (tmp_path / "ai-mode").write_text("always", encoding="utf-8")            # ai is required on this host
    quiet(monkeypatch, lambda: stack() + [inspect_row("ai", status="exited", health=None)])
    for _ in range(60):
        wd.run(data_root=tmp_path)
    rows = incidents(tmp_path)
    assert len(rows) == 1 and rows[0]["count"] == 60
    assert [(a["service"], a["action"]) for a in rows[0]["actions"]] == [("ai", "report")]
    assert rows[0]["at"] <= rows[0]["last_at"]


def test_watchdog_a_new_condition_or_another_writer_starts_a_new_row(tmp_path, monkeypatch):
    (tmp_path / "ai-mode").write_text("always", encoding="utf-8")
    exited = stack() + [inspect_row("ai", status="exited", health=None)]
    seq = iter([exited, exited, stack(trades=inspect_row("trades", status="exited", health=None)) + [inspect_row("ai")],
                exited, exited])
    quiet(monkeypatch, lambda: next(seq))
    for i in range(5):
        if i == 3:   # Volume-Copy.ps1 appends its own row to the same file in between
            with (tmp_path / "watchdog" / "incidents.jsonl").open("a", encoding="utf-8") as fh:
                fh.write(json.dumps({"at": "x", "source": "volume-copy"}) + "\n")
        wd.run(data_root=tmp_path)
    rows = incidents(tmp_path)
    assert [r.get("count") for r in rows] == [2, 1, None, 2]


def test_watchdog_notices_a_docker_stall_once(tmp_path, monkeypatch):
    seq = iter([stack()] + [None] * 5 + [[]] * 3 + [stack()])
    quiet(monkeypatch, lambda: next(seq))
    for _ in range(10):
        wd.run(data_root=tmp_path)
    rows = incidents(tmp_path)
    assert [(r["count"], [(a["service"], a["action"]) for a in r["actions"]]) for r in rows] == \
        [(5, [("docker", "report")]), (3, [("docker", "report")])]
    assert "`docker ps` failed" in rows[0]["actions"][0]["reason"]
    assert f"0 containers of {wd.PROJECT} (the last run saw {len(TIER1)})" in rows[1]["actions"][0]["reason"]
    # back: the same containers as before the stall, so nothing was recreated and no row is written


def test_watchdog_an_empty_project_that_never_ran_is_not_a_stall(tmp_path, monkeypatch):
    quiet(monkeypatch, lambda: [])
    wd.run(data_root=tmp_path)
    assert incidents(tmp_path) == []


def test_watchdog_during_a_deploy_a_stopped_container_is_the_deploy_not_a_crash(tmp_path, monkeypatch):
    seq = iter([stack(), stack(web=inspect_row("web", status="exited", health=None)),
                stack(web=inspect_row("web", cid="fresh0000000", image="marketmind/web:prod"))])
    quiet(monkeypatch, lambda: next(seq))
    wd.run(data_root=tmp_path)
    flag = tmp_path / "watchdog" / "maintenance"
    flag.write_text("deploy abc1234\n", encoding="utf-8")
    report = wd.run(data_root=tmp_path)
    assert [(a["service"], a["action"]) for a in report["actions"]] == [("web", "deploying")]
    assert incidents(tmp_path) == []
    # T-1883: Run-Docker.ps1 removes the flag right after compose up and leaves the finished deploy's mark; the next
    # run sees the recreation unflagged (live 25 Oct: written as an incident) and now records it as that deploy
    (tmp_path / "watchdog" / wd.DEPLOY_MARK).write_text("deploy abc1234\n", encoding="utf-8")
    started = wd._docker_epoch("2026-10-23T10:00:00Z")
    os.utime(tmp_path / "watchdog" / wd.DEPLOY_MARK, (started + 30, started + 30))
    flag.unlink()
    report = wd.run(data_root=tmp_path)
    assert [(a["service"], a["action"]) for a in report["actions"]] == [("web", "deployed")]
    assert "by a deploy (deploy abc1234)" in report["actions"][0]["reason"]
    assert incidents(tmp_path) == []


def test_t1883_only_a_container_started_inside_the_last_deploy_is_planned():
    prev = wd.container_ids([inspect_row("broker")])
    now = wd.container_ids([inspect_row("broker", cid="fresh0000000")])   # started 2026-10-23T10:00:00Z
    started = wd._docker_epoch("2026-10-23T10:00:00Z")
    (inside,) = wd.lifecycle_actions(now, prev, mark=("deploy abc1234", started + 60))
    assert inside["action"] == "deployed" and inside["action"] not in wd.INCIDENT_ACTIONS
    (by_hand,) = wd.lifecycle_actions(now, prev, mark=("deploy abc1234", started - wd.DEPLOY_MARK_SLACK_S - 1))
    assert by_hand["action"] == "recreated" and "by a deploy or compose up" in by_hand["reason"]   # after the deploy
    (stale,) = wd.lifecycle_actions(now, prev, mark=("deploy abc1234", started + wd.MAINTENANCE_MAX_S + 1))
    assert stale["action"] == "recreated"
    (flagged,) = wd.lifecycle_actions(now, prev, deploy_note="deploy abc1234")
    assert flagged["action"] == "deployed"


def test_watchdog_a_crash_between_two_runs_is_reported_as_one():
    prev = wd.container_ids([inspect_row("broker")])
    now = wd.container_ids([inspect_row("broker", restarts=2)])
    (act,) = wd.lifecycle_actions(now, prev)
    assert act["action"] == "report" and "crashed and Docker restarted it (restart count 2" in act["reason"]
    assert wd.lifecycle_actions(prev, prev) == []


def test_watchdog_inspect_project_says_none_when_docker_does_not_answer(monkeypatch):
    class R:
        def __init__(self, rc, out=""):
            self.returncode, self.stdout, self.stderr = rc, out, ""
    monkeypatch.setattr(wd, "_docker", lambda *a, **k: R(1))
    assert wd.inspect_project() is None
    monkeypatch.setattr(wd, "_docker", lambda *a, **k: (_ for _ in ()).throw(subprocess.TimeoutExpired("docker", 60)))
    assert wd.inspect_project() is None
    monkeypatch.setattr(wd, "_docker", lambda *a, **k: R(0, ""))
    assert wd.inspect_project() == []
