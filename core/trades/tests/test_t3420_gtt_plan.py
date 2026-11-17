"""T-3420 (owner 12 Nov 2026 23:00): the SHADOW GTT plan of a primary-account leg, on fixed data and a fixed clock.

Old behaviour: no plan existed (no module trades.gtt_plan, no gtt_plan on a leg, no gtt_shadow_events table)."""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

from shared.observability.sqlite_migrations import migrate
from trades import gtt_plan, view_parts
from trades.migrations import MIGRATIONS

T0 = datetime(2026, 11, 13, 4, 0, tzinfo=timezone.utc)   # 09:30 IST
CFG = {"enabled": True, "trail_step_r": 0.5, "limit_buffer_pct": 0.5, "tick": 0.05}


def flat_charges(entry, exit_, qty):   # a fixed 20 per lot round trip, so the numbers are exact
    return 20.0


def long_option(lots=3, ltp=100.0):
    return {"id": "leg1", "position_key": "NFO|NIFTY25NOV24500CE|NRML", "exchange": "NFO",
            "tradingsymbol": "NIFTY25NOV24500CE", "product": "NRML", "kind": "OPTION", "side": "BUY",
            "quantity": 75 * lots, "lot_size": 75, "anchor_entry": 100.0, "avg_price": 100.0, "ltp": ltp,
            "levels": {"status": "AVAILABLE", "stop": 80.0, "targets": [120.0, 140.0, 160.0]}}


def test_config_is_the_tracker_yaml_section_and_uncalibrated():
    cfg = gtt_plan.load_config()
    assert cfg == {"enabled": True, "trail_step_r": 0.5, "limit_buffer_pct": 0.5, "tick": 0.05}
    text = Path(gtt_plan.CONFIG_PATH).read_text(encoding="utf-8")
    assert "gtt_plan" in text and "UNCALIBRATED" in text


def test_three_lots_three_targets_one_oco_each_in_kites_two_leg_shape():
    plan = gtt_plan.build(long_option(), T0, CFG)
    assert [(l["n"], l["quantity"], l["target_name"], l["target"], l["stop"]) for l in plan["lots"]] == [
        (1, 75, "T1", 120.0, 80.0), (2, 75, "T2", 140.0, 80.0), (3, 75, "T3", 160.0, 80.0)]
    gtt = plan["lots"][0]["gtt"]
    assert gtt["type"] == "two-leg"
    assert gtt["condition"] == {"exchange": "NFO", "tradingsymbol": "NIFTY25NOV24500CE", "trigger_values": [80.0, 120.0],
                                "last_price": 100.0}
    assert [(o["transaction_type"], o["order_type"], o["quantity"], o["product"]) for o in gtt["orders"]] == [
        ("SELL", "LIMIT", 75, "NRML")] * 2
    assert [o["price"] for o in gtt["orders"]] == [79.6, 119.4]   # a SELL's limit sits below its trigger (0.5%)
    assert [e["kind"] for e in plan["events"]] == ["WOULD_PLACE"] * 3
    assert plan["events"][0]["at"] == "2026-11-13T04:00:00+00:00" and plan["events"][0]["price"] == 100.0
    assert plan["sources"][0]["url"] == "https://kite.trade/docs/connect/v3/gtt/"


def test_more_lots_than_targets_spread_early_and_fewer_lots_take_the_first_targets():
    assert gtt_plan.target_of_lots(5, 3) == [0, 0, 1, 1, 2]
    assert gtt_plan.target_of_lots(2, 3) == [0, 1]
    assert gtt_plan.target_of_lots(1, 3) == [0]
    plan = gtt_plan.build(long_option(lots=5), T0, CFG)   # lots sharing a target are one OCO of their quantity
    assert [(l["target_name"], l["lots"], l["quantity"]) for l in plan["lots"]] == [
        ("T1", 2, 150), ("T2", 2, 150), ("T3", 1, 75)]
    assert [l["gtt"]["orders"][0]["quantity"] for l in plan["lots"]] == [150, 150, 75]


def test_short_leg_exits_with_buy_orders_and_ascending_triggers():
    pos = {**long_option(lots=2), "side": "SELL", "quantity": -150,
           "levels": {"status": "AVAILABLE", "stop": 120.0, "targets": [80.0, 60.0]}}
    plan = gtt_plan.build(pos, T0, CFG)
    gtt = plan["lots"][0]["gtt"]
    assert gtt["condition"]["trigger_values"] == [80.0, 120.0]   # target below, stop above
    assert [o["transaction_type"] for o in gtt["orders"]] == ["BUY", "BUY"]
    assert [o["price"] for o in gtt["orders"]] == [80.4, 120.6]   # a BUY's limit sits above its trigger


