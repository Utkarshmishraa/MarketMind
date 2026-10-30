"""T-2407 (perf sweep 30 Oct: alerts/history p95 0.76-0.9 s in the session, ~35 ms alone).

Root cause: every GET re-read all of the day's alerts from the alert service (up to 5000 rows plus the held-idea tier
rule) and re-inserted each one into the history mirror, although a history row can only be new after an alert fired.
Now the mirror is synced again only after an alert_raised hint, or once its last sync is SYNC_SECONDS old.

Fixed monotonic clock, SIMULATED alerts, a temporary database; no network."""
from __future__ import annotations

from orchestrator import alert_history as ah
from orchestrator.alert_history import AlertHistory
from orchestrator.events import DecisionEvents
from orchestrator.storage import Repository

DAY = "2026-10-06"


def test_t2407_the_mirror_is_synced_only_after_a_new_alert_or_the_window(tmp_path):
    alerts = [{"event_id": "e1", "event_at": "2026-10-06T04:00:00+00:00", "tier": "action", "event_type": "IDEA"}]
    reads, now = [], {"t": 100.0}

    def source(day):
        reads.append(day)
        return list(alerts)
    hist = AlertHistory(Repository(tmp_path / "o.sqlite3"), source=source, monotonic=lambda: now["t"])
    hist.change_bus = bus = DecisionEvents()
    assert hist.day(DAY)["count"] == 1 and reads == [DAY]
    bus.change("monitor_changed", ["live:all"])            # an unrelated change
    assert hist.day(DAY)["count"] == 1 and reads == [DAY]   # old code: every read re-read and re-inserted every alert

    alerts.append({"event_id": "e2", "event_at": "2026-10-06T04:05:00+00:00", "tier": "info", "event_type": "STOP"})
    bus.change("alert_raised", ["e2"])                     # a new alert fired: the next read syncs it
    assert hist.day(DAY)["count"] == 2 and reads == [DAY, DAY]

    alerts.append({"event_id": "e3", "event_at": "2026-10-06T04:06:00+00:00", "tier": "info", "event_type": "X"})
    assert hist.day(DAY)["count"] == 2                      # written without a hint: not yet ...
    now["t"] += ah.SYNC_SECONDS
    assert hist.day(DAY)["count"] == 3 and len(reads) == 3  # ... at the latest SYNC_SECONDS later


def test_t2407_without_a_change_bus_every_read_syncs(tmp_path):
    reads = []
    hist = AlertHistory(Repository(tmp_path / "o.sqlite3"), source=lambda day: reads.append(day) or [])
    hist.day(DAY)
    hist.day(DAY)
    assert reads == [DAY, DAY]
