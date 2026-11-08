"""T-2951 (T-2737 owner-vs-system study 5 Nov: 19 index option ideas among 824 stock-option ideas in 1,853 records; the
owner's profit came from NIFTY): every Desk queue row carries its asset lane (INDEX_OPTION / STOCK_OPTION / STOCK /
OTHER) and why_none counts each lane on its own, so index option ideas are never buried under stock options.

Fails on the old code: stamp set no asset_lane and why_none had no by_lane. Fixed clock, SIMULATED values only; no
Kite, no network, no orders."""
from __future__ import annotations

from ideas.ideas import desk_action
from ideas.tests.test_t2431_why_none import T0, equity_short, option, too_late


def index_option(idea: str, underlying: str = "NIFTY") -> dict:
    card = option(idea)
    card["payload"]["symbol"] = underlying
    card["payload"]["contract"] = {"tradingsymbol": f"{underlying}26NOV24000CE", "lot_size": 75, "underlying": underlying}
    return card


def test_each_row_says_its_asset_lane():
    rows = {"NIFTY": index_option("N1"), "BANK": index_option("B1", "NIFTY BANK"), "STOCK": option("S1"),
            "EQ": equity_short("E1", ltp=499.0), "PLAN": option("PLAN", category="INDEX_PLAN")}
    rows["PLAN"]["payload"]["kind"] = "INDEX_PLAN"
    desk_action.stamp({"items": [rows["NIFTY"], rows["BANK"], rows["STOCK"], rows["EQ"]], "watch": [rows["PLAN"]]},
                      {}, advisory=True)
    # only the index rows carry the field (the Desk body budget, test_t566); every row's lane is asset_lane(row)
    assert {k: r.get("asset_lane") for k, r in rows.items()} == {
        "NIFTY": "INDEX_OPTION", "BANK": "INDEX_OPTION", "STOCK": None, "EQ": None, "PLAN": None}
    assert {k: desk_action.asset_lane(r) for k, r in rows.items()} == {
        "NIFTY": "INDEX_OPTION", "BANK": "INDEX_OPTION", "STOCK": "STOCK_OPTION", "EQ": "STOCK", "PLAN": "OTHER"}


def test_why_none_counts_the_index_lane_on_its_own():
    seen: list = []
    stock_rows = [too_late(option(f"S{i}")) for i in range(5)]
    desk_action.stamp({"items": [*stock_rows, too_late(index_option("N1"))]}, {}, advisory=True, seen=seen)
    out = desk_action.why_none(seen, T0)
    assert out["setups"] == 6
    assert list(out["by_lane"]) == ["INDEX_OPTION", "STOCK_OPTION"]
    assert out["by_lane"]["INDEX_OPTION"] == {"setups": 1, "ready": 0, "label": "index options",
                                              "counts": [{"reason": "too late to enter", "count": 1}],
                                              "text": "1 setup today: 1 too late to enter"}
    assert out["by_lane"]["STOCK_OPTION"]["setups"] == 5


def test_why_quiet_counts_each_asset_lane_on_its_own():
    from ideas import why_quiet as wq
    ideas = [{"idea_id": "N1", "family": "STAGED_BREAKOUT", "entry_at": None, "kind": "OPTION", "symbol": "NIFTY"}]
    ideas += [{"idea_id": f"S{i}", "family": "STAGED_BREAKOUT", "entry_at": None, "kind": "OPTION", "symbol": "SIMCO"}
              for i in range(40)]
    ideas += [{"idea_id": "E1", "family": "BREAKOUT", "entry_at": None, "kind": "EQUITY", "symbol": "SIMEQ"}]
    notify = [{"idea_id": "N1", "family": "STAGED_BREAKOUT", "shown": 0, "reason": "min_score", "segment": "FNO"}]
    notify += [{"idea_id": f"S{i}", "family": "STAGED_BREAKOUT", "shown": 1, "reason": None, "segment": "FNO"}
               for i in range(40)]
    notify += [{"idea_id": "X1", "family": "BREAKOUT", "shown": 0, "reason": "duplicate", "segment": "STOCK"}]
    out = wq.by_lane(ideas, notify, {}, {})
    assert list(out) == ["INDEX_OPTION", "STOCK_OPTION", "STOCK"]
    assert {k: (v["setups"], v["alerted"], v["held"], v["waiting"]) for k, v in out.items()} == {
        "INDEX_OPTION": (1, 0, 1, 0), "STOCK_OPTION": (40, 40, 0, 0), "STOCK": (2, 0, 1, 1)}
    assert out["INDEX_OPTION"]["label"] == "index options"
    assert out["INDEX_OPTION"]["families"][0]["verdict"] == "Nothing alerted: 1 held back (1 score below the minimum)"


def test_restamping_keeps_one_lane_value():
    card = index_option("N1")
    for _ in range(2):
        desk_action.stamp({"items": [card]}, {}, advisory=True)
    assert card["asset_lane"] == "INDEX_OPTION"


def test_t3259_a_special_session_says_why_there_are_no_index_options():
    # Muhurat Sun 8 Nov 2026 14:31 IST: the staged lane does not run on a special session, so the index line names that
    # (it said "Index options: no setups today yet." before T-3259); a regular day with no index rows still adds nothing.
    from datetime import datetime
    from ideas.ideas.series import IST
    out = desk_action.why_none([], datetime(2026, 11, 8, 14, 31, tzinfo=IST))
    assert out["by_lane"]["INDEX_OPTION"]["text"] == desk_action.SPECIAL_SESSION_INDEX_TEXT
    assert "special session" in out["by_lane"]["INDEX_OPTION"]["text"]
    assert "INDEX_OPTION" not in desk_action.why_none([], T0)["by_lane"]
