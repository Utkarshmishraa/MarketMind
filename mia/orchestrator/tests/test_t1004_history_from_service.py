"""T-1004 (R-110): alert history reads the one alert service instead of re-selecting and re-tiering inbox rows. The old
mirror never recorded the alerts the service derives itself (Desk checks such as QUOTE_STALE, no inbox row behind
them); history now has every firing, keyed by the producer's row or, without one, by the alert key."""
from __future__ import annotations

from datetime import datetime, timezone

from orchestrator import alert_history
from orchestrator.alerts import service
from orchestrator.alerts.model import Fact
from orchestrator.ideas.store import IdeaStore

AT = datetime(2026, 10, 19, 5, 30, tzinfo=timezone.utc)   # Monday 11:00 IST


def test_a_server_derived_desk_alert_is_in_the_day_history(tmp_path):
    store = IdeaStore(tmp_path / "ideas.sqlite3", "LIVE")
    store.initialize()
    fact = Fact(kind="QUOTE_STALE", subject="pos:p2", severity="action", producer="desk-derived", producer_ref="",
                at=AT, data_as_of=AT, title="NIFTY 25200 CE quote is stale", category="POSITION", position_id="p2")
    with store.connect() as conn:
        res = service.report_in(conn, fact, now=AT)
    rows = alert_history.default_source(store)("2026-10-19")
    [row] = [r for r in rows if r["event_type"] == "QUOTE_STALE"]
    assert row["event_id"] == res["alert_key"] and row["tier"] == "action" and row["position_id"] == "p2"
    assert row["name"] == "NIFTY 25200 CE quote is stale"
