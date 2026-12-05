"""T-2585: `mm dev up` gives a fresh clone's local copy one SIMULATED Test-a-day sample run, in the dev stack's own
volumes only, and the dev ideas service reads it through the same mounts as production (requests in its own
orchestrator-state, run folders in the read-only jobs-state). Reads files only; no Docker is called.

Old code: Run-Docker never wrote a sample (the Desk's TEST lane of a fresh clone stayed empty)."""
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
RUN = (ROOT / "deploy" / "docker" / "Run-Docker.ps1").read_text(encoding="utf-8-sig")


def test_the_sample_run_is_written_by_the_dev_stack_only_into_its_own_volumes():
    calls = [i for i, line in enumerate(RUN.splitlines()) if "python -m backtest.sandbox.sample_run" in line]
    assert len(calls) == 1                                         # one call (comments aside)
    at = RUN.index("python -m backtest.sandbox.sample_run")
    dev_block = RUN.rindex("if ($Stack -eq 'dev') {", 0, at)
    assert "$devReplay" in RUN[dev_block:at]                       # inside the dev-only seeding block
    line = RUN[RUN.rindex("\n", 0, at):RUN.index("\n", at)]
    assert '"${devOrch}:/var/lib/core/orchestrator"' in line and '"${devJobs}:/var/lib/core/jobs"' in line
    assert "--network none" in line and "--user 10001:10001" in line
    assert '$devOrch = "$($env:MARKETMIND_NAME_PREFIX)-orchestrator-state"' in RUN
    assert "ProdEnv" not in line                                   # production is never named on that line


def test_dev_ideas_reads_the_requests_and_the_jobs_run_folders():
    compose = yaml.safe_load((ROOT / "deploy" / "docker" / "compose.yaml").read_text(encoding="utf-8"))
    ideas = compose["services"]["ideas"]
    env = ideas["environment"]
    assert env["MM_TEST_DAY_REQUESTS_DIR"] == "/var/lib/core/orchestrator/test-day/requests"
    assert env["MM_TEST_DAY_RUNS_DIR"] == "/var/lib/core/jobs/test-day"
    mounts = {(v["source"], v["target"]): v for v in ideas["volumes"] if isinstance(v, dict) and v.get("type") == "volume"}
    assert mounts[("jobs-state", "/var/lib/core/jobs")].get("read_only") is True
    assert ("orchestrator-state", "/var/lib/core/orchestrator") in mounts


def test_the_sample_trades_go_only_into_the_dev_trackers_own_file():
    calls = [line for line in RUN.splitlines() if "python -m trades.dev_sample" in line]
    assert len(calls) == 1
    line = calls[0]
    at = RUN.index(line)
    assert "$devReplay" in RUN[RUN.rindex("if ($Stack -eq 'dev') {", 0, at):at]
    assert '"${devTracker}:/var/lib/core/tracker"' in line and "--dev-stack" in line and "--network none" in line
    assert '$devTracker = "$($env:MARKETMIND_NAME_PREFIX)-tracker-state"' in RUN and "ProdEnv" not in line
    compose = yaml.safe_load((ROOT / "deploy" / "docker" / "compose.yaml").read_text(encoding="utf-8"))
    assert compose["services"]["trades"]["environment"]["TRACKER_DB_PATH"] == "/var/lib/core/tracker/tracker.sqlite3"
