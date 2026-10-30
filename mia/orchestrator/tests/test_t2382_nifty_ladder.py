"""T-2382 (owner 30 Oct 07:08): the Morning brief lists the NIFTY level ladder on both sides, the SAME ladder as the Desk's
"Today's plan" strip (the 09:30 INDEX_PLAN row, orchestrator.ideas.staged.index_levels). Old behaviour: the brief built
its own "next" list from PDH / OI walls / max pain and read "above 22,961.95 -> next UNAVAILABLE (no higher/lower
existing level is held)" while the strip showed "Then 23,038 -> 23,103 -> 23,226". Fixture bars, fixed clock."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from orchestrator import premarket_plan as pp
from orchestrator.ideas.series import IST, Bar

STAGED = {"index_target_atr": [0.26, 0.48, 0.9]}
PRE_OPEN = datetime(2026, 10, 30, 3, 0, tzinfo=timezone.utc)      # Fri 30 Oct 08:30 IST
IN_SESSION = datetime(2026, 10, 30, 5, 30, tzinfo=timezone.utc)   # 11:00 IST


def _daily(last: date = date(2026, 10, 29), n: int = 20) -> list[Bar]:
    """n closed daily candles ending ``last``: every bar spans 200 points with no gap, so the daily ATR is 200."""
    days, d = [], last
    while len(days) < n:
        if d.weekday() < 5:
            days.append(d)
        d -= timedelta(days=1)
    return [Bar(datetime(x.year, x.month, x.day, tzinfo=IST), 23000, 23100, 22900, 23000, 0) for x in reversed(days)]


def _plan_row(day: date) -> dict:
    return {"event_id": pp.index_plan_event_id(day), "status": "PENDING", "event_at": f"{day.isoformat()}T09:30:00+05:30",
            "payload": {"symbol": "NIFTY", "bullish_above": 22961.95, "bearish_below": 22850.0, "upside": [23038, 23103, 23226],
                        "downside": [22774, 22709, 22586], "atr": 294.0, "previous_close": 22900.0, "session": day.isoformat()}}


def test_pre_open_brief_lists_the_plan_rule_ladder_on_both_sides_with_sources():
    plan = pp.build_plan({"daily": {"NIFTY": _daily()}, "staged": STAGED}, PRE_OPEN)
    levels = plan["morning_brief"]["levels"]
    # previous-day high 23,100 + 0.26 / 0.48 / 0.9 x ATR 200; previous-day low 22,900 - the same steps
    assert levels["above"]["text"] == "above 23,100 -> 23,152 -> 23,196 -> 23,280"
    assert levels["below"]["text"] == "below 22,900 -> 22,848 -> 22,804 -> 22,720"
    assert [v["value"] for v in levels["above"]["next"]] == [23152, 23196, 23280]
    assert levels["above"]["trigger"]["label"] == "previous-day high"
    assert levels["above"]["next"][0]["label"] == "previous-day high + 0.26 x daily ATR 200"
    assert levels["below"]["next"][2]["label"] == "previous-day low - 0.9 x daily ATR 200"
    for side in ("above", "below"):
        for lv in [levels[side]["trigger"], *levels[side]["next"]]:
            assert lv["source"] and "2026-10-29" in lv["source"] and lv["as_of"], lv
    assert "UNAVAILABLE" not in levels["above"]["text"] + levels["below"]["text"]


def test_once_the_plan_is_set_the_brief_reads_the_same_ladder_as_the_desk_strip():
    plans = {"today": _plan_row(date(2026, 10, 30)), "history": []}
    plan = pp.build_plan({"daily": {"NIFTY": _daily()}, "staged": STAGED, "index_plans": plans}, IN_SESSION)
    levels, strip = plan["morning_brief"]["levels"], plan["session_plan"]["today"]["levels"]
    assert levels["above"]["text"] == "above 22,961.95 -> 23,038 -> 23,103 -> 23,226"
    assert levels["below"]["text"] == "below 22,850 -> 22,774 -> 22,709 -> 22,586"
    assert [v["value"] for v in levels["above"]["next"]] == strip["upside"]      # one ladder, no second copy
    assert [v["value"] for v in levels["below"]["next"]] == strip["downside"]
    assert levels["above"]["trigger"]["value"] == strip["bullish_above"] and levels["below"]["trigger"]["value"] == strip["bearish_below"]
    assert all(v["source"] == "NIFTY plan set 09:30 IST (Orchestrator inbox)" for v in levels["above"]["next"])


def test_no_ladder_is_said_honestly_and_option_interest_stays_context():
    one_candle = pp.build_plan({"daily": {"NIFTY": _daily(n=1)}, "staged": STAGED}, PRE_OPEN)["morning_brief"]["levels"]
    assert one_candle["above"]["text"] == ("above 23,100: no further level above is on record "
                                           "(no daily ATR held for the last closed session (needs 15 stored daily candles))")
    assert one_candle["below"]["next"] == []
    nothing = pp.build_plan({"staged": STAGED}, PRE_OPEN)["morning_brief"]["levels"]
    assert nothing["above"]["text"].startswith("above: no level on record (")
    ctx = {"available": True, "spot": 23000, "previous_close": 23000, "source": "KITE_LIVE", "as_of": "2026-10-30T08:29:00+05:30",
           "stale": False, "walls": {"resistance": {"strike": 23500}}, "max_pain": {"strike": 23000}}
    with_oi = pp.build_plan({"daily": {"NIFTY": _daily()}, "staged": STAGED, "contexts": {"NIFTY": ctx}}, PRE_OPEN)
    levels = with_oi["morning_brief"]["levels"]
    assert [(v["label"], v["value"]) for v in levels["option_interest"]] == [("OI resistance", 23500), ("max pain", 23000)]
    assert 23500 not in [v["value"] for v in levels["above"]["next"]]   # never mixed into the ladder
