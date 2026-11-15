"""T-3153 (owner 6 Nov 2026: NIFTY and BANKNIFTY are the two worth watching and have the cheapest spreads): the order of new ideas
follows the measured cost of trading the class (config/friction_table.json), never a list of names; every option idea states its
round trip for one lot; an index option states its expiry and days left. Ideas are SIMULATED, fixed clock; no Kite, no orders.
Each test fails on the code before the change."""
from __future__ import annotations

import copy
from datetime import datetime, timezone

import pytest

import option_charges
from ideas import alert_budget
from ideas.alerts import facts, feed
from ideas.ideas import desk_action, idea_rank

NOW = datetime(2026, 11, 6, 5, 0, tzinfo=timezone.utc)   # 10:30 IST
CFG = alert_budget.load_config()
FLOW = CFG["idea_flow"]


def _row(underlying: str, price=200.0, targets=(240.0,), lot=65, kind="OPTION", expiry="2026-11-17", event="IDEA", **contract) -> dict:
    sym = f"{underlying.replace(' ', '')}26N1724500CE"
    category = {"OPTION": "OPTION_IDEA", "EQUITY": "STOCK_IDEA"}.get(kind, "FUTURE_IDEA")
    return {"event_id": f"e-{underlying}", "source": "IDEAS", "category": category, "status": "PENDING_APPROVAL",
            "symbol": underlying, "title": f"IDEA · {sym}", "event_at": NOW.isoformat(),
            "payload": {"event_type": event, "idea_id": f"i-{underlying}", "kind": kind, "side": "BUY", "symbol": underlying,
                        "price": price, "detail": {"stop": price * 0.8, "targets": list(targets)},
                        "contract": {"tradingsymbol": sym, "option_type": "CE", "underlying": underlying, "lot_size": lot,
                                     "expiry": expiry, "display_name": f"{underlying} 24500 CE", **contract}}}


def _rank(row: dict) -> float:
    return idea_rank.fired_stamp(row, NOW, "action", FLOW)["rank"]


@pytest.mark.parametrize("name", ["NIFTY", "BANKNIFTY", "NIFTY 50", "NIFTY BANK"])
def test_the_cheapest_measured_classes_rank_above_the_rest(name):
    assert _rank(_row(name)) > _rank(_row("RELIANCE"))


@pytest.mark.parametrize("name", ["FINNIFTY", "MIDCPNIFTY"])
def test_an_index_with_wide_measured_spreads_gets_no_preference(name):
    assert _rank(_row(name)) == _rank(_row("RELIANCE"))       # old: index input, 4 above a stock


def test_an_index_with_no_quotes_of_its_own_gets_no_preference_from_its_stand_in():
    assert _rank(_row("SENSEX")) == _rank(_row("RELIANCE"))   # SENSEX reads NIFTY's cells; a stand-in is no measurement


def test_a_share_idea_gets_no_preference_and_no_option_cost():
    row = _row("RELIANCE", kind="EQUITY")
    assert idea_rank.fired_stamp(row, NOW, "action", FLOW)["inputs"]["low_cost"] is False
    assert desk_action.plan_cost(row) is None


def test_the_preference_follows_the_table_not_a_name(monkeypatch):
    table = copy.deepcopy(option_charges.load_friction())
    table["cells"]["FINNIFTY|*|*|*"][2], table["cells"]["NIFTY|*|*|*"][2] = 0.1, 3.0   # a table that measured the opposite
    monkeypatch.setattr(option_charges, "load_friction", lambda path=None: table)
    assert _rank(_row("FINNIFTY")) > _rank(_row("RELIANCE")) == _rank(_row("NIFTY"))


def test_no_table_means_no_preference():
    assert option_charges.class_half_spread("NIFTY", {"classes": {}, "cells": {}}) is None
    assert option_charges.class_half_spread("NIFTY") == 0.158


