"""Owner 18 Nov 2026 07:20 ("keep the backtest running ... this should be the setting for the entire day today"): on the
one IST date named by deploy/ops.conf REBUILD_IN_SESSION_ON the stale-cache rebuild starts and keeps running in session.
Any other date, or no date: the session hold holds it as before. Only the rebuild: no other job, no deploy rule changes.
Fails on the old code: no such setting existed (the rebuild refused in session and stopped itself at 08:15)."""
from __future__ import annotations

from datetime import datetime, timedelta

import shared.session
from backtest.core import stale_check
from jobs import loop

IST = shared.session.IST
SESSION_NOON = datetime(2026, 11, 18, 12, 0, tzinfo=IST)   # a Wednesday session


def test_the_setting_names_one_date_only(monkeypatch):
    monkeypatch.setenv(shared.session.REBUILD_IN_SESSION_ENV, "2026-11-18")
    assert shared.session.rebuild_in_session_today(SESSION_NOON)
    assert not shared.session.rebuild_in_session_today(SESSION_NOON + timedelta(days=1))
    assert not shared.session.rebuild_in_session_today(SESSION_NOON, env={shared.session.REBUILD_IN_SESSION_ENV: "2026-11-17"})


def test_on_that_date_the_rebuild_neither_refuses_nor_stops_at_the_session_start(monkeypatch):
    import dataclasses   # owner 19 Nov 2026: the shipped on_deploy switch is false; this is the plan with it on
    monkeypatch.setattr(loop, "SCHEDULE", dataclasses.replace(loop.SCHEDULE, rebuild_on_deploy=True))
    monkeypatch.setenv(shared.session.REBUILD_IN_SESSION_ENV, "2026-11-18")
    assert stale_check.in_live_window(SESSION_NOON) is False
    assert stale_check.seconds_until_live_window(datetime(2026, 11, 18, 7, 30, tzinfo=IST)) is None
    start, workers, line = loop.rebuild_plan(SESSION_NOON, SESSION_NOON - timedelta(minutes=1))
    assert start is True and workers is None and "the owner's exception for today" in line


def test_on_any_other_date_the_session_hold_holds_the_rebuild(monkeypatch):
    monkeypatch.setenv(shared.session.REBUILD_IN_SESSION_ENV, "2026-11-17")
    monkeypatch.setenv("MIA_FREEZE_START", "08:15")
    monkeypatch.setenv("MIA_FREEZE_END", "15:45")
    assert stale_check.in_live_window(SESSION_NOON) is True
    start, _, _ = loop.rebuild_plan(SESSION_NOON, SESSION_NOON - timedelta(minutes=1))
    assert start is False


def test_on_that_date_the_runner_neither_caps_the_rebuild_at_the_open_nor_at_its_night_timeout():
    import inspect
    from jobs import runner
    src = inspect.getsource(runner.Runner)
    assert "in_session_rebuild = job.name == REBUILD_JOB_NAME and shared.session.rebuild_in_session_today" in src
    assert "job.kite_heavy and not in_session_rebuild" in src and "job.night_hold and not in_session_rebuild" in src
    assert runner.REBUILD_IN_SESSION_TIMEOUT_S >= 6 * 3600
