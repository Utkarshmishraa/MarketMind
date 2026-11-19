"""T-3342: the lost-live-data alert carries its reason (what was lost, which minutes, the source, whether a planned deploy
ran) for the alert strip. Live 12 Nov 2026: the 11 Nov capture loss (fired 04:04 IST, during the night deploy) had no reason
line. T-4259: it is no longer a Desk row at all (the old impact banding went with it). It never restarts anything.
Simulated rows, fixed clocks, the real session calendar."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest

from ideas import desk_view
from ideas.alerts import feed, ops_facts, service
from ideas.ideas.store import IdeaStore

IST = timezone(timedelta(hours=5, minutes=30))
NIGHT_DEPLOY = datetime(2026, 11, 12, 4, 4, tzinfo=IST)      # the planned night deploy
# the live row as /monitor served it on 12 Nov (stored before T-3342: no why, spans or source), SIMULATED values
LIVE_ROW = {"event_id": "CAPTURE_LOSS:2026-11-11:PARTLY", "alert_id": "2b7cbf11ea303d448583528f", "kind": "CAPTURE_LOSS",
            "event_type": "CAPTURE_LOSS", "category": "DATA", "severity": "action", "alert_state": "FIRING", "acked": False,
            "fired_at": "2026-11-11T22:34:39+00:00",
            "capture": {"session": "2026-11-11", "symbols": ["SIMIDX"], "symbol_count": 1, "minutes": 360,
                        "whole_day": ["SIMIDX"], "repair_tonight": False,
                        "repair": "Cannot be repaired from the archive tonight: Kite's history returned nothing for 1 of "
                                  "them. Those minutes stay missing in replays."}}
LOSS = {"session": "2026-11-11", "verdict": "LOSS", "plain": "SIMULATED Data lost on Wed 11 Nov.",
        "indices": {"absent": [], "lost": {}, "minutes_each": 360},
        "stocks": {"absent": [], "lost": {"SIMA": ["10:01", "10:02"], "SIMB": ["10:01", "10:02", "10:40"]},
                   "outage_minutes": ["10:01", "10:02"], "minutes_each": 360}}


@pytest.fixture
def store(tmp_path):
    s = IdeaStore(tmp_path / "orchestrator.sqlite3", "LIVE")
    s.initialize()
    return s


def test_the_alert_carries_which_minutes_the_source_and_the_planned_deploy(store, tmp_path):
    (tmp_path / "status.json").write_text(json.dumps({"maintenance": True}), encoding="utf-8")
    deploying = ops_facts.read_deploying(tmp_path)
    assert deploying is True and ops_facts.read_deploying(tmp_path / "none") is False
    at = NIGHT_DEPLOY.astimezone(timezone.utc)
    with store.connect() as conn:
        assert ops_facts.report_capture_in(conn, LOSS, at, deploying=deploying)["fired"] == 1
        (alert,) = [a for a in service.read(conn, open_only=True, now=at) if a["producer"] == ops_facts.CAPTURE_CHECK]
        (row,) = [r for r in feed.service_only(conn, at) if r["event_type"] == "CAPTURE_LOSS"]
    detail = alert["detail"]
    assert detail["spans"] == "10:01-10:02, 10:40" and detail["deploying"] is True
    assert detail["source"].startswith("a stream outage") and "10:01-10:02" in detail["source"]
    why = detail["why"]
    assert why.startswith("Wed 11 Nov: SIMB and SIMA lost 5 minutes (10:01-10:02, 10:40)")
    assert "planned deploy" in why and "Nothing was restarted" in why
    assert row["capture"]["why"] == why and "service" not in row   # never a restart offer
    assert desk_view._alerts({"alerts": [row], "as_of": at.isoformat()}, set()) == []   # T-4259: the alert strip's, not a Desk row