def test_verified_stays_first_and_a_late_cheap_idea_is_not_pushed_last():
    late = datetime(2026, 11, 6, 9, 5, tzinfo=timezone.utc)   # 14:35 IST
    verified = idea_rank.fired_stamp(_row("RELIANCE"), NOW, "action", FLOW, verified=True)["rank"]
    assert verified > _rank(_row("NIFTY"))
    stamp = idea_rank.fired_stamp({**_row("NIFTY"), "event_at": late.isoformat()}, late, "action", FLOW)
    assert stamp["note"] == "" and stamp["rank"] > _rank(_row("RELIANCE"))   # T-3147: the owner's late index calls ring
    stock = idea_rank.fired_stamp({**_row("RELIANCE"), "event_at": late.isoformat()}, late, "action", FLOW)
    assert stock["note"].startswith("Shown last") and stock["rank"] < _rank(_row("RELIANCE"))


def test_the_limit_is_required_config():
    assert FLOW["low_cost_half_spread_pct"] == 0.5
    raw = {"idea_flow": {"window_seconds": 300, "rings_per_window": 6, "shown_last_from": "14:30", "rank_weights": {}}}
    assert alert_budget._idea_flow(raw) is None               # a block without it is invalid: every idea rings


def test_plan_cost_is_the_round_trip_formula_on_the_measured_table():
    from shared.contracts import trade_costs
    row = _row("NIFTY")
    cost = option_charges.load_costs()
    expected = trade_costs.round_trip_cost(200.0, 240.0, 65, cost, None, "NIFTY", None, at=NOW.isoformat())
    assert expected is not None
    assert desk_action.plan_cost(row) == [round(expected), round(100 * expected / (40.0 * 65)), 14]   # NIFTY 150-400: 14 sessions


def test_cost_differs_by_measured_class():
    nifty, stock = desk_action.plan_cost(_row("NIFTY")), desk_action.plan_cost(_row("RELIANCE", lot=65))
    assert nifty[0] < stock[0] and nifty[1] < stock[1] and stock[2] == 15


@pytest.mark.parametrize("row", [_row("NIFTY", targets=()), _row("NIFTY", lot=0), _row("NIFTY", price=0.0), _row("SENSEX")])
def test_no_cost_line_without_a_gain_a_lot_or_a_measurement(row):
    assert desk_action.plan_cost(row) is None


def test_the_cost_reaches_the_card_and_the_fired_stamp():
    row = _row("NIFTY")
    judged = desk_action.verdict(row, "items")
    assert judged["idea_cost"] == desk_action.plan_cost(row)
    assert facts.from_inbox({**row, "status": "PENDING_APPROVAL"}, CFG, NOW).detail["fired"]["cost"] == judged["idea_cost"]


def test_the_alert_row_carries_it_with_or_without_its_card():
    row = _row("NIFTY")
    alert = {"event_type": "IDEA", "idea_id": "i-NIFTY", "tradingsymbol": "NIFTY26N1724500CE"}
    row["idea_cost"] = [99, 5, 14]
    desk_action.stamp_idea_flow([alert], {"items": [row]}, {}, FLOW)
    assert alert["idea_cost"] == [99, 5, 14]
    gone = {**alert, "idea_id": "other", "alert_detail": {"fired": {"cost": [7, 8, 9]}}}
    gone.pop("idea_cost")
    desk_action.stamp_idea_flow([gone], {"items": []}, {}, FLOW)
    assert gone["idea_cost"] == [7, 8, 9]
    assert "idea_cost" in feed.IDEA_ROW_KEYS


def test_an_index_option_states_its_expiry_and_days_left():
    assert desk_action.expiry_line(_row("NIFTY")) == "Expiry Tue 17 Nov: 11 days left"
    assert desk_action.expiry_line(_row("BANKNIFTY", expiry="2026-11-07")) == "Expiry Sat 7 Nov: 1 day left"
    assert desk_action.expiry_line(_row("NIFTY", expiry="2026-11-06")) == "Expiry Fri 6 Nov: expires today"
    assert "Expiry Tue 17 Nov: 11 days left" in desk_action.idea_lines(_row("NIFTY"))
    assert "Expiry Tue 17 Nov: 11 days left" in desk_action.intake_verification(_row("NIFTY"))["text"]


@pytest.mark.parametrize("row", [_row("RELIANCE"), _row("NIFTY", expiry=""), _row("NIFTY", expiry="2026-11-05"),
                                 _row("NIFTY", kind="FUTURE")])
def test_no_expiry_line_for_a_stock_a_missing_date_a_past_one_or_a_future(row):
    assert desk_action.expiry_line(row) is None
