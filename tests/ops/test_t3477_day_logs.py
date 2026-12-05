"""T-3477 (owner 13 Nov 2026: "i want entire day log to stay so i can check them as and when i am free"): the host
watchdog copies every container's new docker-log lines into <data root>/logs/<IST date>/<service>/<IST hour>.log, so a
recreate (deploy, hotfix, night rest) loses nothing and nothing is copied twice; 14 days kept. Fake docker, fixed clock,
a temporary data root; Docker is never called."""
import importlib.util
import json
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("docker_watchdog_t3477", ROOT / "deploy" / "docker" / "watchdog.py")
wd = importlib.util.module_from_spec(spec)
spec.loader.exec_module(wd)
lc = wd.LOGCOPY
IST = wd.IST
NOW = datetime(2026, 11, 13, 17, 30, tzinfo=timezone.utc).timestamp()   # Fri 13 Nov 23:00 IST


def container(cid, service, project="marketmind-prod", status="running"):
    return {"Id": cid, "Name": f"/{project}-{service}", "State": {"Status": status},
            "Config": {"Labels": {"com.docker.compose.service": service, "com.docker.compose.project": project,
                                  "com.docker.compose.container-number": "1"}}}


class FakeDocker:
    """`docker logs --timestamps [--since s] <id>`: answers each container's lines at or after --since (Docker keeps the
    line AT the since time too), stdout and stderr apart like the real command."""

    def __init__(self, logs):
        self.logs, self.calls = logs, []   # id -> [(stamp, stream, text)]

    def __call__(self, *args, timeout=60):
        self.calls.append(args)
        cid = args[-1]
        since = None
        if "--since" in args:
            sec, _, frac = args[args.index("--since") + 1].partition(".")
            since = int(sec) * lc.NS + int(frac)
        out, err = [], []
        for stamp, stream, text in self.logs.get(cid, []):
            if since is not None and lc.stamp_ns(stamp) < since:
                continue
            (out if stream == "out" else err).append(f"{stamp} {text}\n")
        return subprocess.CompletedProcess(args, 0, "".join(out), "".join(err))


def step(tmp_path, inspect, docker, now=NOW, keep=14, redactor=lambda t: t.replace("secret-token", "[REDACTED]")):
    return lc.copy_step(inspect, tmp_path / "watchdog", tmp_path / "logs", now, docker=docker, redactor=redactor,
                        tz=IST, keep=keep)


def read(tmp_path, day, service, hour):
    return (tmp_path / "logs" / day / service / f"{hour}.log").read_text(encoding="utf-8")


def test_docker_times_read_to_the_nanosecond_with_trimmed_zeros():
    assert lc.stamp_ns("2026-11-13T17:27:07.123456789Z") % lc.NS == 123456789
    assert lc.stamp_ns("2026-11-13T17:27:07.1Z") % lc.NS == 100000000   # RFC3339Nano trims trailing zeros
    assert lc.stamp_ns("2026-11-13T17:27:07Z") == int(datetime(2026, 11, 13, 17, 27, 7, tzinfo=timezone.utc).timestamp()) * lc.NS
    assert lc.stamp_ns("not a time") is None
    assert lc.since_arg(1794590827 * lc.NS + 5) == "1794590827.000000005"


def test_both_projects_are_copied_by_ist_day_and_hour_in_time_order_and_redacted(tmp_path):
    inspect = [container("a1", "ideas"), container("c1", "collector", project="marketmind-prod-feed"),
               {**container("x1", "jobs"), "Config": {"Labels": {"com.docker.compose.service": "jobs",
                                                                 "com.docker.compose.oneoff": "True",
                                                                 "com.docker.compose.container-number": "1"}}}]
    docker = FakeDocker({
        "a1": [("2026-11-13T17:10:00.5Z", "out", "INFO  Desk refresh"),
               ("2026-11-13T17:10:00.25Z", "err", "WARN  slow read token=secret-token"),
               ("2026-11-13T18:31:00Z", "out", "INFO  after midnight IST")],
        "c1": [("2026-11-13T09:00:00Z", "out", "INFO  ticks")],
        "x1": [("2026-11-13T17:10:00Z", "out", "one-off")]})
    note = step(tmp_path, inspect, docker)
    assert read(tmp_path, "2026-11-13", "ideas", "22") == (
        "22:40:00.250 WARN  slow read token=[REDACTED]\n22:40:00.500 INFO  Desk refresh\n")   # stderr and stdout merged by time
    assert read(tmp_path, "2026-11-14", "ideas", "00") == "00:01:00.000 INFO  after midnight IST\n"   # the IST date
    assert read(tmp_path, "2026-11-13", "collector", "14") == "14:30:00.000 INFO  ticks\n"
    assert not (tmp_path / "logs" / "2026-11-13" / "jobs").exists()   # a one-off run is not a service
    assert note["lines"] == 4 and note["services"] == {"ideas": 3, "collector": 1} and note["days"] == 2
    assert note["folder_bytes"] == sum(p.stat().st_size for p in (tmp_path / "logs").rglob("*.log"))


def test_the_next_run_copies_only_new_lines_never_one_twice(tmp_path):
    lines = [("2026-11-13T17:10:00.123456789Z", "out", "first")]
    docker = FakeDocker({"a1": lines})
    step(tmp_path, [container("a1", "ideas")], docker)
    lines.append(("2026-11-13T17:11:00Z", "out", "second"))
    note = step(tmp_path, [container("a1", "ideas")], docker, now=NOW + 60)
    assert docker.calls[-1][:4] == ("logs", "--timestamps", "--since", "1794589800.123456789")   # the last copied line
    assert read(tmp_path, "2026-11-13", "ideas", "22") == "22:40:00.123 first\n22:41:00.000 second\n"   # old code: none
    assert note["lines"] == 1
    assert step(tmp_path, [container("a1", "ideas")], docker, now=NOW + 120)["lines"] == 0


