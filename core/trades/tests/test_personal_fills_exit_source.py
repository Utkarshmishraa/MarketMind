"""T-391.BE1 (per-fill list on each leg) and T-391.BE3 (exit source of a closed leg). SYNTHETIC fills.

BE3 evidence rule: the exit source comes only from the exit order's `placed_by` against the account's user id (Kite
Connect v3 order fields, https://kite.trade/docs/connect/v3/orders/, read 8 Oct 2026). Kite's /trades fills carry no
placed_by, so with today's data every exit source is UNKNOWN with a reason; the exit time alone is never evidence.
The square-off charge comes from config/broker_rules.yaml (Zerodha support pages, dated there).
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from trades import fills_basis as fb
from trades.personal_trades import IST, PersonalTracker

from test_personal_net_and_analytics import KEY, _closed_pos, _store, tracker  # noqa: F401 - pytest fixture
from test_personal_trades import NOW, fill, run, setup, sync  # noqa: F401 - pytest fixture


def _f(tid, oid, side, qty, price, minute, product="MIS", **extra):
    at = datetime(2026, 10, 6, 15, 0, tzinfo=IST) + timedelta(minutes=minute)
    return {"trade_id": tid, "order_id": oid, "exchange": "NFO", "symbol": "NIFTY26O0725000CE", "product": product,
            "side": side, "quantity": qty, "price": price, "at": at.astimezone(timezone.utc).isoformat(), **extra}


# ── BE1: per-fill list ────────────────────────────────────────────────────────────────────────────────────────

def test_each_leg_lists_its_own_fills_and_a_flip_is_split_between_the_legs():
    fills = [_f("t1", "A", "BUY", 75, 100.0, 0), _f("t2", "A", "BUY", 75, 101.0, 1),
             _f("t3", "B", "SELL", 225, 110.0, 5)]          # closes 150, opens a SELL leg of 75
    leg1, leg2 = fb.build_legs(fills)["NFO|NIFTY26O0725000CE|MIS"]
    assert leg1["fill_count"] == 3 and leg2["fill_count"] == 1
    assert [(r["trade_id"], r["side"], r["qty"], r["price"], r["effect"]) for r in leg1["fill_list"]] == [
        ("t1", "BUY", 75, 100.0, "OPEN"), ("t2", "BUY", 75, 101.0, "OPEN"), ("t3", "SELL", 150, 110.0, "CLOSE")]
    assert [(r["trade_id"], r["qty"], r["effect"]) for r in leg2["fill_list"]] == [("t3", 75, "OPEN")]
    assert leg1["fill_list"][0]["time"] == fills[0]["at"] and leg1["fill_list"][0]["order_id"] == "A"
    # the same fills the leg figures come from: closed qty and exit average match the CLOSE rows
    close = [r for r in leg1["fill_list"] if r["effect"] == "CLOSE"]
    assert sum(r["qty"] for r in close) == leg1["closed_qty"] and close[0]["price"] == leg1["exit_avg"]


def test_a_carried_quantity_is_not_listed_as_a_fill():
    legs = fb.build_legs([_f("s1", "S", "SELL", 75, 90.0, 0)],
                         {"NFO|NIFTY26O0725000CE|MIS": {"quantity": 75, "price": 80.0, "basis": "x"}})
    leg = legs["NFO|NIFTY26O0725000CE|MIS"][0]
    assert leg["carried"] and leg["fill_count"] == 1 and leg["fill_list"][0]["effect"] == "CLOSE"


def test_closed_trades_payload_carries_the_fills_and_old_records_say_why_not(tracker):  # noqa: F811
    _store(tracker, _closed_pos("new"))
    legacy = _closed_pos("old")
    legacy.pop("fill_list")                              # a record written before T-391.BE1
    _store(tracker, legacy)
    items = {i["id"]: i for i in tracker.closed_trades(date(2026, 10, 6), date(2026, 10, 6))["items"]}
    new, old = items["new"], items["old"]
    assert new["fill_count"] == 4 and [f["trade_id"] for f in new["fills"]] == ["t1", "t2", "t3", "t4"]
    assert set(new["fills"][0]) == {"time", "side", "qty", "price", "trade_id", "order_id", "effect"}
    assert new["fills_reason"] is None
    assert old["fills"] is None and old["fill_count"] is None and "recorded before fills were kept" in old["fills_reason"]
    # additive only: the existing figures are unchanged
    assert new["gross_pnl"] == old["gross_pnl"] == 300.0 and new["net_pnl"] == old["net_pnl"] == 192.89


def test_positions_payload_lists_fills_on_open_and_closed_legs(setup):  # noqa: F811
    tracker, upstream, _ = setup
    upstream.fills = [fill("BUY", 700, 51.0, NOW, "t1")]
    run(sync(upstream, tracker, NOW))
    view = tracker.positions(NOW)["items"][0]
    assert view["fill_count"] == 1 and view["fills"][0]["trade_id"] == "t1" and view["fills"][0]["qty"] == 700
    assert "exit_source" not in view                     # an open leg has no exit
    upstream.open = False
    upstream.fills = [fill("BUY", 700, 51.0, NOW, "t1"), fill("SELL", 700, 60.0, NOW + timedelta(minutes=29), "t2")]
    run(sync(upstream, tracker, NOW + timedelta(minutes=30)))
    closed = tracker.positions(NOW + timedelta(minutes=30), "closed")["items"][0]
    assert [f["effect"] for f in closed["fills"]] == ["OPEN", "CLOSE"] and closed["fill_count"] == 2
    assert closed["exit_source"] == "UNKNOWN" and closed["exit_source_reason"] == fb.NO_ORDER_EVIDENCE


# ── BE3: exit source from order evidence only ────────────────────────────────────────────────────────────────

def test_mis_exit_after_the_square_off_time_without_order_evidence_is_unknown_not_a_guess():
    # 15:27 IST is after the 15:26 F&O MIS square-off, but Kite fills carry no placed_by: UNKNOWN
    leg = fb.build_legs([_f("t1", "A", "BUY", 75, 100.0, 0), _f("t2", "B", "SELL", 75, 90.0, 27)])[
        "NFO|NIFTY26O0725000CE|MIS"][0]
    src = fb.exit_source(leg["fill_list"], "MIS")
    assert src["source"] == "UNKNOWN" and "exit time alone is not evidence" in src["reason"]
    assert fb.square_off_charge(src, {"rupees_per_order": 50, "gst_pct": 18}) is None
    assert fb.exit_source(None, "MIS")["source"] == "UNKNOWN"


def test_placed_by_decides_your_order_or_broker_square_off():
    mine = fb.build_legs([_f("t1", "A", "BUY", 75, 100.0, 0, placed_by="AB1234", user_id="AB1234"),
                          _f("t2", "B", "SELL", 75, 90.0, 27, placed_by="AB1234", user_id="AB1234")])
    src = fb.exit_source(mine["NFO|NIFTY26O0725000CE|MIS"][0]["fill_list"], "MIS")
    assert src["source"] == "YOUR_ORDER" and src["broker_orders"] == []
    broker = fb.build_legs([_f("t1", "A", "BUY", 75, 100.0, 0, placed_by="AB1234", user_id="AB1234"),
                            _f("t2", "B", "SELL", 50, 90.0, 27, placed_by="RMSDESK", user_id="AB1234"),
                            _f("t3", "C", "SELL", 25, 90.0, 27, placed_by="RMSDESK", user_id="AB1234")])
    src = fb.exit_source(broker["NFO|NIFTY26O0725000CE|MIS"][0]["fill_list"], "MIS")
    assert src["source"] == "BROKER_MIS_SQUARE_OFF" and src["broker_orders"] == ["B", "C"]
    assert fb.exit_source(broker["NFO|NIFTY26O0725000CE|MIS"][0]["fill_list"], "NRML")["source"] == "BROKER_PLACED"
    # Rs 50 + 18 % GST per squared-off order (broker_rules.yaml): 2 orders = 100 + 18
    ch = fb.square_off_charge(src, {"rupees_per_order": 50, "gst_pct": 18})
    assert ch["total"] == 118.0 and ch["orders"] == 2
    assert fb.square_off_charge(src, None)["total"] is None


def test_parse_fill_keeps_order_evidence_only_when_sent():
    raw = {"trade_id": 1, "order_id": 2, "symbol": "X", "exchange": "NFO", "product": "MIS", "side": "BUY",
           "quantity": 75, "price": 10.0, "at": "2026-10-06T09:45:00+00:00"}
    assert "placed_by" not in fb.parse_fill(raw)
    assert fb.parse_fill({**raw, "placed_by": "AB1234", "user_id": "AB1234"})["placed_by"] == "AB1234"


def test_broker_square_off_charge_comes_from_broker_rules_and_lowers_the_net(tracker):  # noqa: F811
    cfg = PersonalTracker._square_off_charge_cfg()
    assert cfg == {"rupees_per_order": 50, "gst_pct": 18}   # config/broker_rules.yaml, verified 8 Oct 2026
    pos = _closed_pos("sq", product="MIS")
    for row in pos["fill_list"]:
        row.update(placed_by="AB1234", user_id="AB1234")
    pos["fill_list"][-1]["placed_by"] = "RMSDESK"         # the last exit order (C) placed by the broker
    _store(tracker, pos)
    row = tracker.closed_trades(date(2026, 10, 6), date(2026, 10, 6))["items"][0]
    assert row["exit_source"] == "BROKER_MIS_SQUARE_OFF" and row["square_off_charge"]["total"] == 59.0
    assert row["costs"]["total"] == 107.11 and row["net_pnl"] == round(300.0 - 107.11 - 59.0, 2)
    # and the same leg with only your own orders keeps the net without the charge
    pos["fill_list"][-1]["placed_by"] = "AB1234"
    pos["id"] = "own"
    _store(tracker, pos)
    own = {i["id"]: i for i in tracker.closed_trades(date(2026, 10, 6), date(2026, 10, 6))["items"]}["own"]
    assert own["exit_source"] == "YOUR_ORDER" and own["square_off_charge"] is None and own["net_pnl"] == 192.89
