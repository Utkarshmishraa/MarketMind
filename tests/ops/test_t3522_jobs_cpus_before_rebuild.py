"""T-3522 (14 Nov 00:2x): a deploy recreated jobs at compose's in-session CPUs (JOBS_CPUS_SESSION) and the stale-cache
rebuild it started at once sized its pool on them (7 workers); the watchdog raised the limit later, but a started pool
never resizes. The deploy now sets the watchdog's market-time target (`watchdog.py --jobs-cpus`) after the up and before
the rebuild. Fixed clocks, the real session schedule, a fake Docker; no Docker is called."""
import importlib.util
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
IST = timezone(timedelta(hours=5, minutes=30))
NIGHT = datetime(2026, 11, 13, 23, 20, tzinfo=IST)     # the 13 Nov night deploy (a Friday, after the session)
SESSION = datetime(2026, 11, 6, 11, 0, tzinfo=IST)     # a Friday session


def _load(name: str, rel: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


wd = _load("watchdog_t3522", "deploy/docker/watchdog.py")
LIVE = wd.POLICY.load_conf()
# Owner 14 Nov 2026 night: the live session and idle values are equal (4 and 4; a heavy job gets JOBS_CPUS_HEAVY,
# tests/ops/test_jobs_dynamic_profile.py). The update mechanics need two different values: a fixed idle value here.
CONF = {**LIVE, "JOBS_CPUS_OFF_MARKET": str(float(LIVE["JOBS_CPUS_SESSION"]) + 2)}
IN_SESSION, OFF = float(CONF["JOBS_CPUS_SESSION"]), float(CONF["JOBS_CPUS_OFF_MARKET"])


def jobs(cpus, status="running"):
    return [{"Name": f"/{wd.PROJECT}-jobs", "State": {"Status": status}, "HostConfig": {"NanoCpus": int(cpus * wd.NANO)},
             "Config": {"Labels": {"com.docker.compose.project": wd.PROJECT, "com.docker.compose.service": "jobs"}}}]


class FakeDocker:
    def __init__(self, returncode=0):
        self.calls, self.returncode = [], returncode

    def __call__(self, *args, timeout=60):
        self.calls.append(args)
        return subprocess.CompletedProcess(args, self.returncode, "", "" if self.returncode == 0 else "Error: boom")


def now_step(tmp_path, at, rows, docker):
    return wd.jobs_cpus_now(at.timestamp(), inspect_fn=lambda: rows, conf=CONF, state_dir=tmp_path, docker=docker)


def test_after_an_off_market_deploy_the_off_market_target_is_set_at_once(tmp_path):
    docker = FakeDocker()
    code, line = now_step(tmp_path, NIGHT, jobs(IN_SESSION), docker)   # the recreated container: compose's session value
    assert docker.calls == [("update", "--cpus", f"{OFF:g}", f"{wd.PROJECT}-jobs")]
    assert code == 0 and "changed" in line


def test_in_session_the_session_value_stays_and_nothing_is_called(tmp_path):
    docker = FakeDocker()
    code, line = now_step(tmp_path, SESSION, jobs(IN_SESSION), docker)
    assert docker.calls == [] and code == 0 and "already" in line


def test_the_maintenance_flag_and_the_resting_mark_never_block_it(tmp_path):
    # the deploy itself calls it while its maintenance flag is fresh: the step runs with no 'blocked' reason
    (tmp_path / "maintenance").write_text("deploy x", encoding="utf-8")
    (tmp_path / "resting").write_text("{}", encoding="utf-8")
    docker = FakeDocker()
    assert now_step(tmp_path, NIGHT, jobs(IN_SESSION), docker)[0] == 0 and docker.calls


def test_a_failed_update_or_no_jobs_container_is_exit_1(tmp_path):
    code, line = now_step(tmp_path, NIGHT, jobs(IN_SESSION), FakeDocker(returncode=1))
    assert code == 1 and "failed" in line
    code, line = now_step(tmp_path, NIGHT, [], FakeDocker())
    assert code == 1 and "not running" in line


def test_the_cli_flag_runs_only_this_step(monkeypatch, capsys):
    seen = {}

    def fake(now, **kw):
        seen["now"] = now
        return 0, "Jobs CPU: off-market: 18 CPUs -> changed"

    monkeypatch.setattr(wd, "jobs_cpus_now", fake)
    monkeypatch.setattr(wd, "run", lambda **kw: (_ for _ in ()).throw(AssertionError("full watchdog run")))
    assert wd.main(["--jobs-cpus"]) == 0
    assert capsys.readouterr().out.strip().endswith("-> changed") and seen["now"] > 0


def test_run_docker_sets_the_target_before_the_rebuild_starts():
    text = (ROOT / "deploy" / "docker" / "Run-Docker.ps1").read_text(encoding="utf-8")
    at = text.index("Write-MmJobsCpuTarget -RepoRoot")
    # T-4060: the reads are Get-MmJobsLine word lists now (the same two reads, the same order)
    assert at < text.index("'backtest.core.stale_check', '--request')")
    assert at < text.index("'backtest.core.stale_check')")   # old code: no call; the pool read compose's 8
    logcopy = (ROOT / "deploy" / "docker" / "LogCopy.ps1").read_text(encoding="utf-8")
    assert "-Flag '--jobs-cpus'" in logcopy