def test_a_recreated_container_starts_from_its_first_line_and_the_old_cursor_goes(tmp_path):
    docker = FakeDocker({"old": [("2026-11-13T17:10:00Z", "out", "old container, last line")],
                         "new": [("2026-11-13T17:12:00Z", "out", "new container, first line")]})
    step(tmp_path, [container("old", "ideas")], docker)
    step(tmp_path, [container("new", "ideas")], docker, now=NOW + 60)   # a deploy replaced it
    assert read(tmp_path, "2026-11-13", "ideas", "22") == "22:40:00.000 old container, last line\n" \
                                                           "22:42:00.000 new container, first line\n"
    cursors = json.loads((tmp_path / "watchdog" / lc.STATE_FILE).read_text(encoding="utf-8"))["cursors"]
    assert list(cursors) == ["new"]
    assert "--since" not in docker.calls[-1]


def test_a_stopped_container_keeps_its_log_and_a_never_started_one_is_skipped(tmp_path):
    docker = FakeDocker({"s1": [("2026-11-13T17:10:00Z", "out", "stopping")]})
    step(tmp_path, [container("s1", "trades", status="exited"), container("n1", "web", status="created")], docker)
    assert read(tmp_path, "2026-11-13", "trades", "22") == "22:40:00.000 stopping\n"
    assert [c[-1] for c in docker.calls] == ["s1"]


def test_without_the_shared_redaction_nothing_is_written_and_the_cursor_stays(tmp_path):
    docker = FakeDocker({"a1": [("2026-11-13T17:10:00Z", "out", "token=abc")]})
    note = step(tmp_path, [container("a1", "ideas")], docker, redactor=None)
    assert "redaction" in note["skipped"] and docker.calls == [] and not (tmp_path / "logs").exists()


def test_docker_not_answering_or_another_copy_running_copies_nothing(tmp_path):
    docker = FakeDocker({"a1": [("2026-11-13T17:10:00Z", "out", "x")]})
    assert step(tmp_path, None, docker)["skipped"] == "Docker is not answering"
    (tmp_path / "watchdog").mkdir()
    (tmp_path / "watchdog" / lc.LOCK_FILE).write_text("{}", encoding="utf-8")
    assert step(tmp_path, [container("a1", "ideas")], docker)["skipped"] == "another copy is running"
    assert docker.calls == []


def test_fourteen_days_are_kept_and_older_day_folders_deleted_once_a_day(tmp_path):
    logs = tmp_path / "logs"
    today = datetime.fromtimestamp(NOW, IST).date()
    for back in (0, 13, 14, 30):
        (logs / (today - timedelta(days=back)).isoformat() / "ideas").mkdir(parents=True)
    (logs / "notes").mkdir()   # not a date folder: never touched
    note = step(tmp_path, [], FakeDocker({}))
    assert note["removed_days"] == sorted([(today - timedelta(days=d)).isoformat() for d in (14, 30)])
    assert sorted(p.name for p in logs.iterdir()) == sorted(
        [(today - timedelta(days=d)).isoformat() for d in (0, 13)] + ["notes"])
    (logs / (today - timedelta(days=20)).isoformat()).mkdir()
    assert step(tmp_path, [], FakeDocker({}), now=NOW + 60)["removed_days"] == []   # once per IST day
    assert lc.keep_days({"LOG_COPY_KEEP_DAYS": "14"}) == 14 and lc.keep_days({"LOG_COPY_KEEP_DAYS": "x"}) == 14


def test_the_copy_time_and_size_go_to_storage_json(tmp_path):
    note = step(tmp_path, [container("a1", "ideas")], FakeDocker({"a1": [("2026-11-13T17:10:00Z", "out", "x")]}))
    body = lc.storage_body(note)
    assert body["copied_at"] == datetime.fromtimestamp(NOW, timezone.utc).isoformat()
    assert body["bytes"] == note["folder_bytes"] > 0 and body["days"] == 1 and body["keep_days"] == 14


def test_the_watchdog_runs_the_copy_and_deploys_copy_before_they_recreate():
    source = (ROOT / "deploy" / "docker" / "watchdog.py").read_text(encoding="utf-8")
    assert "log_copy_step(None if stalled else raw" in source and "day_logs=" in source
    conf = (ROOT / "deploy" / "ops.conf").read_text(encoding="utf-8")
    assert "\nLOG_COPY_KEEP_DAYS=14\n" in conf
    runner = (ROOT / "deploy" / "docker" / "Run-Docker.ps1").read_text(encoding="utf-8")
    copy_at = runner.index("Write-MmLogCopy -RepoRoot")
    assert copy_at < runner.index("if (-not $skipCompose) { & docker @dockerArgs")


def test_the_ideas_service_reads_the_copy_read_only():
    compose = (ROOT / "deploy" / "docker" / "compose.yaml").read_text(encoding="utf-8")
    block = compose[compose.index("source: ${MARKETMIND_DATA_ROOT:?Run Run-Docker.ps1 first}/logs"):][:200]
    assert "target: /var/lib/core/day-logs" in block and "read_only: true" in block
    assert "MARKETMIND_DAY_LOGS_DIR: /var/lib/core/day-logs" in compose
