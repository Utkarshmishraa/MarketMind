"""T-1358 (live 23 Oct: after in-session hotfixes every gate verdict stayed CONFIG_VERSION_MISMATCH, without a backtest
figure, until the 02:00 backtest_run): the jobs scheduler rebuilds a stale gate cache after each session's close, with
one worker, and a CURRENT cache costs nothing."""
from __future__ import annotations

from datetime import date, datetime

from jobs.jobs import IST, load_settings
from backtest.core import cli, stale_check   # T-4136: cli binds the real data_root before any test replaces it


def _job():
    settings = load_settings()
    return settings, next(j for j in settings.jobs if j.name == "backtest_stale_rebuild")


def test_the_after_close_job_rebuilds_with_one_worker_at_the_first_pass_after_the_close():
    settings, job = _job()
    assert job.module == "backtest.core.stale_check"
    assert tuple(job.args) == ("--rebuild",)   # owner 10 Nov 2026: workers by the one rule, not one
    assert job.kite_heavy is True and job.trading_days_only is True and job.night_hold is False
    day = date(2026, 10, 26)
    assert job.due_at(day, settings.close_on(day)) == datetime(2026, 10, 26, 16, 0, tzinfo=IST)


def _patch(monkeypatch, state):
    calls = []
    monkeypatch.setattr(stale_check, "status", lambda: {"state": state, "reason": "code changed", "version": "v-new"})
    monkeypatch.setattr(stale_check, "rebuild_running", lambda: False)
    monkeypatch.setattr(stale_check, "in_live_window", lambda: False)
    monkeypatch.setattr(stale_check, "seconds_until_live_window", lambda: None)
    monkeypatch.setattr("backtest.core.data_root", lambda bt: None)
    monkeypatch.setattr(cli, "main", lambda argv: calls.append(argv) or 0)
    return calls


def test_a_stale_cache_is_rebuilt_with_the_requested_workers(monkeypatch):
    calls = _patch(monkeypatch, "STALE")
    assert stale_check.main(["--rebuild", "--workers", "1"]) == 0
    assert calls == [["run", "--gate", "--workers", "1"]]


def test_a_current_cache_starts_nothing(monkeypatch):
    calls = _patch(monkeypatch, "CURRENT")
    assert stale_check.main(["--rebuild", "--workers", "1"]) == 0
    assert calls == []
