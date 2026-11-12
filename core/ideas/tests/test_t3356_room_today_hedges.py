"""Committee review 13 Nov 2026, action 8 (T-3356 follow-up): Room today and the risk day net a protective hedge exactly as
Trades does. Live: Trades' hedges[0] "long BANKNIFTY JAN FUT protected by BANKNIFTY JAN 60000 PE" at_stop -38,242.5, while
risk-day added the two legs each clipped at 0 (-39,538.21 + -6,087.68). The pair's figure is the Tracker's one
trades.hedges.group_of at_stop, carried on its legs by legs_from_tracker and counted once by day_facts. Old code: the legs
were summed one by one. Mocked bodies, fixed inline rates, no clock; no Kite."""
from __future__ import annotations

from ideas.risk_budget_router import legs_from_tracker
from ideas.tests.test_t3357_futures_stop_risk import COSTS
from shared.contracts import daily_budget
from trades import hedges

FUT = {"id": "f1", "position_key": "NFO|BANKNIFTY27JANFUT|NRML", "status": "OPEN", "kind": "FUTURE", "side": "BUY",
       "name": "BANKNIFTY JAN FUT", "tradingsymbol": "BANKNIFTY27JANFUT", "underlying": "BANKNIFTY", "quantity": 30,
       "avg_price": 60500.0, "ltp": 60200.0, "pnl": -9000.0, "levels": {"current_stop": 59000.0}}
PUT = {"id": "p1", "position_key": "NFO|BANKNIFTY27JAN60000PE|NRML", "status": "OPEN", "kind": "OPTION", "side": "BUY",
       "name": "BANKNIFTY JAN 60000 PE", "tradingsymbol": "BANKNIFTY27JAN60000PE", "underlying": "BANKNIFTY",
       "option_type": "PE", "strike": 60000.0, "quantity": 30, "avg_price": 300.0, "ltp": 350.0, "pnl": 1500.0,
       "levels": {"current_stop": 200.0}}
FUT_IN = {"status": "OPEN", "name": "BANKNIFTY JAN FUT", "kind": "FUTURE", "product": "NRML", "exchange": "NFO",
          "tradingsymbol": "BANKNIFTY27JANFUT", "side": "BUY", "avg_entry": 60500.0, "open_quantity": 30,
          "current_stop": 59000.0, "entry_charges": 40.0, "realised_gross": 0.0, "partial_exit_charges": 0.0}
PUT_IN = {**FUT_IN, "name": "BANKNIFTY JAN 60000 PE", "kind": "OPTION", "tradingsymbol": "BANKNIFTY27JAN60000PE",
          "avg_entry": 300.0, "current_stop": 200.0, "entry_charges": 30.0}


def _body():
    items = [{**FUT, "risk_inputs": dict(FUT_IN)}, {**PUT, "risk_inputs": dict(PUT_IN)}]
    groups = hedges.annotate(items)          # the Tracker's one function, as positions() serves it
    return {"items": items, "hedges": groups}


def test_room_today_counts_a_hedged_pair_once_at_the_figure_trades_shows():
    body = _body()
    (group,) = body["hedges"]
    assert group["at_stop"] == -24000.0      # the FUT to 59,000: -45,000; the PE worth 1,000 there: +21,000
    legs, reason = legs_from_tracker(body)
    assert reason is None and all(leg["hedge"]["group"] == group["id"] for leg in legs)
    facts = daily_budget.day_facts(legs, COSTS)
    assert facts["open_risk"] == 24000.0                                  # old code: each leg at its own stop, added
    assert facts["hedges_netted"]["open_risk_per_leg"] > 45000.0
    assert facts["used"] == 24000.0 and len(facts["legs"]) == 2


def test_legs_outside_a_hedge_are_counted_as_before():
    legs, _ = legs_from_tracker({"items": [{**FUT, "risk_inputs": dict(FUT_IN)}], "hedges": []})
    facts = daily_budget.day_facts(legs, COSTS)
    assert "hedges_netted" not in facts
    assert facts["open_risk"] == -daily_budget.leg_at_stop(FUT_IN, COSTS)["pnl_at_stop"]
