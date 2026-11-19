"""Owner 19 Nov 2026 ("the backtest rebuild must not trigger after each deploy; it is a heavy process, consumes a lot of
time and blocks all processes all day"): batches.yaml loop.stale_rebuild.on_deploy is false. On the old code every path
below started a heavy rebuild: the jobs loop started the queued request, the after-close backtest_stale_rebuild rebuilt a
stale cache, and the nightly backtest_run replayed every changed family. Now each of them prints one plain line and
starts nothing; the owner's hand start (stale_check --rebuild --force) still runs. Fixed clocks, no Docker, no Kite."""
from __future__ import annotations

import copy
import dataclasses
from datetime import date, datetime, time

import pytest
import yaml

from backtest.core import cli, run_wait, stale_check
from jobs import loop
from jobs.jobs import CONFIG_PATH, IST, ConfigError, load_loop_schedule, parse_config

SAT = date(2026, 10, 17)   # not a session: the quiet rule alone
REQUESTED = datetime.combine(SAT, time(1, 30), IST)
LONG_AFTER = datetime.combine(SAT, time(3, 35), IST)   # 125 minutes after the request: the quiet rule has passed


def _state():
    st = loop.LoopState(started_at=datetime.combine(SAT, time(0, 1), IST), batch_on_start_done=True,
                        aiad_intake_at=datetime.combine(SAT, time(3, 34), IST))
    st.batch_slots_done.update((SAT, slot) for slot in loop.SCHEDULE.on(SAT).batch_slots)
    st.ban_slots_done.update((SAT, slot) for slot in loop.BAN_SLOTS)
    return st


def _schedule(monkeypatch, on_deploy: bool):
    monkeypatch.setattr(loop, "SCHEDULE", dataclasses.replace(loop.SCHEDULE, rebuild_on_deploy=on_deploy))


def test_the_shipped_switch_is_off():
    assert load_loop_schedule().rebuild_on_deploy is False


def test_the_loop_does_not_start_a_queued_rebuild_with_the_switch_off(monkeypatch):
    _schedule(monkeypatch, True)
    assert "stale_rebuild" in loop.due_actions(LONG_AFTER, _state(), rebuild_requested_at=REQUESTED)   # the old rule
    _schedule(monkeypatch, False)
    assert "stale_rebuild" not in loop.due_actions(LONG_AFTER, _state(), rebuild_requested_at=REQUESTED)
    start, workers, line = loop.rebuild_plan(LONG_AFTER, REQUESTED)
    assert (start, workers) == (False, None)
    assert "previous build" in line and "on_deploy is false" in line and "stale_check --rebuild --force" in line


def test_the_deploy_line_and_the_loop_log_say_the_switch(monkeypatch):
    _schedule(monkeypatch, False)
    request = {"requested_at": REQUESTED.isoformat()}
    assert loop.rebuild_said(_state(), LONG_AFTER, request) == loop.REBUILD_OFF_LINE


@pytest.mark.parametrize("value", [None, "false", 0, "no"])
def test_the_switch_must_be_a_real_true_or_false(value, monkeypatch):
    import jobs.jobs as jobs_module
    thu = datetime(2026, 10, 15, 12, 0, tzinfo=IST)
    monkeypatch.setattr(jobs_module, "datetime", type("Fixed", (datetime,), {"now": classmethod(lambda cls, tz=None: thu)}))
    raw = copy.deepcopy(yaml.safe_load(CONFIG_PATH.read_text(encoding="utf-8")))
    raw["loop"]["stale_rebuild"]["on_deploy"] = value
    with pytest.raises(ConfigError):
        parse_config(raw)


# -- the after-close backtest_stale_rebuild and the nightly backtest_run -----------------------------------------

STALE_OLD = {"state": "STALE", "reason": "code changed", "version": "v-new", "built_for": "v-old"}