def test_equity_and_futures_use_the_same_plan():
    eq = {**long_option(lots=1), "kind": "EQUITY", "exchange": "NSE", "tradingsymbol": "INFY", "product": "CNC",
          "quantity": 10, "lot_size": None}
    plan = gtt_plan.build(eq, T0, CFG)   # no lot size: one share = one lot, 10 shares over 3 targets
    assert [(l["target_name"], l["quantity"]) for l in plan["lots"]] == [("T1", 4), ("T2", 3), ("T3", 3)]
    assert all(l["gtt"]["orders"][0]["product"] == "CNC" for l in plan["lots"])
    fut = {**long_option(lots=1), "kind": "FUTURE", "tradingsymbol": "NIFTY25NOVFUT", "lot_size": 75}
    assert [l["target_name"] for l in gtt_plan.build(fut, T0, CFG)["lots"]] == ["T1"]


def test_no_plan_without_rule_levels_and_an_oco_off_the_price_is_not_placed():
    assert gtt_plan.build({**long_option(), "levels": {"status": "UNAVAILABLE"}}, T0, CFG) is None
    plan = gtt_plan.build(long_option(ltp=125.0), T0, CFG)   # already past T1: Kite's OCO would run at once
    assert [l["state"] for l in plan["lots"]] == ["NOT_PLACED", "OPEN", "OPEN"]
    assert "not between" in plan["lots"][0]["reason"]


def test_trail_moves_the_stop_only_tighter_with_time_and_new_trigger():
    plan = gtt_plan.build(long_option(), T0, CFG)   # R = 20, a step every 10 points
    seen = []
    for i, price in enumerate([105, 111, 108, 119, 104, 115]):
        events = gtt_plan.step(plan, float(price), T0 + timedelta(minutes=i + 1), CFG, flat_charges)
        seen.append(plan["trail_stop"])
        for e in events:
            if e["kind"] == "WOULD_MODIFY":
                assert e["at"] == (T0 + timedelta(minutes=i + 1)).isoformat() and e["price"] == price
    assert seen == [80.0, 90.0, 90.0, 90.0, 90.0, 90.0]   # 119 is still below 120 = two steps; 104 never loosens
    gtt_plan.step(plan, 121.0, T0 + timedelta(minutes=9), CFG, flat_charges)   # T1 crossed, best 121: two steps
    assert plan["trail_stop"] == 100.0
    assert all(l["stop"] == 100.0 and l["gtt"]["condition"]["trigger_values"][0] == 100.0
               for l in plan["lots"] if l["state"] == "OPEN")
    modifies = [e for e in plan["events"] if e["kind"] == "WOULD_MODIFY"]
    assert [(e["trigger"], e["detail"]["previous"]) for e in modifies] == [(90.0, 80.0), (100.0, 90.0)]
    stops = [plan["initial_stop"]] + [e["trigger"] for e in modifies]
    assert stops == sorted(stops)


def test_a_trigger_hit_records_the_shadow_exit_at_that_price_after_charges():
    plan = gtt_plan.build(long_option(), T0, CFG)
    events = gtt_plan.step(plan, 120.5, T0 + timedelta(minutes=5), CFG, flat_charges)
    hit = [e for e in events if e["kind"] == "WOULD_TRIGGER"]
    assert [(e["lot"], e["trigger"], e["price"], e["detail"]["how"]) for e in hit] == [(1, 120.0, 120.5, "TARGET")]
    lot1 = plan["lots"][0]
    assert lot1["state"] == "EXITED"
    assert lot1["exit"] == {"at": "2026-11-13T04:05:00+00:00", "price": 120.5, "how": "TARGET", "gross": 1537.5,
                            "charges": 20.0, "net": 1517.5, "basis": gtt_plan.EXIT_BASIS}
    # the trail moved the other lots' stop to 100 (best 120.5 = two steps); a fall to 99 stops them out there
    events = gtt_plan.step(plan, 99.0, T0 + timedelta(minutes=8), CFG, flat_charges)
    assert [(e["lot"], e["trigger"], e["price"]) for e in events if e["kind"] == "WOULD_TRIGGER"] == [
        (2, 100.0, 99.0), (3, 100.0, 99.0)]
    assert plan["lots"][1]["exit"]["net"] == round(-1 * 75 - 20, 2)


def test_you_vs_system_numbers():
    plan = gtt_plan.build(long_option(), T0, CFG)
    gtt_plan.step(plan, 120.5, T0 + timedelta(minutes=5), CFG, flat_charges)
    gtt_plan.step(plan, 99.0, T0 + timedelta(minutes=8), CFG, flat_charges)
    # you sold all 225 at 110 with 60 of charges: 2,190 net
    vs = gtt_plan.compare(plan, {"exit_price": 110.0, "net": 2190.0, "open": False}, 99.0, flat_charges)
    assert vs["system"] == {"exit_price": 106.17, "net": 1517.5 - 95 - 95, "open_lots": 0}
    assert vs["you"] == {"exit_price": 110.0, "net": 2190.0, "open": False}
    assert vs["difference"] == round(1327.5 - 2190.0, 2) and vs["word"] == "you better"
    # an open lot is valued at the last price, after its estimated charges
    plan2 = gtt_plan.build(long_option(lots=1), T0, CFG)
    vs2 = gtt_plan.compare(plan2, {"exit_price": None, "net": 355.0, "open": True}, 105.0, flat_charges)
    assert vs2["system"]["net"] == 355.0 and vs2["system"]["open_lots"] == 1 and vs2["word"] == "same"


