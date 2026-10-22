"""T-1220 (Liquide study 22 Oct): the Desk's "Options to watch" list. SIMULATED ideas only.

Read model over the idea store's own statuses and events (desk_watch.tracking_list), served on the existing read-only
GET /api/orchestrator/desk/watch as ``tracking``: contracts still waiting (APPROACHING / WATCHING / WAITING FOR ENTRY),
triggered today and ended (entry not triggered / cancelled), each with the level, the event that set it, source and age.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from fastapi import FastAPI
from fastapi.testclient import TestClient

from orchestrator import desk_watch as dw

IST = timezone(timedelta(hours=5, minutes=30))
DAY = date(2026, 10, 22)
NOW = datetime(2026, 10, 22, 12, 30, tzinfo=IST)


def ist(hm: str) -> str:
    h, m = map(int, hm.split(":"))
    return datetime(2026, 10, 22, h, m, tzinfo=IST).isoformat()


def staged(idea_id, status, events, symbol="VBL", option_type="PE", entry=0.0, family="STAGED_BREAKDOWN", day=DAY):
    return {"idea_id": idea_id, "family": family, "symbol": symbol, "status": status, "entry": entry,
            "opened_session": day.isoformat(),
            "contract": {"tradingsymbol": f"{symbol}26OCT420{option_type}", "label": f"{symbol} 28 OCT 420 {option_type}",
                         "option_type": option_type},
            "events": events}


def ideas():
    return [
        staged("w1", "WATCH", [{"type": "WATCHLIST", "at": ist("09:58"), "price": 9.5, "detail": {"level": 431.25},
                                "data_source": "kite"}]),
        staged("a1", "APPROACHING", [{"type": "APPROACHING", "at": ist("12:20"), "price": 22710.0,
                                      "detail": {"level": 22700.0}}], symbol="NIFTY", option_type="CE",
               family="STAGED_BREAKOUT"),
        staged("p1", "PENDING", [{"type": "WATCHLIST", "at": ist("11:52"), "detail": {"level": 1870.0}},
                                 {"type": "IDEA", "at": ist("12:07"), "price": 31.5, "detail": {"stop": 25.0}}],
               symbol="HINDUNILVR", entry=31.5),
        staged("t1", "ACTIVE", [{"type": "IDEA", "at": ist("10:18"), "price": 12.0, "detail": {}},
                                {"type": "ACTIVATED", "at": ist("10:24"), "price": 12.0, "detail": {}}], entry=12.0),
        staged("x1", "EXPIRED", [{"type": "IDEA", "at": ist("10:30"), "price": 20.0, "detail": {}},
                                 {"type": "IDEA_EXPIRED", "at": ist("12:00"), "price": 20.0,
                                  "detail": {"reason": "entry level did not trade before the cut-off"}}],
               symbol="BAJAJFINSV", entry=20.0),
        staged("c1", "CANCELLED", [{"type": "IDEA_CANCELLED", "at": ist("11:00"), "price": 15.0,
                                    "detail": {"reason": "UNDERLYING_INVALIDATION"}}], entry=15.0),
        staged("old", "WATCH", [{"type": "WATCHLIST", "at": ist("10:00"), "detail": {"level": 1.0}}], day=date(2026, 10, 21)),
        {**staged("s1", "PENDING", []), "family": "BREAKOUT_15M"},           # not a staged idea: not listed
    ]


def test_every_tracked_contract_has_its_state_level_source_and_age():
    out = dw.tracking_list(ideas(), NOW, DAY)
    by = {r["idea_id"]: r for r in out["rows"]}
    assert set(by) == {"w1", "a1", "p1", "t1", "x1", "c1"}                  # today's staged ideas only
    assert out["counts"] == {"waiting": 3, "triggered": 1, "ended": 2}
    w = by["w1"]
    assert (w["state"], w["group"], w["level"], w["since"]) == ("WATCHING", "waiting", 431.25, "09:58")
    assert w["waits_for"] == "VBL below ₹431.25 (previous-day low)" and w["age_seconds"] == 9120
    assert w["source"] == "staged engine · WATCHLIST · kite"
    assert by["a1"]["waits_for"] == "NIFTY above 22,700 (previous-day high)"   # an index level is in points
    assert by["a1"]["source"].endswith("data source not stamped")
    p = by["p1"]
    assert (p["state"], p["level"], p["event"], p["since"]) == ("WAITING FOR ENTRY", 31.5, "IDEA", "12:07")
    assert p["waits_for"] == "premium above ₹31.50"
    t = by["t1"]
    assert (t["state"], t["group"], t["since"], t["waits_for"]) == ("TRIGGERED", "triggered", "10:24", "entry ₹12.00 traded · open")
    assert (by["x1"]["state"], by["x1"]["waits_for"]) == ("ENTRY NOT TRIGGERED", "entry ₹20.00 did not trade before the cut-off")
    assert by["c1"]["waits_for"] == "entry ₹15.00 cancelled: underlying invalidation"


def test_rows_are_ordered_waiting_then_triggered_then_ended_newest_first():
    rows = dw.tracking_list(ideas(), NOW, DAY)["rows"]
    assert [r["idea_id"] for r in rows] == ["a1", "p1", "w1", "t1", "x1", "c1"]


def test_closed_trigger_says_how_it_closed_and_empty_day_says_so():
    closed = staged("t2", "CLOSED", [{"type": "ACTIVATED", "at": ist("10:24"), "price": 12.0, "detail": {}},
                                     {"type": "TARGET_1_HIT", "at": ist("10:40"), "price": 14.0, "detail": {}},
                                     {"type": "TRAILING_STOP_HIT", "at": ist("11:10"), "price": 12.0, "detail": {}}],
                    entry=12.0)
    [row] = dw.tracking_list([closed], NOW, DAY)["rows"]
    assert row["waits_for"] == "entry ₹12.00 traded · now closed (trailing stop hit)" and row["since"] == "10:24"
    empty = dw.tracking_list([], NOW, DAY)
    assert empty["rows"] == [] and "No staged contract tracked yet today" in empty["empty"]


def test_route_serves_the_tracking_block_read_only():
    from orchestrator.desk_watch_router import build_router

    class Repo:
        def latest_decision(self):
            return None

    class Inbox:
        def get(self, _id):
            return None

    class Store:
        inbox = Inbox()

        def ideas(self, status=None, limit=200, session=None, *args):
            today = datetime.now(timezone.utc).astimezone(IST).date()
            return [{**i, "opened_session": session} for i in ideas() if i["opened_session"] == DAY.isoformat()] \
                if session == today.isoformat() else []

    class Insight:
        async def get(self, symbol):
            return {"available": False, "reason": "INSIGHT_UNREACHABLE"}

    class Settings:
        freshness_seconds = 60

    app = FastAPI()
    app.include_router(build_router(Repo(), Store(), Settings(), None, Insight()))
    body = TestClient(app).get("/api/orchestrator/desk/watch").json()
    tracking = body["tracking"]
    assert tracking["available"] is True and tracking["information_only"] is True
    assert {r["idea_id"] for r in tracking["rows"]} == {"w1", "a1", "p1", "t1", "x1", "c1"}
    assert body["entry_alerts"] is False
