"""T-1393 (Test a day 8/8, first slice): headless candidate mode (run_day --override) and the candidate batch
(replay_lab.sandbox.candidates) on the SIMULATED fixture day of test_run_day. Fails on the old code: run_day had no
--override, and no batch ran the OPEN alert candidates as whole days."""
from __future__ import annotations

import json

import pytest
import yaml

from replay_lab.sandbox import candidates, run_day
from replay_lab.tests.test_run_day import MIA, launch, make_day

IDEAS = MIA / "config" / "ideas.yaml"


def test_candidates_override_runs_the_day_on_its_own_config_copy_and_never_writes_mia_config(tmp_path):
    day = make_day(tmp_path)
    before = IDEAS.read_bytes()
    out = day.root / "cand"
    done = launch(day, out, "--override", "staged.watch_hold_minutes=16")
    assert done.returncode == 0, done.stderr[-3000:]
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["versions"]["overrides"] == {"staged.watch_hold_minutes": 16}
    assert "ideas.override.yaml" in manifest["versions"]["config"] and manifest["label"].startswith("SIMULATED")
    copy = yaml.safe_load((out / run_day.OVERRIDE_FILE).read_text(encoding="utf-8"))
    assert copy["staged"]["watch_hold_minutes"] == 16
    assert IDEAS.read_bytes() == before                     # the live config is never written
    assert manifest["guard_violations"] == []


def test_candidates_override_refuses_an_unknown_key_and_a_run_folder_in_mia_config(tmp_path):
    with pytest.raises(SystemExit, match="no such key"):
        run_day.write_override_config(IDEAS, {"staged.no_such_setting": 1}, tmp_path)
    with pytest.raises(SystemExit, match="inside mia/config"):
        run_day.main(["--date", "2026-10-22", "--out", str(MIA / "config" / "x"), "--override", "staged.earliest=1"])
    assert not (MIA / "config" / "x").exists()
    assert run_day.parse_overrides(["a.b=0.6", "c=text", 'd=[1, 2]']) == {"a.b": 0.6, "c": "text", "d": [1, 2]}


def test_candidates_batch_runs_open_candidates_within_the_budget_and_counts_every_trial(tmp_path):
    rows = [{"candidate_id": "late:trigger=0.6", "param": "trigger", "value_json": "0.6"},
            {"candidate_id": "late:trigger=0.6", "param": "trigger", "value_json": "0.6"},   # one candidate once
            {"candidate_id": "early:hold=20", "param": "hold", "value_json": "20"}]
    cands = candidates.from_open_rows(rows)
    assert cands == [{"candidate_id": "late:trigger=0.6", "overrides": {"staged.trigger": 0.6}},
                     {"candidate_id": "early:hold=20", "overrides": {"staged.hold": 20}}]
    calls = []

    def runner(cmd, timeout_s):
        calls.append(cmd)
        return None if "early" not in cmd[cmd.index("--out") + 1] else "exit 1"

    ledger = tmp_path / "trials.jsonl"
    result = candidates.run_batch(cands, ["2026-10-21", "2026-10-22"], tmp_path / "runs", ledger, budget_minutes=60,
                                  minutes_per_run=20, runner=runner, hold_seconds=lambda _now: None)
    # 4 pairs, 60 min / 20 per run = 3 run (newest session first), 1 NOT_RUN_BUDGET
    assert [(r["session"], r["candidate_id"], r["state"]) for r in result["runs"]] == [
        ("2026-10-22", "late:trigger=0.6", "RAN"), ("2026-10-22", "early:hold=20", "FAILED"),
        ("2026-10-21", "late:trigger=0.6", "RAN"), ("2026-10-21", "early:hold=20", "NOT_RUN_BUDGET")]
    assert result["ran"] == 2 and result["failed"] == 1 and result["not_run_budget"] == 1
    assert "SIMULATED" in result["label"]
    assert calls[0][calls[0].index("--override") + 1] == "staged.trigger=0.6"
    assert all("mia/config" not in c[c.index("--out") + 1].replace("\\", "/") for c in calls)
    trials = [json.loads(line) for line in ledger.read_text(encoding="utf-8").splitlines()]
    assert len(trials) == 3 and {t["scope"] for t in trials} == {"SANDBOX"}       # every attempted run is a trial
    assert [t["trial_number"] for t in trials] == [1, 2, 3] and trials[1]["status"] == "FAILED"


def test_t1858_no_run_starts_unless_it_ends_before_the_night_hold(tmp_path):
    """Fails on the old code: the batch had no night-hold check, so a late queue ran into the market-hours window."""
    from datetime import datetime, timedelta, timezone
    start = datetime(2026, 10, 26, 0, 0, tzinfo=timezone.utc)          # 05:30 IST
    ticks = iter(start + timedelta(minutes=25 * i) for i in range(10))
    hold_at = start + timedelta(minutes=60)                              # a hold 60 min away
    calls = []
    result = candidates.run_batch([{"candidate_id": "a", "overrides": {"staged.x": 1}}], ["2026-10-21", "2026-10-22",
                                  "2026-10-23"], tmp_path / "runs", tmp_path / "t.jsonl", budget_minutes=600,
                                  minutes_per_run=24, runner=lambda cmd, _t: calls.append(cmd),
                                  clock=lambda: next(ticks),
                                  hold_seconds=lambda now: max(0.0, (hold_at - now).total_seconds()))
    # 05:30 (60 min left) runs, 05:55 (35 left) runs, 06:20 (10 left < 24) is held: never started
    assert [r["state"] for r in result["runs"]] == ["RAN", "RAN", "NOT_RUN_HOLD"]
    assert len(calls) == 2 and result["not_run_hold"] == 1


def test_t1858_the_night_job_is_declared_and_mirrored(monkeypatch):
    from batch_scheduler.jobs import load_settings
    jobs = {j.name: j for j in load_settings(MIA / "config" / "batches.yaml").jobs}
    names = list(jobs)
    assert names.index("alert_candidates") < names.index("sandbox_candidates")   # runs after the search in the chain
    job = jobs["sandbox_candidates"]
    assert job.module == "replay_lab.sandbox.candidates" and job.kite_heavy and not job.require_output
    assert "--budget-minutes" in job.args and "{session}" in job.args
    registry = yaml.safe_load((MIA / "config" / "settings_registry.yaml").read_text(encoding="utf-8"))
    declared = next(e for e in registry["settings"] if e.get("id") == "ops.batch_jobs")["default"]
    mirror = next(j for j in declared if j["name"] == "sandbox_candidates")
    assert tuple(mirror["args"]) == job.args and mirror["timeout_seconds"] == job.timeout_seconds
    monkeypatch.delenv("MIA_TEST_DAY_RUNS_DIR", raising=False)
    assert candidates.main(["--sessions", "2026-10-23", "--budget-minutes", "120"]) == candidates.CONFIG_ERROR