def _stub(monkeypatch, status, on_deploy):
    calls = []
    monkeypatch.setattr(stale_check, "status", lambda: status)
    monkeypatch.setattr(stale_check, "rebuild_on_deploy", lambda: on_deploy)
    monkeypatch.setattr(stale_check, "rebuild_running", lambda: False)
    monkeypatch.setattr(stale_check, "in_live_window", lambda: False)
    monkeypatch.setattr(stale_check, "seconds_until_live_window", lambda: None)
    monkeypatch.setattr("backtest.core.data_root", lambda bt: None)
    monkeypatch.setattr(cli, "main", lambda argv: calls.append(argv) or 0)
    return calls


def test_the_after_close_rebuild_skips_a_version_change_with_the_switch_off(monkeypatch, capsys):
    calls = _stub(monkeypatch, STALE_OLD, False)
    assert stale_check.main(["--rebuild"]) == 0
    assert calls == []                                                   # old code: cli run --gate (the full rebuild)
    out = capsys.readouterr().out
    assert "rebuild skipped" in out and "v-old" in out and "v-new" in out and "on_deploy is false" in out
    assert "stale_check --rebuild --force" in out


def test_the_hand_start_still_rebuilds(monkeypatch):
    calls = _stub(monkeypatch, STALE_OLD, False)
    assert stale_check.main(["--rebuild", "--force", "--workers", "2"]) == 0
    assert calls == [["run", "--gate", "--workers", "2"]]


def test_the_switch_on_rebuilds_as_before(monkeypatch):
    calls = _stub(monkeypatch, STALE_OLD, True)
    assert stale_check.main(["--rebuild"]) == 0
    assert calls == [["run", "--gate"]]


def test_no_cache_at_all_still_builds_one(monkeypatch):
    calls = _stub(monkeypatch, {**STALE_OLD, "built_for": None, "reason": "no backtest cache yet"}, False)
    assert stale_check.main(["--rebuild"]) == 0
    assert calls == [["run", "--gate"]]


def test_the_deploys_request_still_records_the_change(monkeypatch, tmp_path):
    _stub(monkeypatch, STALE_OLD, False)
    monkeypatch.setattr(stale_check, "request_root", lambda: tmp_path)
    assert stale_check.main(["--request"]) == 3
    assert stale_check.rebuild_request(tmp_path)["version"] == "v-new"


def test_the_nightly_run_skips_the_version_recompute_and_reports_a_normal_night(monkeypatch, capsys, tmp_path):
    calls = _stub(monkeypatch, STALE_OLD, False)
    monkeypatch.setattr(run_wait, "run", lambda *a, **k: calls.append("run") or 0)
    from shared.contracts import batch_result
    result = tmp_path / "result.json"
    monkeypatch.setenv(batch_result.ENV, str(result))
    assert run_wait.main(["--session", "2026-11-18", "--gate"]) == 0
    assert calls == []                                                   # old code: run_wait.run -> cli run (replay)
    assert "rebuild skipped" in capsys.readouterr().out
    data = batch_result.read(result)
    assert batch_result.judge(data, True)[0] == "OK" and data["version_mismatch_skipped"] is True


def test_the_nightly_run_keeps_its_work_when_current_forced_or_the_switch_is_on(monkeypatch):
    calls = _stub(monkeypatch, {"state": "CURRENT", "version": "v-new", "built_for": "v-new", "reason": ""}, False)
    monkeypatch.setattr(run_wait, "run", lambda *a, **k: calls.append("run") or 0)
    assert run_wait.main(["--session", "2026-11-18", "--gate"]) == 0
    assert calls == ["run"]
    calls.clear()
    monkeypatch.setattr(stale_check, "status", lambda: STALE_OLD)
    assert run_wait.main(["--session", "2026-11-18", "--gate", "--force"]) == 0
    assert calls == ["run"]
    calls.clear()
    monkeypatch.setattr(stale_check, "rebuild_on_deploy", lambda: True)
    assert run_wait.main(["--session", "2026-11-18", "--gate"]) == 0
    assert calls == ["run"]
