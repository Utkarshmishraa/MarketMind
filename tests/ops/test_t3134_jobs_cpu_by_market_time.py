"""T-3134 (owner 6 Nov 2026): the jobs service's CPU limit follows market time: JOBS_CPUS_SESSION in market hours,
JOBS_CPUS_OFF_MARKET otherwise, memory capped. The watchdog applies it with `docker update --cpus` only when it differs,
one log row per change; a failed update is a report line and nothing else; never the collector's project, never a
restart. Fixed clocks, the real session schedule, a fake Docker; no Docker is called."""
import importlib.util
import json
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
IST = timezone(timedelta(hours=5, minutes=30))
SESSION_DAY = datetime(2026, 11, 6, 11, 0, tzinfo=IST)    # a Friday session
BEFORE_FREEZE = datetime(2026, 11, 6, 8, 0, tzinfo=IST)
AFTER_FREEZE = datetime(2026, 11, 6, 15, 46, tzinfo=IST)
WEEKEND = datetime(2026, 11, 7, 11, 0, tzinfo=IST)        # a Saturday
BEYOND_CALENDAR = datetime(2099, 3, 4, 3, 0, tzinfo=IST)  # a Wednesday no calendar covers, outside any window


def _load(name: str, rel: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


wd = _load("watchdog_t3134", "deploy/docker/watchdog.py")
LIVE = wd.POLICY.load_conf()
# Owner 14 Nov 2026 night: the live session and idle values are equal (4 and 4; a heavy job gets JOBS_CPUS_HEAVY,
# tests/ops/test_jobs_dynamic_profile.py). The update mechanics need two different values: a fixed idle value here.
CONF = {**LIVE, "JOBS_CPUS_OFF_MARKET": str(float(LIVE["JOBS_CPUS_SESSION"]) + 2)}
SESSION, OFF = float(CONF["JOBS_CPUS_SESSION"]), float(CONF["JOBS_CPUS_OFF_MARKET"])
JOBS = f"{wd.PROJECT}-jobs"


def container(name=JOBS, cpus=SESSION, project=None, service="jobs", status="running", oneoff=False):
    labels = {"com.docker.compose.project": project or wd.PROJECT, "com.docker.compose.service": service}
    if oneoff:
        labels["com.docker.compose.oneoff"] = "True"
    return {"Name": f"/{name}", "Config": {"Labels": labels}, "State": {"Status": status},
            "HostConfig": {"NanoCpus": int(cpus * wd.NANO)}}


class FakeDocker:
    def __init__(self, returncode=0, stderr="", raises=None):
        self.calls, self.returncode, self.stderr, self.raises = [], returncode, stderr, raises

    def __call__(self, *args, timeout=60):
        self.calls.append(args)
        if self.raises:
            raise self.raises
        return subprocess.CompletedProcess(args, self.returncode, "", self.stderr)


def step(tmp_path, at, inspect, *, docker=None, state=None, blocked="", dry_run=False, conf=None, schedule_fn=None):
    new_state: dict = {}
    note, actions = wd.jobs_cpu_step(inspect, state or {}, new_state, conf or CONF, at.timestamp(), blocked=blocked,
                                     dry_run=dry_run, state_dir=tmp_path, docker=docker,
                                     schedule_fn=schedule_fn or wd._load_schedule)
    return note, actions, new_state


def log_rows(tmp_path):
    path = tmp_path / wd.REST.REST_LOG
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []


@pytest.mark.parametrize("at, want", [(SESSION_DAY, SESSION), (BEFORE_FREEZE, OFF), (AFTER_FREEZE, OFF), (WEEKEND, OFF)])
def test_the_target_follows_the_session_owner(at, want):
    assert wd.jobs_cpu_target(at, CONF)["cpus"] == want


def test_the_special_session_day_uses_the_session_value_only_in_its_window():
    # Sunday 8 Nov 2026, core/config/session_schedule.yaml: the freeze widens to the special session (without the
    # owner's dated exception, tested below)
    conf = {k: v for k, v in CONF.items() if k != "JOBS_CPUS_OFF_MARKET_ON"}
    assert wd.jobs_cpu_target(datetime(2026, 11, 8, 14, 30, tzinfo=IST), conf)["cpus"] == SESSION
    assert wd.jobs_cpu_target(datetime(2026, 11, 8, 9, 0, tzinfo=IST), conf)["cpus"] == OFF


def test_the_owners_dated_exception_keeps_the_off_market_value_in_that_session_only():
    # owner 8 Nov 2026 "16 all day": JOBS_CPUS_OFF_MARKET_ON names one IST date; other sessions and unverified days keep SESSION
    conf = {**CONF, "JOBS_CPUS_SESSION": "14", "JOBS_CPUS_OFF_MARKET": "16", "JOBS_CPUS_OFF_MARKET_ON": "2026-11-08"}
    target = wd.jobs_cpu_target(datetime(2026, 11, 8, 14, 30, tzinfo=IST), conf)
    assert target["cpus"] == 16 and "exception" in target["phase"]
    assert wd.jobs_cpu_target(SESSION_DAY, conf)["cpus"] == 14
    assert wd.jobs_cpu_target(BEYOND_CALENDAR, conf)["cpus"] == 14
    other = {**conf, "JOBS_CPUS_OFF_MARKET_ON": "2026-11-09"}
    assert wd.jobs_cpu_target(datetime(2026, 11, 8, 14, 30, tzinfo=IST), other)["cpus"] == 14


def test_an_unverified_day_uses_the_session_value_all_day():
    target = wd.jobs_cpu_target(BEYOND_CALENDAR, CONF)
    assert target["state"] == "UNKNOWN" and target["phase"] == "unverified day" and target["cpus"] == SESSION


def test_an_unreadable_calendar_uses_the_session_value_on_any_day():
    def broken():
        raise OSError("calendar gone")
    for at in (BEFORE_FREEZE, WEEKEND):
        assert wd.jobs_cpu_target(at, CONF, broken)["cpus"] == SESSION


def test_off_market_it_updates_once_with_one_log_row_and_only_cpus(tmp_path):
    docker = FakeDocker()
    note, actions, _ = step(tmp_path, WEEKEND, [container(cpus=SESSION)], docker=docker)
    assert docker.calls == [("update", "--cpus", f"{OFF:g}", JOBS)]
    assert note["result"] == "changed" and actions == []
    rows = log_rows(tmp_path)
    assert len(rows) == 1 and rows[0]["event"] == "jobs_cpus" and (rows[0]["from"], rows[0]["to"]) == (SESSION, OFF)


def test_in_session_it_comes_back_to_the_session_value(tmp_path):
    docker = FakeDocker()
    step(tmp_path, SESSION_DAY, [container(cpus=OFF)], docker=docker)
    assert docker.calls == [("update", "--cpus", f"{SESSION:g}", JOBS)]


@pytest.mark.parametrize("at, have", [(SESSION_DAY, SESSION), (WEEKEND, OFF)])
def test_nothing_happens_when_the_limit_already_matches(tmp_path, at, have):
    docker = FakeDocker()
    note, actions, _ = step(tmp_path, at, [container(cpus=have)], docker=docker)
    assert docker.calls == [] and actions == [] and note["action"] == "none" and log_rows(tmp_path) == []


def test_a_failed_update_is_a_report_line_and_nothing_else(tmp_path):
    docker = FakeDocker(returncode=1, stderr="Error response from daemon")
    note, actions, new_state = step(tmp_path, WEEKEND, [container()], docker=docker)
    assert docker.calls == [("update", "--cpus", f"{OFF:g}", JOBS)]   # no retry, stop, start or restart in the same run
    assert note["result"] == "failed" and new_state["jobs_cpu_failed"] == OFF
    assert [a["action"] for a in actions] == ["report"] and actions[0]["service"] == "jobs"
    assert "Error response from daemon" in actions[0]["reason"]
    # it is no service incident: the one alert service never reads it as jobs being down, and no restart is offered
    assert wd._stage_of(actions[0]) is None
    assert wd.service_incidents({}, actions, [], "t", in_session=False) == {}
    assert [r["result"] for r in log_rows(tmp_path)] == ["failed"]


def test_a_failing_streak_logs_one_row_and_the_next_success_clears_it(tmp_path):
    bad = FakeDocker(returncode=1, stderr="nope")
    state = {}
    for _ in range(3):
        _, actions, state = step(tmp_path, WEEKEND, [container()], docker=bad, state=state)
        assert len(actions) == 1
    assert len(bad.calls) == 3 and len(log_rows(tmp_path)) == 1
    _, actions, state = step(tmp_path, WEEKEND, [container()], docker=FakeDocker(), state=state)
    assert actions == [] and "jobs_cpu_failed" not in state
    assert [r["result"] for r in log_rows(tmp_path)] == ["failed", "changed"]


@pytest.mark.parametrize("exc", [OSError("no docker"), subprocess.TimeoutExpired("docker", 30)])
def test_docker_not_answering_the_update_is_the_same_report_line(tmp_path, exc):
    _, actions, _ = step(tmp_path, WEEKEND, [container()], docker=FakeDocker(raises=exc))
    assert actions[0]["action"] == "report" and actions[0]["reason"].startswith(wd.JOBS_CPU_FAILED)


def test_never_the_collector_project_nor_a_one_off_nor_a_plain_docker_run(tmp_path):
    others = [container(name=f"{wd.FEED_PROJECT}-collector", project=wd.FEED_PROJECT, service="collector", cpus=2),
              container(name="eager_gates", cpus=2),                                   # `docker run` of the jobs image
              container(name=JOBS, project=wd.FEED_PROJECT, cpus=2),                   # the wrong project
              container(name=f"{wd.PROJECT}-jobs-run-1", oneoff=True, cpus=2),          # `docker compose run`
              container(name=f"{wd.PROJECT}-ideas", service="ideas", cpus=2)]
    docker = FakeDocker()
    note, actions, _ = step(tmp_path, WEEKEND, others, docker=docker)
    assert docker.calls == [] and actions == [] and note["action"] == "none"
    docker = FakeDocker()
    step(tmp_path, WEEKEND, [*others, container()], docker=docker)
    assert [c[-1] for c in docker.calls] == [JOBS] and wd.JOBS_CPU_SERVICE not in wd.FEED


@pytest.mark.parametrize("inspect", [[], None, [container(status="exited")], [container(status="restarting")]])
def test_a_container_that_is_not_running_is_left_alone(tmp_path, inspect):
    docker = FakeDocker()
    note, actions, _ = step(tmp_path, WEEKEND, inspect, docker=docker)
    assert docker.calls == [] and actions == [] and note["action"] == "none"


def test_a_resting_stack_a_deploy_or_a_dry_run_changes_nothing(tmp_path):
    docker = FakeDocker()
    note, actions, _ = step(tmp_path, WEEKEND, [container()], docker=docker, blocked="a deploy is running")
    assert docker.calls == [] and actions == [] and note["reason"] == "a deploy is running"
    note, actions, _ = step(tmp_path, WEEKEND, [container()], docker=docker, dry_run=True)
    assert docker.calls == [] and actions == [] and note["skipped"] == "dry run" and log_rows(tmp_path) == []


@pytest.mark.parametrize("value", [None, "", "many", "0", "inf"])
def test_no_usable_value_in_ops_conf_keeps_the_limit(tmp_path, value):
    conf = {**CONF, "JOBS_CPUS_OFF_MARKET": value}
    docker = FakeDocker()
    note, actions, _ = step(tmp_path, WEEKEND, [container()], docker=docker, conf=conf)
    assert docker.calls == [] and actions == [] and "JOBS_CPUS_OFF_MARKET" in note["reason"]


def test_the_watchdog_holds_no_copy_of_the_numbers():
    source = (ROOT / "deploy" / "docker" / "watchdog.py").read_text(encoding="utf-8")
    block = source.split("# ── T-3134", 1)[1].split("\ndef run(", 1)[0]
    for literal in {f"{float(LIVE[k]):g}" for k in ("JOBS_CPUS_SESSION", "JOBS_CPUS_OFF_MARKET", "JOBS_CPUS_HEAVY",
                                                    "JOBS_MEMORY_MB", "JOBS_MEMORY_HEAVY_MB")} | {f"{OFF:g}"}:
        plain = block.replace(f"timeout={literal})", "")   # a subprocess timeout of the same number is not a policy value
        assert f" {literal}\n" not in plain and f"={literal}" not in plain and f"({literal}" not in plain


def test_compose_starts_at_the_session_value_with_memory_capped_and_no_worker_override():
    jobs = yaml.safe_load((ROOT / "deploy" / "docker" / "compose.yaml").read_text(encoding="utf-8"))["services"]["jobs"]
    assert float(jobs["cpus"]) == SESSION
    assert jobs["mem_limit"] == f"{LIVE['JOBS_MEMORY_MB']}m"   # owner 14 Nov night: a recreated container starts small
    assert jobs["mem_limit"] == jobs["memswap_limit"]   # the size itself: the VM memory budget (tests/ops/test_memory_budget.py, T-3379)
    assert "MM_BACKTEST_WORKERS" not in jobs["environment"]


def test_the_workers_rule_fits_the_measured_memory_off_market_and_in_session(monkeypatch):
    """Owner incident brief 10 Nov 2026: the 6 Nov reading (about 350 MB a worker, an early hourly sample) was not the
    peak. Measured 8 Nov (reports/backtest_rebuild.log, under a 10 GB cap): workers peak about 1.5 GB each on 10-year
    data; 10 Nov: 10 workers filled the 6 GB limit and thrashed. The rule must fit that peak, off-market and in session."""
    # core stays on the path for the whole test (pytest restores it): the module imports its own helpers when called
    monkeypatch.syspath_prepend(str(ROOT / "core"))
    from backtest.core import incremental as inc
    monkeypatch.delenv(inc.WORKERS_ENV, raising=False)
    config = yaml.safe_load((ROOT / "core" / "config" / "backtest.yaml").read_text(encoding="utf-8"))
    # owner 14 Nov 2026 night: the pool sizes on the live limits of the profile it starts under (dynamic power)
    small, heavy = float(LIVE["JOBS_MEMORY_MB"]), float(LIVE["JOBS_MEMORY_HEAVY_MB"])
    off = inc.worker_count(config, WEEKEND.astimezone(timezone.utc), cpus=int(float(LIVE["JOBS_CPUS_HEAVY"])),
                           memory_limit_mb=heavy)
    idle = inc.worker_count(config, WEEKEND.astimezone(timezone.utc), cpus=int(float(LIVE["JOBS_CPUS_OFF_MARKET"])),
                            memory_limit_mb=small)
    in_session = inc.worker_count(config, SESSION_DAY.astimezone(timezone.utc), cpus=int(SESSION), memory_limit_mb=small)
    assert in_session == min(idle, int(SESSION) // 2) and off >= 2   # half the CPUs in session, never above off-market
    assert 6 <= off <= config["parallel"]["max_workers"]   # owner 10 Dec 2026 (12 GB VM): the pool takes what memory allows
    # T-3480 (13 Nov 2026): a worker measured at ~656 MB (backtest.tools.worker_memory), budgeted at worker_memory_mb, plus
    # the parent's merge, below the rebuild's 92 % stop of the jobs limit (compose.yaml, T-3379)
    par = config["parallel"]
    assert par["worker_memory_mb"] >= 656
    assert off * par["worker_memory_mb"] + par["memory_headroom_mb"] <= 0.92 * heavy
    assert idle * par["worker_memory_mb"] + par["memory_headroom_mb"] <= 0.92 * small


def test_raising_max_workers_does_not_move_the_gate_version(tmp_path, monkeypatch):
    # core stays on the path for the whole test (pytest restores it): the module imports its own helpers when called
    monkeypatch.syspath_prepend(str(ROOT / "core"))
    from backtest.core import gate_store
    folder = tmp_path / "config"
    folder.mkdir()
    for name in gate_store.VERSIONED_CONFIG:
        (folder / name).write_bytes((ROOT / "core" / "config" / name).read_bytes())
    before = gate_store.gate_config_version(folder, ROOT / "core")
    data = yaml.safe_load((folder / "backtest.yaml").read_text(encoding="utf-8"))
    data["parallel"]["max_workers"] = data["parallel"]["max_workers"] + 1
    (folder / "backtest.yaml").write_text(yaml.safe_dump(data), encoding="utf-8")
    assert gate_store.gate_config_version(folder, ROOT / "core") == before
