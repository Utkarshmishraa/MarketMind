"""T-2898 (5 Nov morning review: the ideas database had index_near_misses rows but nothing could read them over HTTP, so
T-2040 could not be checked live): GET /api/ideas/list/index-near-misses?session= serves a session's near-miss rows
(journal.near_misses). Fails on the old code: no such route. SIMULATED rows, fixed dates; no Kite, no network."""
from datetime import date, datetime

from ideas.ideas import journal
from ideas.ideas.series import IST
from ideas.tests.test_monitor_links import client  # noqa: F401  (fixture)

DAY = date(2026, 11, 2)


def test_a_sessions_near_misses_are_readable(client):
    c, store, _ = client
    at = datetime(2026, 11, 2, 10, 0, tzinfo=IST)
    journal.record_near_miss(store, "NIFTY 50", {"side": "CE", "blocked_by": "previous_day_level",
                                                 "closest_points": 11.0}, at, DAY)
    journal.record_near_miss(store, "NIFTY 50", {"side": "PE", "blocked_by": "hold", "best_hold_minutes": 4}, at, DAY)
    got = c.get("/api/ideas/list/index-near-misses", params={"session": "2026-11-02"})
    assert got.status_code == 200, got.text
    body = got.json()
    assert body["session"] == "2026-11-02" and body["count"] == 2
    assert [(r["symbol"], r["side"], r["blocked_by"]) for r in body["items"]] == [
        ("NIFTY 50", "CE", "previous_day_level"), ("NIFTY 50", "PE", "hold")]
    assert body["items"][0]["trace"]["closest_points"] == 11.0
    empty = c.get("/api/ideas/list/index-near-misses", params={"session": "2026-11-03"}).json()
    assert empty["count"] == 0 and empty["items"] == []
    assert c.get("/api/ideas/list/index-near-misses", params={"session": "2 Nov"}).status_code == 422
