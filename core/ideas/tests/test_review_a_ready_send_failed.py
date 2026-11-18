"""Review A F-19 (T-3740): a confirmed "ready" alert that could not be sent (alerts.service.lifecycle_in SEND_FAILED),
or a lifecycle pass that failed, was one counter nobody read or one warning line. Now two worker passes in a row raise
the one monitoring alert (cause READY_ALERT_NOT_SENT) and a clean pass clears it. Fixed instants, a real temp store,
lifecycle_in mocked; SIMULATED. Fails on the code before review A F-19 (no cause, no alert)."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest

from ideas.alerts import service
from ideas.ideas import desk_action, monitor_build, monitor_cards
from ideas.ideas import monitor_settings
from ideas.ideas.store import IdeaStore

T0 = datetime(2026, 11, 6, 5, 5, 13, tzinfo=timezone.utc)   # 10:35:13 IST, SIMULATED


@pytest.fixture
def store(tmp_path):
    s = IdeaStore(tmp_path / "orchestrator.sqlite3", "LIVE")
    s.initialize()
    return s


def _pass(store, monkeypatch, outcome, at):
    """One worker pass's Desk stamp with lifecycle_in giving ``outcome`` (a dict of counts, or an exception)."""
    def lifecycle_in(*_a, **_k):
        if isinstance(outcome, Exception):
            raise outcome
        return outcome
    monkeypatch.setattr(desk_action, "stamp", lambda lanes, ready=None, seen=None: [])
    monkeypatch.setattr(service, "lifecycle_in", lifecycle_in)
    monitor_cards._stamp_desk(store, {}, at, True)
    monitor_build.report_monitoring(store, {}, None, at)


def _monitoring(store) -> dict | None:
    with store.connect() as conn:
        row = conn.execute("SELECT state, detail_json FROM alerts WHERE kind='MONITORING_FAILED'").fetchone()
    return None if row is None else {"state": row[0], "detail": json.loads(row[1] or "{}")}


def test_two_passes_in_a_row_that_could_not_send_a_ready_alert_raise_the_monitoring_alert(store, monkeypatch):
    _pass(store, monkeypatch, {"SEND_FAILED": 1}, T0)
    assert monitor_settings.READY_SEND_CAUSE not in monitor_build.monitoring_causes(store, {}, None)   # one pass: not yet
    _pass(store, monkeypatch, {"SEND_FAILED": 1}, T0 + timedelta(seconds=30))
    assert monitor_settings.READY_SEND_CAUSE in monitor_build.monitoring_causes(store, {}, None)
    monitor_build.report_monitoring(store, {}, None, T0 + timedelta(seconds=31))
    alert = _monitoring(store)
    assert alert is not None and alert["detail"]["causes"] == [monitor_settings.READY_SEND_CAUSE]


def test_a_failing_lifecycle_pass_counts_and_a_clean_pass_clears_the_cause(store, monkeypatch):
    _pass(store, monkeypatch, RuntimeError("store locked"), T0)
    _pass(store, monkeypatch, {"SEND_FAILED": 1}, T0 + timedelta(seconds=30))
    assert monitor_build.monitoring_causes(store, {}, None) == [monitor_settings.READY_SEND_CAUSE]
    _pass(store, monkeypatch, {"READY": 1}, T0 + timedelta(seconds=60))
    assert monitor_build.monitoring_causes(store, {}, None) == []


def test_a_send_failure_names_its_idea_in_the_log(store, monkeypatch, caplog):
    """lifecycle_in itself: a confirmed idea whose alert could not be built is logged with its idea id."""
    from ideas.alerts import lifecycle
    monkeypatch.setattr(service, "_send", lambda *a, **k: None)
    monkeypatch.setattr(lifecycle, "_confirmed", lambda track, now, cfg: True)
    row = {"desk_action": desk_action.TAKE, "why_take": "Risk checks pass", "status": "PENDING_APPROVAL",
           "payload": {"idea_id": "I-SIM-1", "event_type": "NEW_IDEA"}, "symbol": "SIMULATED"}
    with store.connect() as conn:
        out = service.lifecycle_in(conn, [(row, "take")], T0)
    assert out.get("SEND_FAILED") == 1
    assert any("alert_send_failed idea_id=I-SIM-1" in r.getMessage() for r in caplog.records)
