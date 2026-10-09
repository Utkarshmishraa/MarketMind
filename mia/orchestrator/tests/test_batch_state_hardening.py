"""T-441 (01 F11, audit L-MED): a corrupt batch state file is kept and reported, never silently emptied; the signal
engine's shadow outcomes job is scheduled after the close as a local (not Kite-heavy) job."""
from __future__ import annotations

import json
import logging
from datetime import date

from batch_scheduler.jobs import load_settings
from batch_scheduler.runner import StateStore

from orchestrator.tests.test_batch_scheduler import Exec, at, job, runner, settings_for


def test_missing_state_is_a_quiet_fresh_start(tmp_path, caplog):
    with caplog.at_level(logging.WARNING, logger="batch_scheduler"):
        data = StateStore(tmp_path / "state.json").load()
    assert data == {"version": 1, "jobs": {}}
    assert not [r for r in caplog.records if getattr(r, "athena_event", "") == "batch_state_corrupt"]


def test_corrupt_state_is_kept_with_a_warning(tmp_path, caplog):
    path = tmp_path / "state.json"
    path.write_text('{"version": 1, "jobs": {"a": {"2026-10-05": {"status": "SUC', encoding="utf-8")
    with caplog.at_level(logging.WARNING, logger="batch_scheduler"):
        data = StateStore(path).load()
    assert data == {"version": 1, "jobs": {}}
    kept = list(tmp_path.glob("state.json.corrupt-*"))
    assert len(kept) == 1 and kept[0].read_text(encoding="utf-8").startswith('{"version": 1')
    warned = [r for r in caplog.records if getattr(r, "athena_event", "") == "batch_state_corrupt"]
    assert warned and warned[0].levelno == logging.WARNING and warned[0].athena_fields["kept_as"] == str(kept[0])


def test_non_object_state_is_treated_as_corrupt(tmp_path):
    path = tmp_path / "state.json"
    path.write_text("[1, 2]", encoding="utf-8")
    assert StateStore(path).load()["jobs"] == {}
    assert list(tmp_path.glob("state.json.corrupt-*"))


def test_runner_survives_a_corrupt_state_file(tmp_path):
    s = settings_for(tmp_path, [job(catch_up="each")])
    (tmp_path / "state.json").write_text("{broken", encoding="utf-8")
    code, outcomes, _ = runner(s, Exec(), at(date(2026, 10, 5))).run()
    assert code == 0 and outcomes
    assert json.loads((tmp_path / "state.json").read_text())["jobs"]["a"]
    assert list(tmp_path.glob("state.json.corrupt-*"))


def test_signal_outcomes_is_scheduled_after_the_close_and_planned():
    shipped = load_settings()
    outcomes = next(j for j in shipped.jobs if j.name == "signal_outcomes")
    assert outcomes.module == "signal_engine.outcomes" and not outcomes.kite_heavy
    assert outcomes.argv(date(2026, 10, 9)) == ["--date", "2026-10-09"]
    names = [j.name for j in shipped.jobs]
    assert names.index("signal_outcomes") < names.index("minute_history")
    code, _, planned = runner(shipped, Exec(), at(date(2026, 10, 9), "17:00")).run(dry_run=True)
    assert ("signal_outcomes", "2026-10-09") in planned


def test_read_only_status_does_not_move_a_corrupt_state(tmp_path):
    s = settings_for(tmp_path, [job(catch_up="each")])
    (tmp_path / "state.json").write_text("{broken", encoding="utf-8")
    runner(s, Exec(), at(date(2026, 10, 5))).status()
    assert (tmp_path / "state.json").read_text(encoding="utf-8") == "{broken"
    assert not list(tmp_path.glob("state.json.corrupt-*"))


def test_batch_recovery_window_keeps_twenty_sessions():
    assert load_settings().recovery_sessions == 20


def test_every_planned_job_session_has_one_result_log(tmp_path):
    settings = settings_for(tmp_path, [job("a", catch_up="each"), job("b", catch_up="each")],
                            recovery_sessions=20)
    events = []
    code, outcomes, planned = runner(settings, Exec(), at(date(2026, 10, 5)), events=events).run()
    result_logs = [(fields["job"], fields["session"]) for event, fields in events
                   if event == "batch_job_result"]

    assert code == 0
    assert len(result_logs) == len(set(result_logs)) == len(planned)
    assert set(result_logs) == {(outcome.job, outcome.session) for outcome in outcomes}
