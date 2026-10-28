"""T-1519: the host watchdog runs a restart the owner asked for on System > Health only under its own rules.

Fake docker runner and a fixed clock; no Docker. The request file (restart-requests/pending.json, written by decisions)
is untrusted: only an allow-listed name whose container the watchdog sees is restarted, with a fixed argv.
"""
import importlib.util
import json
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("watchdog_t1519", ROOT / "deploy" / "docker" / "watchdog.py")
wd = importlib.util.module_from_spec(spec)
spec.loader.exec_module(wd)
TIER1 = [s["name"] for s in wd.SERVICES if s["tier"] == 1]
IST = timezone(timedelta(hours=5, minutes=30))
IN_SESSION = datetime(2026, 10, 22, 11, 0, tzinfo=IST)     # Thursday, a trading day, inside 08:15-15:45
EVENING = datetime(2026, 10, 22, 19, 0, tzinfo=IST)
SATURDAY_NOON = datetime(2026, 10, 24, 12, 0, tzinfo=IST)


REAL = wd._load_schedule()


class Schedule:
    """The real session reader (G9: the change freeze is POLICY.freeze_at over it); open_=False makes every day an
    exchange holiday."""
    def __init__(self, open_=True):
        self.open = open_

    def __getattr__(self, name):
        return getattr(REAL, name)

    def day_state(self, day):
        return REAL.day_state(day) if self.open else "HOLIDAY"


class FakeDocker:
    def __init__(self, code=0):
        self.calls, self.code = [], code

    def __call__(self, *args, timeout=60):
        self.calls.append(args)
        return subprocess.CompletedProcess(["docker", *args], self.code, stdout="", stderr="" if not self.code else "boom")


def rows(*names):
    return [{"name": f"marketmind-prod-{n}", "service": n, "status": "running", "health": "unhealthy"} for n in names or TIER1]


def ask(root, at, service="trades", **over):
    body = {"id": "0123456789abcdef", "service": service, "requested_at": at.astimezone(timezone.utc).isoformat(),
            "reason": "card shows FAULT", "confirm_in_session": False, **over}
    path = root / wd.REQUESTS_DIRNAME / wd.PENDING_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(body) if not isinstance(body, str) else body, encoding="utf-8")
    return path


def step(root, at, *, docker=None, rows_=None, actions=(), blocked="", dry_run=False, conf=None, schedule=True):
    return wd.owner_restart_step(rows_ if rows_ is not None else rows(), list(actions), conf or wd.POLICY.load_conf(), at.timestamp(),
                                 dry_run=dry_run, blocked=blocked, data_root=root, docker=docker or FakeDocker(),
                                 schedule_fn=lambda: Schedule(schedule), sleep=lambda s: None)


def publish(root, out):
    wd._write_atomic(root / "watchdog" / wd.RESTARTS_FILE, out["body"])


def test_no_request_runs_nothing_and_publishes_the_allow_list(tmp_path):
    docker = FakeDocker()
    out = step(tmp_path, EVENING, docker=docker)
    assert out["action"] is None and docker.calls == []
    names = [s["name"] for s in out["body"]["services"]]
    assert names == [s["name"] for s in wd.SERVICES]
    dec = next(s for s in out["body"]["services"] if s["name"] == "decisions")
    assert dec["command"] == "docker restart marketmind-prod-decisions" and dec["session_guarded"] and "warm caches" in dec["cost"]
    assert {s["name"] for s in out["body"]["services"] if s["session_guarded"]} == {"live-signals", "jobs", "decisions", "market-data"}
    assert out["body"]["rules"]["budget_per_hour"] == 2 and out["body"]["rules"]["in_session_now"] is False