def test_owner_gtts_and_page_block():
    plan = gtt_plan.build(long_option(lots=1), T0, CFG)
    mine = {"status": "AVAILABLE", "triggers": [{"id": 7, "trigger": 85.0, "label": "STOP_TRIGGER"},
                                                {"id": 7, "trigger": 130.0, "label": "TARGET_TRIGGER"}]}
    block = gtt_plan.view(plan, {"exit_price": None, "net": 0.0, "open": True}, 100.0, mine, flat_charges)
    assert block["yours"] == {"word": "set", "stops": [85.0], "targets": [130.0], "count": 1}
    assert block["trail_stop"] == 80.0 and block["lots"][0]["triggers"] == [80.0, 120.0]
    assert block["lots"][0]["limits"] == [79.6, 119.4] and block["label"] == gtt_plan.SHADOW_LABEL
    assert gtt_plan.owner_gtts({"status": "UNAVAILABLE"})["word"] == "not read"
    assert gtt_plan.owner_gtts({"status": "NO_MATCHING_ACTIVE_EXIT", "triggers": []})["word"] == "none"


def test_events_are_written_once_to_the_tracker_store(tmp_path):
    db = tmp_path / "tracker.db"
    migrate(db, MIGRATIONS, foreign_keys=False)
    plan, events = gtt_plan.advance(None, long_option(), T0, CFG, flat_charges)
    with sqlite3.connect(db) as conn:
        gtt_plan.record(conn, "leg1", events, 0)
        gtt_plan.record(conn, "leg1", events, 0)   # a re-run writes nothing twice
        more = gtt_plan.step(plan, 111.0, T0 + timedelta(minutes=2), CFG, flat_charges)
        gtt_plan.record(conn, "leg1", more, len(events))
        rows = conn.execute("SELECT seq, kind, at, lot, price, trigger_price FROM gtt_shadow_events ORDER BY seq").fetchall()
    assert [r[1] for r in rows] == ["WOULD_PLACE"] * 3 + ["WOULD_MODIFY"]
    assert rows[-1][2:] == ("2026-11-13T04:02:00+00:00", None, 111.0, 90.0)


def test_history_day_summary():
    ok = lambda you, sysn: {"state": "ok", "you": {"net": you}, "system": {"net": sysn}}  # noqa: E731
    rows = [{"day": "2026-11-12", "gtt": ok(100.0, 150.0)}, {"day": "2026-11-12", "gtt": ok(-50.0, -80.0)},
            {"day": "2026-11-11", "gtt": ok(10.0, 5.0)}, {"day": "2026-11-11", "gtt": None}]
    days = gtt_plan.day_summary(rows)
    assert days[0] == {"day": "2026-11-12", "legs": 2, "you": 50.0, "system": 70.0, "unknown": 0, "difference": 20.0,
                       "word": "system better"}
    assert days[1]["word"] == "you better" and days[1]["legs"] == 1


def test_rows_carry_the_plan_and_the_comparison():
    item = {"id": "leg1", "status": "OPEN", "gtt_plan": {"lots": [], "vs": {"state": "ok"}}}
    # T-3876: the row's one stop in force rides with the shadow plan (None here: the item has no stop)
    assert view_parts.open_row(item)["gtt_plan"] == {**item["gtt_plan"], "stop_in_force": None}
    closed = view_parts.closed_row({"id": "leg1", "gtt_plan": {"vs": {"state": "ok", "word": "same"}}})
    assert closed["gtt"] == {"state": "ok", "word": "same"}


def test_the_plan_module_has_no_kite_or_http_client():
    text = Path(gtt_plan.__file__).read_text(encoding="utf-8")
    assert all(word not in text for word in ("import httpx", "import requests", "kiteconnect", "service_headers"))


def test_tracker_builds_a_plan_on_the_primary_account_only(tmp_path, monkeypatch):
    from trades.personal_trades import PersonalTracker

    class Repo:
        database_path = tmp_path / "tracker.db"

        def connect(self):
            conn = sqlite3.connect(self.database_path)
            conn.row_factory = sqlite3.Row
            return conn

    tracker = PersonalTracker(Repo())
    tracker.initialize()
    monkeypatch.setattr(tracker, "_premium_today", lambda pos, now: True)
    saved = []
    monkeypatch.setattr(tracker, "_save", lambda conn, pos, now: saved.append(pos["id"]))
    pos = long_option()
    tracker._gtt_shadow(pos, T0)
    assert len(pos["gtt_plan"]["lots"]) == 3 and saved == ["leg1"]
    other = {**long_option(), "id": "leg2", "position_key": "second|NFO|NIFTY25NOV24500CE|NRML"}
    tracker._gtt_shadow(other, T0)
    assert "gtt_plan" not in other
    with sqlite3.connect(Repo.database_path) as conn:
        assert conn.execute("SELECT COUNT(*) FROM gtt_shadow_events").fetchone()[0] == 3
    payload = json.dumps(pos["gtt_plan"], allow_nan=False)
    assert "WOULD_PLACE" in payload
