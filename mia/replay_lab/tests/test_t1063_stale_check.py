"""T-1063: after a deploy the backtest cache is checked against the version this code computes; a rebuild that is
already running is never started twice; inside 08:15-15:45 IST on a trading day no rebuild starts."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from replay_lab.backtest import gate_store, stale_check


def _store(tmp_path, monkeypatch):
    path = tmp_path / "gate.sqlite3"
    store = gate_store.GateStore(path)
    store.initialize()
    monkeypatch.setattr("replay_lab.backtest.data_root", lambda bt: tmp_path)
    monkeypatch.setattr(gate_store, "store_path", lambda root, bt: path)
    return store


def test_a_running_rebuild_blocks_a_second_one_and_a_stale_old_run_does_not(tmp_path, monkeypatch):
    store = _store(tmp_path, monkeypatch)
    now = datetime(2026, 10, 19, 3, 30, tzinfo=timezone.utc)
    run = store.begin_run("v-new", None)
    with store.connect() as conn:
        conn.execute("UPDATE runs SET started_at=? WHERE run_id=?", ((now - timedelta(minutes=10)).isoformat(), run))
    assert stale_check.rebuild_running(now) is True
    assert stale_check.rebuild_running(now + timedelta(hours=4)) is False   # crashed long ago: not blocking
    store.finish_run(run, "v-new", [], [], 0)
    assert stale_check.rebuild_running(now) is False


def test_status_names_the_versions(tmp_path, monkeypatch):
    store = _store(tmp_path, monkeypatch)
    monkeypatch.setattr(gate_store, "gate_config_version", lambda *a, **k: "v-new")
    run = store.begin_run("v-old", None)
    store.finish_run(run, "v-old", [], [], 0)
    s = stale_check.status()
    assert s["state"] == "STALE" and s["built_for"] == "v-old" and "v-new" in s["reason"]


def test_no_rebuild_inside_market_hours_on_a_trading_day(monkeypatch):
    monkeypatch.setattr("orchestrator.ideas.ban_gate.trading_day", lambda d: (d.weekday() < 5, ""))
    ist = timezone(timedelta(hours=5, minutes=30))
    assert stale_check.in_live_window(datetime(2026, 10, 19, 10, 0, tzinfo=ist)) is True
    assert stale_check.in_live_window(datetime(2026, 10, 19, 3, 30, tzinfo=ist)) is False
    assert stale_check.in_live_window(datetime(2026, 10, 18, 10, 0, tzinfo=ist)) is False   # Sunday
