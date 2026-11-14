"""T-3590: the Desk's "Take this?" shows your own record on the idea's type, joined on the row's family to the trades
service's results by idea type (core/trades/view_results.py: by_type[].family = trades.idea_match idea_type = the idea's
``family``). So the Desk idea row must serve the same family code. Old behaviour: the row carried no family, so the Desk
could not join it. Fixed SIMULATED data, no clock."""
from __future__ import annotations

from ideas import desk_view
from ideas.tests.test_t3266_desk_view import idea, monitor_result


def test_the_desk_idea_row_serves_its_family_the_trades_results_join_key():
    tagged = idea("O1", "NIFTY", "10:05")
    tagged["payload"]["family"] = "INTRADAY_44EMA_PULLBACK"
    queue = {"items": [tagged, idea("S1", "RELIANCE", "10:20", kind="EQUITY")], "blocked": [], "hard_to_exit": [],
             "held": [], "notices": [], "watch": [], "why_none": {"text": ""}}
    rows = {r["key"]: r for r in desk_view.build(monitor_result(queue=queue), {"version": "m1"})["rows"]}
    assert rows["idea:O1"]["family"] == "INTRADAY_44EMA_PULLBACK"
    assert rows["idea:S1"]["family"] is None   # unknown family: the Desk says "No trades of yours on this type yet"