def test_allowed_request_runs_exactly_one_fixed_docker_restart_and_is_consumed(tmp_path):
    pending = ask(tmp_path, EVENING)
    docker = FakeDocker()
    out = step(tmp_path, EVENING + timedelta(seconds=30), docker=docker)
    assert docker.calls == [("restart", "marketmind-prod-trades")]
    assert not pending.exists() and json.loads((pending.parent / "taken.json").read_text(encoding="utf-8"))["service"] == "trades"
    (res,) = out["body"]["results"]
    assert res["outcome"] == "done" and res["service"] == "trades" and res["reason_given"] == "card shows FAULT"
    assert out["action"]["action"] == "owner-restart" and out["action"]["outcome"] == "done"
    assert "0123456789abcdef" in out["action"]["reason"] and "card shows FAULT" in out["action"]["reason"]


def test_decisions_restart_saves_a_stack_dump_first(tmp_path):
    ask(tmp_path, EVENING, service="decisions")
    docker = FakeDocker()
    out = step(tmp_path, EVENING, docker=docker)
    assert [c[0] for c in docker.calls] == ["kill", "logs", "restart"]
    assert out["body"]["results"][0]["diagnostics"].endswith("marketmind-prod-decisions.log")


@pytest.mark.parametrize("service", ["live-signals", "jobs", "decisions"])
def test_in_session_guarded_service_is_refused_without_the_confirmation(tmp_path, service):
    ask(tmp_path, IN_SESSION, service=service)
    docker = FakeDocker()
    out = step(tmp_path, IN_SESSION, docker=docker)
    assert docker.calls == []
    (res,) = out["body"]["results"]
    assert res["outcome"] == "refused" and "08:15-15:45 IST on a trading day" in res["reason"]
    assert out["body"]["rules"]["in_session_now"] is True


def test_in_session_guarded_service_runs_with_the_owner_confirmation(tmp_path):
    # T-2123: the collector (live-signals) is never restarted in session; jobs is still a guarded app service
    ask(tmp_path, IN_SESSION, service="jobs", confirm_in_session=True)
    docker = FakeDocker()
    out = step(tmp_path, IN_SESSION, docker=docker)
    assert docker.calls == [("restart", "marketmind-prod-jobs")]
    assert "in-session cost confirmed" in out["body"]["results"][0]["reason"]
    assert out["action"]["confirm_in_session"] is True


def test_in_session_unguarded_service_needs_no_confirmation(tmp_path):
    ask(tmp_path, IN_SESSION, service="trades")
    docker = FakeDocker()
    step(tmp_path, IN_SESSION, docker=docker)
    assert docker.calls == [("restart", "marketmind-prod-trades")]


def test_holiday_and_weekend_are_not_in_session(tmp_path):
    ask(tmp_path, IN_SESSION, service="jobs")
    docker = FakeDocker()
    step(tmp_path, IN_SESSION, docker=docker, schedule=False)          # NSE holiday on a weekday
    ask(tmp_path, SATURDAY_NOON, service="jobs")
    step(tmp_path, SATURDAY_NOON, docker=docker)
    assert docker.calls == [("restart", "marketmind-prod-jobs")] * 2


def test_unreadable_calendar_counts_as_a_trading_day(tmp_path):
    ask(tmp_path, IN_SESSION, service="jobs")
    out = wd.owner_restart_step(rows(), [], {}, IN_SESSION.timestamp(), dry_run=False, blocked="", data_root=tmp_path,
                                docker=FakeDocker(), schedule_fn=lambda: None)
    assert out["body"]["results"][0]["outcome"] == "refused"


def test_budget_per_service_per_hour(tmp_path):
    docker = FakeDocker()
    for minute in (0, 10, 20):
        ask(tmp_path, EVENING + timedelta(minutes=minute))
        publish(tmp_path, step(tmp_path, EVENING + timedelta(minutes=minute), docker=docker))
    assert docker.calls == [("restart", "marketmind-prod-trades")] * 2
    results = json.loads((tmp_path / "watchdog" / wd.RESTARTS_FILE).read_text(encoding="utf-8"))["results"]
    assert [r["outcome"] for r in results] == ["done", "done", "refused"]
    assert "restart budget used: 2 owner restarts of trades in the last hour (limit 2)" in results[-1]["reason"]
    ask(tmp_path, EVENING + timedelta(minutes=61))                    # the first one left the hour
    step(tmp_path, EVENING + timedelta(minutes=61), docker=docker)
    assert len(docker.calls) == 3


