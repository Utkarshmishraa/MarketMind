"""T-3342: the Desk's lost-live-data alert carries its reason (what was lost, which minutes, the source) and is banded by
impact: a past session's loss, or one raised while a planned deploy ran, is info; act now only while its own session still
trades with real minutes lost. Live 12 Nov 2026: the 11 Nov capture loss (fired 04:04 IST, during the night deploy) sat in
Act now with no reason line. Old code: desk_view.alert_row banded every unseen action alert act and its why was None; the
capture block had no reason. It never restarts anything. Simulated rows, fixed clocks, the real session calendar."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest

from ideas import desk_view
from ideas import desk_view_words
from ideas.alerts import feed, ops_facts, service
from ideas.ideas.store import IdeaStore

IST = timezone(timedelta(hours=5, minutes=30))
NEXT_MORNING = datetime(2026, 11, 12, 11, 59, tzinfo=IST)    # the next session, in trading hours
NIGHT_DEPLOY = datetime(2026, 11, 12, 4, 4, tzinfo=IST)      # the planned night deploy
IN_SESSION = datetime(2026, 11, 11, 11, 0, tzinfo=IST)       # the lost session itself, trading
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


def test_a_past_sessions_loss_is_info_with_its_reason_not_act_now():
    row = desk_view.alert_row(LIVE_ROW, NEXT_MORNING.isoformat())
    assert row["band"] == desk_view_words.INFO   # old: act (an unseen action alert)
    assert row["why"].startswith("Wed 11 Nov: SIMIDX lost 360 minutes")   # old: None
    assert "Cannot be repaired" in row["why"] and "Nothing was restarted" in row["why"]
    rows = desk_view._alerts({"alerts": [LIVE_ROW], "as_of": NEXT_MORNING.isoformat()}, set())
    assert [r["band"] for r in rows] == [desk_view_words.INFO]


def test_raised_off_market_at_the_night_deploy_is_info():
    assert desk_view.alert_row(LIVE_ROW, NIGHT_DEPLOY.isoformat())["band"] == desk_view_words.INFO


def test_in_session_with_real_minutes_is_act_and_a_planned_deploy_makes_it_info():
    assert desk_view.alert_row(LIVE_ROW, IN_SESSION.isoformat())["band"] == desk_view_words.ACT
    planned = {**LIVE_ROW, "capture": {**LIVE_ROW["capture"], "deploying": True}}
    assert desk_view.alert_row(planned, IN_SESSION.isoformat())["band"] == desk_view_words.INFO
    none_lost = {**LIVE_ROW, "capture": {**LIVE_ROW["capture"], "minutes": 0}}
    assert desk_view.alert_row(none_lost, IN_SESSION.isoformat())["band"] == desk_view_words.INFO
    seen = {**LIVE_ROW, "acked": True}
    assert desk_view.alert_row(seen, IN_SESSION.isoformat())["band"] == desk_view_words.INFO


def test_other_alerts_keep_their_tier_band():
    other = {"alert_id": "x", "kind": "SERVICE_DOWN", "severity": "critical", "acked": False}
    assert desk_view.alert_row(other, NEXT_MORNING.isoformat())["band"] == desk_view_words.ACT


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
    desk = desk_view.alert_row(row, at.isoformat())
    assert desk["why"] == desk_view_words.plain(why, desk_view_words.WHY_MAX * 3) and desk["band"] == desk_view_words.INFO
