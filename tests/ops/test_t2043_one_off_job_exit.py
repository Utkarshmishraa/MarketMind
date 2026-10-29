"""T-2043 (live 26 Oct 12:31-12:44 IST): a throwaway `docker run` of the decisions image inherits the image's compose
project / service labels (not the oneoff label), so the watchdog read it as 'decisions' and every run raised
"container exited (exit code 0) and Docker will not restart it (restart policy no)": 14 incident rows. A one-off
job's clean exit is not an incident; a non-zero or OOM exit still is, and the service's own container is never judged
a job. Fake `docker inspect` rows only; no Docker is called."""
import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("docker_watchdog_t2043", ROOT / "deploy" / "docker" / "watchdog.py")
wd = importlib.util.module_from_spec(spec)
spec.loader.exec_module(wd)


def inspect_row(name, service="decisions", status="exited", exit_code=0, policy="no", oom=False, health=None):
    return {"Name": f"/{name}", "Config": {"Labels": {"com.docker.compose.project": wd.PROJECT,
                                                     "com.docker.compose.service": service}},
            "State": {"Status": status, "ExitCode": exit_code, "OOMKilled": oom, "FinishedAt": "2026-10-26T07:01:00Z",
                      "Health": {"Status": health} if health else None},
            "HostConfig": {"RestartPolicy": {"Name": policy, "MaximumRetryCount": 0}}}


def own(service="decisions", health="healthy"):
    return inspect_row(f"{wd.PROJECT}-{service}", service=service, status="running", policy="unless-stopped",
                       health=health)


def test_live_26_oct_a_finished_one_off_job_is_not_an_incident():
    rows = wd.containers([own(), inspect_row("eager_turing"), inspect_row("quirky_hopper", status="removing")])
    actions, _ = wd.decide(rows, {}, 1.0)
    assert [a["action"] for a in actions] == [wd.FINISHED_ACTION, wd.FINISHED_ACTION]   # old: ["report", "report"]
    assert wd.FINISHED_ACTION not in wd.INCIDENT_ACTIONS
    report = {"at": "20261026T070143Z", "actions": actions, "disk": {"level": "ok"}}
    assert json.loads(wd.incident_key(report))[0] == []
    assert wd.service_incidents({}, actions, rows, "20261026T070143Z", in_session=True) == {}
    assert wd.status_body(report, interval_seconds=60)["required_failing"] == ""


def test_a_failed_one_off_job_is_still_an_incident():
    for bad in (inspect_row("eager_turing", exit_code=1), inspect_row("eager_turing", exit_code=137, oom=True)):
        actions, _ = wd.decide(wd.containers([own(), bad]), {}, 1.0)
        assert [a["action"] for a in actions] == ["report"]


def test_the_services_own_container_is_never_read_as_a_job():
    stopped = inspect_row(f"{wd.PROJECT}-decisions", exit_code=0, policy="no")
    actions, _ = wd.decide(wd.containers([stopped]), {}, 1.0)
    assert [a["action"] for a in actions] == ["report"]
    unknown = inspect_row("eager_turing", exit_code=0, policy="")       # unknown policy: not judged a job
    assert [a["action"] for a in wd.decide(wd.containers([unknown]), {}, 1.0)[0]] == ["report"]


def test_a_finished_job_does_not_reset_the_real_services_unhealthy_count():
    rows = wd.containers([own(health="unhealthy"), inspect_row("eager_turing")])
    actions, state = wd.decide(rows, {"fails": {"decisions": 1}}, 1.0, fail_limit=3)
    assert state["fails"].get("decisions") == 2                           # old: the job row popped the count
    assert [a["action"] for a in actions] == ["wait", wd.FINISHED_ACTION]