def test_budget_is_per_service(tmp_path):
    docker = FakeDocker()
    for minute, svc in ((0, "trades"), (1, "trades"), (2, "server")):
        ask(tmp_path, EVENING + timedelta(minutes=minute), service=svc)
        publish(tmp_path, step(tmp_path, EVENING + timedelta(minutes=minute), docker=docker))
    assert docker.calls[-1] == ("restart", "marketmind-prod-server")


def test_a_failed_docker_restart_is_reported_as_failed(tmp_path):
    ask(tmp_path, EVENING)
    out = step(tmp_path, EVENING, docker=FakeDocker(code=1))
    res = out["body"]["results"][0]
    assert res["outcome"] == "failed" and "docker restart failed: boom" in res["reason"]


@pytest.mark.parametrize("over, why", [
    ({"service": "postgres"}, "not in deploy/docker/services.json"),
    ({"service": "trades; docker rm -f x"}, "not in deploy/docker/services.json"),
    ({"id": "../../etc"}, "request id"),
    ({"confirm_in_session": "yes"}, "confirm_in_session"),
    ({"reason": "  "}, "reason is missing"),
])
def test_malformed_request_is_refused_and_runs_nothing(tmp_path, over, why):
    pending = ask(tmp_path, EVENING, **over)
    docker = FakeDocker()
    out = step(tmp_path, EVENING, docker=docker)
    assert docker.calls == [] and not pending.exists()
    res = out["body"]["results"][0]
    assert res["outcome"] == "refused" and why in res["reason"]


def test_not_json_and_oversized_requests_are_refused(tmp_path):
    path = ask(tmp_path, EVENING)
    path.write_text("not json", encoding="utf-8")
    assert "not JSON" in step(tmp_path, EVENING)["body"]["results"][0]["reason"]
    path = ask(tmp_path, EVENING, reason="x" * 5000)
    assert "bytes" in step(tmp_path, EVENING)["body"]["results"][0]["reason"]


def test_expired_request_is_refused(tmp_path):
    ask(tmp_path, EVENING)
    docker = FakeDocker()
    out = step(tmp_path, EVENING + timedelta(minutes=11), docker=docker)
    assert docker.calls == [] and out["body"]["results"][0]["reason"].startswith("expired")


def test_missing_container_deploy_and_heal_in_this_run_are_refused(tmp_path):
    docker = FakeDocker()
    ask(tmp_path, EVENING, service="ai")
    assert "no marketmind-prod-ai container" in step(tmp_path, EVENING, docker=docker)["body"]["results"][0]["reason"]
    ask(tmp_path, EVENING)
    assert "deploy" in step(tmp_path, EVENING, docker=docker, blocked="a deploy is running")["body"]["results"][0]["reason"]
    ask(tmp_path, EVENING)
    out = step(tmp_path, EVENING, docker=docker, actions=[{"service": "trades", "action": "restart"}])
    assert "restarted it this run" in out["body"]["results"][0]["reason"]
    assert docker.calls == []


def test_dry_run_decides_but_runs_nothing_and_keeps_the_request(tmp_path):
    pending = ask(tmp_path, EVENING)
    docker = FakeDocker()
    out = step(tmp_path, EVENING, docker=docker, dry_run=True)
    assert docker.calls == [] and pending.exists() and out["body"]["results"] == []
    assert out["action"]["outcome"] == "restart"


