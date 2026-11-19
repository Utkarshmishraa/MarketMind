"""T-1063: after a deploy the backtest cache is checked against the version this code computes; a rebuild that is
already running is never started twice; inside 08:15-15:45 IST on a trading day no rebuild starts."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from backtest.core import gate_store, stale_check


def _store(tmp_path, monkeypatch):
    path = tmp_path / "gate.sqlite3"
    store = gate_store.GateStore(path)
    store.initialize()
    monkeypatch.setenv("MIA_BACKTEST_DATA_DIR", str(tmp_path))   # T-4136: never a stand-in a lazily imported module copies
    monkeypatch.setattr(gate_store, "store_path", lambda root, bt: path)
    return store


def test_a_running_rebuild_blocks_a_second_one_and_a_finished_or_crashed_one_does_not(tmp_path, monkeypatch):
    """Owner brief 10 Nov 2026: 'running' is a held lock (the rebuild lock or the run lock), never the gate store's
    unfinished run row (the cli writes that row only at its very end, so the old check never saw a running rebuild)."""
    from backtest.core.cli import single_run_lock
    _store(tmp_path, monkeypatch)
    assert stale_check.rebuild_running(tmp_path) is False
    rebuild = stale_check.rebuild_lock(tmp_path)
    assert stale_check.rebuild_running(tmp_path) is True
    rebuild.close()                                               # the rebuild ended (or was killed: the OS closes it)
    assert stale_check.rebuild_running(tmp_path) is False
    run = single_run_lock(tmp_path)                               # the chain's backtest_run computes
    assert stale_check.rebuild_running(tmp_path) is True
    run.close()
    assert stale_check.rebuild_running(tmp_path) is False


def test_status_names_the_versions(tmp_path, monkeypatch):
    store = _store(tmp_path, monkeypatch)
    monkeypatch.setattr(gate_store, "gate_config_version", lambda *a, **k: "v-new")
    run = store.begin_run("v-old", None)
    store.finish_run(run, "v-old", [], [], 0)
    s = stale_check.status()
    assert s["state"] == "STALE" and s["built_for"] == "v-old" and "v-new" in s["reason"]


def test_no_rebuild_inside_market_hours_on_a_trading_day(monkeypatch):
    monkeypatch.setattr("ideas.ideas.ban_gate.trading_day", lambda d: (d.weekday() < 5, ""))
    ist = timezone(timedelta(hours=5, minutes=30))
    assert stale_check.in_live_window(datetime(2026, 10, 19, 10, 0, tzinfo=ist)) is True
    assert stale_check.in_live_window(datetime(2026, 10, 19, 3, 30, tzinfo=ist)) is False
    assert stale_check.in_live_window(datetime(2026, 10, 18, 10, 0, tzinfo=ist)) is False   # Sunday
