"""T-3876 (17 Nov 2026, Trades > Open, Account A, NIFTY JAN FUT, 65 qty, price 25,770): three stops on one card: 24,810
on the row, 25,067 as the shadow GTT plan's "Stop now", and "₹34,280 to stop" that matched neither when read from the
price (it is the result from the average entry 25,324 at the stop 24,810, charges in).

* the row's stop, the risk figure's stop and the shadow plan's ``stop_in_force`` are ONE value (the stop in force);
* the risk text names that stop and the help names its basis (from the average entry), so it is never read as the
  distance from the price;
* the shadow plan's own trail stays the shadow plan's (labelled on the page as the shadow stop).
Fixed SIMULATED row, no clock. Old code: risk text '₹34,280 to stop' with no stop, gtt_plan with no stop in force."""
from __future__ import annotations

from trades import view_parts

FUT = {"id": "f1", "tradingsymbol": "NIFTY27JANFUT", "side": "BUY", "quantity": 65, "lots": 1, "avg_price": 25324.0,
       "ltp": 25770.0, "price": {"ltp": 25770.0, "state": "live", "stale": False, "label": "live"},
       "levels": {"stop": 24810.0, "current_stop": 24810.0, "targets": [25955.0]},
       "risk_now": {"stop": 24810.0, "stop_source": "MIA_RULE", "risk_at_stop": 34279.9, "gross_at_stop": -33410.0,
                    "r_multiple_now": 0.87},
       "verdict": {"action": "HOLD", "stop": 24810.0, "reason": "WITHIN_RULES",
                   "headline": "Hold — stop 24,810.00 · T1 25,955.00"},
       "gtt_plan": {"label": "System plan, shadow only: MarketMind places no GTT and no order", "trail_stop": 25067.0,
                    "initial_stop": 24810.0, "lots": [], "events": []}}


def test_card_risk_and_plan_read_one_stop():
    row = view_parts.open_row(FUT)
    assert row["stop"] == 24810.0
    assert row["risk"]["stop"] == row["stop"]                               # old: no stop on the risk figure
    assert row["gtt_plan"]["stop_in_force"] == row["stop"]                  # old: no stop in force on the plan
    assert row["gtt_plan"]["trail_stop"] == 25067.0                         # the shadow plan's own trail, kept


def test_the_risk_text_names_its_stop_and_basis():
    risk = view_parts.open_row(FUT)["risk"]
    assert risk["text"] == "₹34,280 lost at stop 24,810.00"                 # old: "₹34,280 to stop"
    assert "from your average entry 25,324.00" in risk["help"]
    short = {**FUT, "side": "SELL", "quantity": -65, "avg_price": 25900.0,
             "risk_now": {"stop": 26100.0, "risk_at_stop": 13866.0}}
    assert view_parts.open_row(short)["risk"]["text"] == "₹13,866 lost at stop 26,100.00"


def test_no_plan_stays_no_plan():
    assert view_parts.open_row({**FUT, "gtt_plan": None})["gtt_plan"] is None
