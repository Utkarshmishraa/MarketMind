"""T-2695 (2 Nov: alert history listed 336 of the day's 354 alerts as FIRING while the day's alert list had every one
EXPIRED or RESOLVED): the history mirror kept the state each alert had when it was first recorded. The history read now
takes each firing's state from the one alert service (alerts.service.firing_states), the same state as the day's alert
list. SIMULATED alerts, fixed clock, a temporary database; no network."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from ideas.alert_history import AlertHistory, default_source, default_states
from ideas.alerts import service
from ideas.alerts.model import Fact
from ideas.ideas.store import IdeaStore
from ideas.storage import Repository

T0 = datetime(2026, 11, 2, 4, 0, tzinfo=timezone.utc)   # 09:30 IST, Monday 2 Nov 2026
DAY = "2026-11-02"


@pytest.fixture
def clock(monkeypatch):
    now = {"at": T0}
    monkeypatch.setattr(service, "_now", lambda: now["at"])   # the service reads (and the history source) on a fixed clock
    return now


@pytest.fixture
def store(tmp_path, clock):
    s = IdeaStore(tmp_path / "orchestrator.sqlite3", "LIVE")
    s.initialize()
    return s


def _fact(kind, subject, ref, at, severity="action") -> Fact:
    return Fact(kind=kind, subject=subject, severity=severity, producer="TEST", producer_ref=ref, at=at,
                title=f"{kind} (SIMULATED)", symbol="XSIM")


def _history(store, now, repo=None):
    return AlertHistory(repo or Repository(store.database_path), default_source(store), clock=lambda: now,
                        states=default_states(store))


def test_history_shows_each_alert_final_state_like_the_day_list(store, clock):
    with store.connect() as conn:
        a = service.report_in(conn, _fact("STOP_NEAR", "pos:P-SIM-1", "r-a", T0), T0)
        service.report_in(conn, _fact("TARGET_NEAR", "pos:P-SIM-2", "r-b", T0), T0)
    early = AlertHistory(Repository(store.database_path), default_source(store), clock=lambda: T0)
    assert {r["status"] for r in early.day(DAY)["items"]} == {"FIRING"}   # recorded while firing
    later = clock["at"] = T0 + timedelta(hours=10)   # after the close: the open one is past its TTL
    with store.connect() as conn:
        service._resolve(conn, a["alert_id"], later, "CONDITION_CLEARED", "TEST")
        service.expire_due(conn, later)
        day_list = {x["event_id"]: x["state"] for x in service.read(conn, open_only=False, day=DAY, now=later)}
    old = AlertHistory(early.repo, default_source(store), clock=lambda: later)   # the read before the fix
    assert {r["status"] for r in old.day(DAY)["items"]} == {"FIRING"}
    shown = {r["event_id"]: r["status"] for r in _history(store, later, early.repo).day(DAY)["items"]}
    assert shown == day_list == {"r-a": "RESOLVED", "r-b": "EXPIRED"}


def test_an_earlier_firing_of_a_refired_alert_reads_as_how_it_ended(store, clock):
    with store.connect() as conn:
        first = service.report_in(conn, _fact("STOP_NEAR", "pos:P-SIM-1", "r-1", T0), T0)
    repo = Repository(store.database_path)
    _history(store, T0, repo).day(DAY)
    again = clock["at"] = T0 + timedelta(hours=1)   # after the cooldown: a second firing of the same alert
    with store.connect() as conn:
        service._resolve(conn, first["alert_id"], T0 + timedelta(minutes=5), "CONDITION_CLEARED", "TEST")
        second = service.report_in(conn, _fact("STOP_NEAR", "pos:P-SIM-1", "r-2", again), again)
    assert second["alert_id"] == first["alert_id"] and second["alert_key"] != first["alert_key"]
    shown = {r["event_id"]: r["status"] for r in _history(store, again, repo).day(DAY)["items"]}
    assert shown == {"r-1": "RESOLVED", "r-2": "FIRING"}


def test_without_a_state_source_the_recorded_state_is_kept(tmp_path):
    hist = AlertHistory(Repository(tmp_path / "o.sqlite3"),
                        source=lambda day: [{"event_id": "e1", "event_at": "2026-11-02T04:00:00+00:00",
                                             "tier": "info", "status": "FIRING", "event_type": "X"}])
    assert hist.day(DAY)["items"][0]["status"] == "FIRING"