def test_run_writes_restarts_json_and_one_audit_row(tmp_path, monkeypatch):
    inspect = [{"Id": f"id-{s}".ljust(16, "0"), "Name": f"/marketmind-prod-{s}", "RestartCount": 0,
                "Config": {"Image": f"marketmind/{s}:prod", "Labels": {"com.docker.compose.service": s}},
                "State": {"Status": "running", "StartedAt": "2026-10-22T10:00:00Z", "Health": {"Status": "healthy"}}}
               for s in TIER1]
    monkeypatch.setattr(wd, "inspect_project", lambda: inspect)
    monkeypatch.setattr(wd.shutil, "disk_usage", lambda p: type("U", (), {"free": 200 * wd.GIB})())
    monkeypatch.setattr(wd, "read_ready", lambda name: {"ready": True, "degraded": []})
    monkeypatch.setattr(wd, "storage_budget", lambda samples, free: {"state": "ok", "samples": 0})
    monkeypatch.setattr(wd, "warm_step", lambda *a, **k: {"action": "none", "reason": "not under test"})
    monkeypatch.setattr(wd, "port_actions", lambda rows: [])
    docker = FakeDocker()
    monkeypatch.setattr(wd, "_docker", docker)
    monkeypatch.setattr(wd.time, "time", lambda: EVENING.timestamp())
    ask(tmp_path, EVENING)
    wd.run(data_root=tmp_path)
    assert docker.calls == [("restart", "marketmind-prod-trades")]
    body = json.loads((tmp_path / "watchdog" / "restarts.json").read_text(encoding="utf-8"))
    assert body["schema"] == "mm.owner_restarts.v1" and body["results"][0]["outcome"] == "done"
    rows_ = [json.loads(x) for x in (tmp_path / "watchdog" / "incidents.jsonl").read_text(encoding="utf-8").splitlines()]
    (act,) = [a for r in rows_ for a in r["actions"] if a["action"] == "owner-restart"]
    assert act["service"] == "trades" and act["outcome"] == "done"
    status = json.loads((tmp_path / "watchdog" / "status.json").read_text(encoding="utf-8"))
    assert status["required_failing"] == ""          # an owner restart is not a failing service
    wd.run(data_root=tmp_path)                        # the next run has no request: no second restart
    assert docker.calls == [("restart", "marketmind-prod-trades")]


def test_only_decisions_gets_the_requests_folder_and_it_never_gets_docker(tmp_path):
    import yaml
    compose = yaml.safe_load((ROOT / "deploy" / "docker" / "compose.yaml").read_text(encoding="utf-8"))["services"]
    holders = {}
    for name, svc in compose.items():
        for v in svc.get("volumes") or []:
            src = str(v.get("source", "")) if isinstance(v, dict) else str(v)
            assert "docker.sock" not in src, name
            if src.endswith("/restart-requests"):
                holders[name] = v
    assert list(holders) == ["decisions"] and not holders["decisions"].get("read_only")
    watch = [v for v in compose["decisions"]["volumes"] if isinstance(v, dict) and str(v.get("source", "")).endswith("/watchdog")]
    assert watch and watch[0]["read_only"] is True    # results come from the watchdog; decisions cannot write them


def test_a_linked_request_file_is_refused_unread(tmp_path):
    # decisions could plant a link in its bind folder; the host watchdog must never follow it to a host file
    secret = tmp_path / "host-secret.json"
    secret.write_text(json.dumps({"id": "0123456789abcdef", "service": "trades", "reason": "SECRET-VALUE",
                                  "requested_at": EVENING.astimezone(timezone.utc).isoformat()}), encoding="utf-8")
    pending = tmp_path / wd.REQUESTS_DIRNAME / wd.PENDING_FILE
    pending.parent.mkdir(parents=True)
    try:
        pending.symlink_to(secret)
    except OSError:
        pytest.skip("this file system cannot make symlinks")
    docker = FakeDocker()
    out = step(tmp_path, EVENING, docker=docker)
    assert docker.calls == [] and secret.exists()
    (res,) = out["body"]["results"]
    assert res["outcome"] == "refused" and "not a plain file" in res["reason"]
    assert "SECRET-VALUE" not in json.dumps(out)
