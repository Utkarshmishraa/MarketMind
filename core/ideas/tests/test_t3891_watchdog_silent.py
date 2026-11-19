"""T-3891 (system check 17 Nov 2026): a stopped host watchdog would silence the price-stream alert.

Old code: a service-alerts.json that is missing or older than WATCHDOG_STALE_SECONDS changed nothing, so with the
watchdog task stopped a later stall of the collector raised no alert in session. Now, in session, that silence is ONE
"Host watchdog not reporting" alert, and the Ideas service reads the collector's own readiness as a second signal while
it lasts; the first fresh watchdog report resolves both. Fixed clock on a verified trading day (17 Nov 2026, the real
session schedule), a real ideas store, a fake collector read; no network. Every row SIMULATED."""
from __future__ import annotations

import json
from datetime import datetime, timedelta

import pytest

from ideas.alerts import ops_facts, service, watchdog_silent
from ideas.ideas.store import IdeaStore
from shared.session import IST

IN_SESSION = datetime(2026, 11, 17, 11, 20, tzinfo=IST)
AFTER_CLOSE = datetime(2026, 11, 17, 19, 0, tzinfo=IST)
FLOWING = ({"readiness": {"state": "READY", "ticks_flowing": True, "last_tick_age_s": 0.4}}, None)
SILENT_STREAM = ({"readiness": {"state": "NOT_READY", "ticks_flowing": False, "last_tick_age_s": 95.0}}, None)


@pytest.fixture
def store(tmp_path):
    s = IdeaStore(tmp_path / "orchestrator.sqlite3", "LIVE")
    s.initialize()
    return s


def write(folder, checked: datetime, incidents=()) -> None:
    (folder / ops_facts.ALERTS_FILE).write_text(json.dumps(
        {"schema": ops_facts.SCHEMA, "checked_at": checked.isoformat(), "in_session": True,
         "incidents": list(incidents)}), encoding="utf-8")


def open_alerts(store, now):
    with store.connect() as conn:
        return [a for a in service.read(conn, open_only=True, now=now) if a["producer"] == "watchdog"]


def test_in_session_an_old_watchdog_report_is_one_alert_and_never_a_second(store, tmp_path):
    write(tmp_path, IN_SESSION - timedelta(minutes=11))
    out = ops_facts.report_from_watchdog(store, IN_SESSION, state_dir=tmp_path, collector=lambda: FLOWING)
    assert out["watchdog"]["fired"] == 1                      # old code: {"skipped": ...} and no alert at all
    for i in range(1, 5):                                     # the worker pass runs every 30 s
        later = IN_SESSION + timedelta(seconds=30 * i)
        assert ops_facts.report_from_watchdog(store, later, state_dir=tmp_path,
                                              collector=lambda: FLOWING)["watchdog"]["fired"] == 0
    (alert,) = open_alerts(store, IN_SESSION + timedelta(minutes=3))
    assert alert["kind"] == "SERVICE_DOWN" and alert["severity"] == "critical"
    assert alert["title"] == "Host watchdog not reporting since 11:09: a stopped service would raise no alert"
    assert alert["detail"]["restart_offer"] is False and "11 min old" in alert["detail"]["what"]


def test_a_missing_report_in_session_is_the_same_one_alert(store, tmp_path):
    out = ops_facts.report_from_watchdog(store, IN_SESSION, state_dir=tmp_path / "missing", collector=lambda: FLOWING)
    (alert,) = open_alerts(store, IN_SESSION)
    assert out["watchdog"]["fired"] == 1 and alert["title"].startswith("Host watchdog not reporting:")


def test_while_the_watchdog_is_silent_the_collectors_own_readiness_raises_the_stream_alert(store, tmp_path):
    write(tmp_path, IN_SESSION - timedelta(minutes=30))
    out = ops_facts.report_from_watchdog(store, IN_SESSION, state_dir=tmp_path, collector=lambda: SILENT_STREAM)
    assert out["watchdog"]["fired"] == 2
    titles = sorted(a["title"] for a in open_alerts(store, IN_SESSION))
    assert titles[1] == "Live price stream down in session: ticks are not arriving"
    stream = next(a for a in open_alerts(store, IN_SESSION) if a["detail"]["service"] == "collector")
    assert "last tick is 95 s old" in stream["detail"]["what"] and stream["detail"]["restart_offer"] is False
    # a collector that does not answer at all is the same alert, not a second one
    later = IN_SESSION + timedelta(minutes=1)
    assert ops_facts.report_from_watchdog(store, later, state_dir=tmp_path,
                                          collector=lambda: (None, "ConnectTimeout"))["watchdog"]["fired"] == 0
    # ticks flow again: the stream alert resolves, the watchdog's stays
    later = IN_SESSION + timedelta(minutes=2)
    assert ops_facts.report_from_watchdog(store, later, state_dir=tmp_path,
                                          collector=lambda: FLOWING)["watchdog"]["resolved"] == 1
    assert [a["detail"]["service"] for a in open_alerts(store, later)] == ["watchdog"]


def test_the_first_fresh_report_resolves_both_and_the_collector_is_not_asked(store, tmp_path):
    write(tmp_path, IN_SESSION - timedelta(minutes=30))
    ops_facts.report_from_watchdog(store, IN_SESSION, state_dir=tmp_path, collector=lambda: SILENT_STREAM)
    later = IN_SESSION + timedelta(minutes=5)
    write(tmp_path, later)

    def never():
        raise AssertionError("the collector is asked only while the watchdog is silent")
    out = ops_facts.report_from_watchdog(store, later, state_dir=tmp_path, collector=never)
    assert out["resolved"] == 2 and "watchdog" not in out and open_alerts(store, later) == []


def test_outside_the_session_a_silent_watchdog_is_not_judged(store, tmp_path):
    write(tmp_path, AFTER_CLOSE - timedelta(hours=2))

    def never():
        raise AssertionError("no collector read off-market")
    out = ops_facts.report_from_watchdog(store, AFTER_CLOSE, state_dir=tmp_path, collector=never)
    assert out["skipped"] and "watchdog" not in out and open_alerts(store, AFTER_CLOSE) == []
    saturday = datetime(2026, 11, 21, 11, 20, tzinfo=IST)
    assert watchdog_silent.silent_in_session(None, False, saturday) is None


def test_a_machine_without_a_watchdog_folder_is_not_judged(store, monkeypatch):
    monkeypatch.delenv("MARKETMIND_STATE_DIR", raising=False)

    def never():
        raise AssertionError("no watchdog folder: no collector read")
    out = ops_facts.report_from_watchdog(store, IN_SESSION, collector=never)
    assert "watchdog" not in out and open_alerts(store, IN_SESSION) == []
