"""T-4259 (live 20 Nov 2026 01:24: Ideas said 'Take now 1', and the one it counted was the 'Backup drive missing' alert, a card
with 'No reason recorded for this idea' and 'No levels recorded'): a system alert is not an idea. Old code: desk_view._alerts
turned every unseen critical / action alert into an Act now row, and the compact needs_you list the bell reads counted it.
Now a service, lost-data, backup-drive or silent news-source alert is the alert strip's only: no row, no part, no count.
SIMULATED rows, no clock."""
from __future__ import annotations

from ideas import desk_view
from ideas.alerts import needs_you
from ideas.desk_view_words import ACT

BACKUP = {"alert_id": "A-DRIVE", "kind": "BACKUP_DRIVE_MISSING", "event_type": "BACKUP_DRIVE_MISSING", "category": "DATA",
          "severity": "action", "alert_state": "FIRING", "acked": False, "fired_at": "2026-11-19T14:18:00+00:00",
          "drive": {"what": "The backup drive E: is not attached."}}
SERVICE = {"alert_id": "A-SVC", "kind": "SERVICE_DOWN", "event_type": "SERVICE_DOWN", "category": "SERVICE",
           "severity": "critical", "alert_state": "FIRING", "acked": False, "fired_at": "2026-11-19T14:18:00+00:00"}
CAPTURE = {"alert_id": "A-CAP", "kind": "CAPTURE_LOSS", "event_type": "CAPTURE_LOSS", "category": "DATA", "severity": "action",
           "alert_state": "FIRING", "acked": False, "capture": {"session": "2026-11-19", "minutes": 12, "symbols": ["SIMA"]}}
NEWS = {"alert_id": "A-NEWS", "kind": "NEWS_SOURCE_SILENT", "event_type": "NEWS_SOURCE_SILENT", "category": "DATA",
        "severity": "action", "alert_state": "FIRING", "acked": False}
STOP = {"alert_id": "A-STOP", "kind": "STOP_HIT", "event_type": "STOP_HIT", "category": "OPTION_IDEA", "severity": "action",
        "alert_state": "FIRING", "acked": False, "symbol": "NIFTY", "tradingsymbol": "NIFTY26NOV25500CE",
        "fired_at": "2026-11-19T14:19:00+00:00"}


def monitor(*alerts):
    return {"as_of": "2026-11-19T14:20:00+00:00", "alerts": list(alerts), "active": [],
            "queue": {"items": [], "blocked": [], "hard_to_exit": [], "notices": [], "watch": [], "held": [], "why_none": {}}}


def test_a_system_alert_is_no_row_and_no_take_now_count():
    rows = desk_view._alerts(monitor(BACKUP, SERVICE, CAPTURE, NEWS), set())
    assert rows == []                                                  # old: the first three were Act now rows
    result = monitor(BACKUP, SERVICE, CAPTURE, NEWS)
    assert desk_view.act_rows(result) == []
    assert needs_you.needs_you(result) == {"count": 0, "items": []}


def test_an_idea_alert_still_is_a_row_beside_system_alerts():
    rows = desk_view._alerts(monitor(BACKUP, STOP), set())
    assert [r["key"] for r in rows] == ["alert:A-STOP"]
    assert needs_you.needs_you(monitor(BACKUP, STOP))["count"] == 1 and rows[0]["band"] == ACT
