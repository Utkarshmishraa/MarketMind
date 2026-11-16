"""Review A F-12 (T-3740): an options alert lane that failed on every close wrote one warning line and a string into
the service state that nothing read: no alert. Now two closes in a row that fail raise the one Ideas monitoring alert
(cause OPTION_LANE_FAILED, read on the next worker pass) and a close that finishes clears it. A real temp store, the
lane's run mocked, fixed instants; SIMULATED. Fails on the code before review A F-12 (no cause, no alert)."""
from __future__ import annotations

import asyncio
import json
from datetime import timedelta

import pytest

import shared.session
from datetime import date
from ideas.ideas import monitor
from ideas.ideas.option_lane import live, runner
from ideas.ideas.store import IdeaStore

OPENED = shared.session.session_open_at(date(2026, 11, 6))


@pytest.fixture
def store(tmp_path):
    s = IdeaStore(tmp_path / "orchestrator.sqlite3", "LIVE")
    s.initialize()
    return s


class FakeService:
    def __init__(self, store):
        self.store, self.state, self.clock = store, {}, lambda: OPENED
        self.sessions = None


def _close(lane, monkeypatch, minute: int, fails: bool) -> None:
    async def run(at, deps):
        if fails:
            raise RuntimeError("one bad row")
        return []
    monkeypatch.setattr(runner, "run_bar_close", run)

    async def one_close():
        await lane.start(OPENED + timedelta(minutes=minute))
    asyncio.run(one_close())


def _lane(store) -> live.LiveLane:
    lane = live.LiveLane(FakeService(store))

    async def deps():
        return None
    lane.deps = deps
    return lane


def test_two_failed_lane_closes_in_a_row_raise_the_monitoring_alert_and_a_finished_close_clears_it(store, monkeypatch):
    lane = _lane(store)
    _close(lane, monkeypatch, 5, fails=True)
    assert monitor.LANE_FAILED_CAUSE not in monitor.monitoring_causes(store, {}, None)   # one close: not yet
    _close(lane, monkeypatch, 6, fails=True)
    assert monitor.monitoring_causes(store, {}, None) == [monitor.LANE_FAILED_CAUSE]
    monitor.report_monitoring(store, {}, None, OPENED + timedelta(minutes=6, seconds=30))
    with store.connect() as conn:
        row = conn.execute("SELECT detail_json FROM alerts WHERE kind='MONITORING_FAILED'").fetchone()
    assert row is not None and json.loads(row[0])["causes"] == [monitor.LANE_FAILED_CAUSE]
    _close(lane, monkeypatch, 7, fails=False)
    assert monitor.monitoring_causes(store, {}, None) == []


def test_a_single_failed_close_between_good_ones_never_alerts(store, monkeypatch):
    lane = _lane(store)
    for minute, fails in ((5, True), (6, False), (7, True)):
        _close(lane, monkeypatch, minute, fails)
    assert monitor.monitoring_causes(store, {}, None) == []
