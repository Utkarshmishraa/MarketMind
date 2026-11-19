"""T-3756 slice: the position co-pilot block (trades/copilot.py) of an open position: plan, R now, distance to the stop and to the
next target in premium, percent and UNDERLYING points through the delta, and the modelled decay per trading hour. Fixed IST
clock (Monday 23 Nov 2026, 11:00, in session), SIMULATED positions; no network, no Kite, no order. Fails on the old code: no
co-pilot existed."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import shared.session
from trades import copilot
from trades.view_parts import open_row

IST = timezone(timedelta(hours=5, minutes=30))
NOW = datetime(2026, 11, 23, 11, 0, tzinfo=IST)
SCHEDULE = None   # the committed schedule (shared.session.load)


def item(**kw):
    base = {"id": "p1", "tradingsymbol": "BANKNIFTY26DEC60500CE", "underlying": "BANKNIFTY", "kind": "OPTION", "side": "BUY",
            "option_type": "CE", "strike": 60500.0, "expiry": "2026-12-29", "quantity": 30, "lot_size": 30, "lots": 1,
            "avg_price": 700.0, "ltp": 650.0, "underlying_ltp": 60000.0, "pnl": -1500.0,
            "levels": {"stop": 560.0, "targets": [800.0, 900.0]}, "risk_now": {"stop": 560.0, "r_multiple_now": -0.36},
            "price": {"ltp": 650.0, "state": "live", "stale": False, "price_at": NOW.isoformat(), "label": "live"}}
    out = {**base, **kw}
    out["price"] = {**base["price"], "ltp": out["ltp"]}   # the price block follows the position's own price
    return out


def build(**kw):
    it = item(**kw)
    row = open_row(it)
    return row, copilot.block(row, it, NOW, SCHEDULE)


def test_a_bought_call_gets_distances_in_premium_percent_and_underlying_points():
    row, out = build()
    assert out["state"] == "ok" and out["information_only"] is True and "never an order" in out["label"]
    assert out["plan"]["entry"] == 700.0 and out["plan"]["stop"] == 560.0 and out["plan"]["next_target"] == 800.0
    assert out["plan"]["r_now"] == -0.36
    to_stop, to_target = out["distance"]["to_stop"], out["distance"]["to_target"]
    price = row["now"]["price"]
    assert to_stop["premium"] == round(price - 560.0, 2) and to_stop["premium"] > 0                 # room before the stop
    assert to_target["premium"] == round(800.0 - price, 2)                                       # room to the target
    assert to_stop["pct"] == round((price - 560.0) / price * 100, 2)
    # a call's delta is between 0 and 1, so the underlying moves MORE than the premium does
    assert to_stop["underlying_points"] > to_stop["premium"] and to_target["underlying_points"] > to_target["premium"]
    assert "about" in out["distance"]["points_basis"] and "MODELLED" in out["distance"]["points_basis"]


def test_a_bought_option_loses_to_time_and_the_figure_per_hour_is_the_day_over_the_session_hours():
    _row, out = build()
    decay = out["decay"]
    assert decay["per_day_rupees"] < 0 and decay["per_hour_rupees"] < 0
    hours = shared.session.load().session_minutes(NOW.date(), "FO") / 60.0   # the schedule's own F&O session length
    assert 6 < hours < 7 and abs(decay["per_hour_rupees"] - decay["per_day_rupees"] / hours) < 0.02
    assert "MODELLED" in decay["basis"]


def test_a_sold_option_gains_from_time_and_the_stop_is_above_the_price():
    _row, out = build(side="SELL", quantity=-30, avg_price=600.0, levels={"stop": 720.0, "targets": [450.0]},
                      risk_now={"stop": 720.0, "r_multiple_now": 0.4})
    assert out["decay"]["per_day_rupees"] > 0
    assert out["distance"]["to_stop"]["premium"] == round(720.0 - 650.0, 2)          # room before the stop, side-signed
    assert out["distance"]["to_target"]["premium"] == round(650.0 - 450.0, 2)


def test_a_future_has_a_delta_of_one_and_no_decay_so_points_equal_price_points():
    _row, out = build(kind="FUTURES", tradingsymbol="BANKNIFTY26DECFUT", option_type=None, strike=None, ltp=60000.0,
                      avg_price=59800.0, levels={"stop": 59500.0, "targets": [60400.0]}, risk_now={"stop": 59500.0})
    assert out["distance"]["to_stop"]["underlying_points"] == 500.0 and out["decay"] is None and out["reasons"] == []


def test_a_missing_underlying_price_says_so_and_never_guesses_a_delta():
    _row, out = build(underlying_ltp=None)
    assert out["state"] == "ok" and out["distance"]["to_stop"]["premium"] > 0
    assert out["distance"]["to_stop"]["underlying_points"] is None and out["decay"] is None
    assert out["reasons"] == ["the underlying price now is not held, so no delta"]


def test_no_price_at_all_is_unavailable_and_a_stale_or_closed_price_is_labelled():
    row = open_row(item())
    assert copilot.block({**row, "now": {"price": None, "word": "not known"}}, item(), NOW)["state"] == "unavailable"
    assert copilot.block({**row, "now": {**row["now"], "word": "stale"}}, item(), NOW)["quality"] == "STALE"
    assert copilot.block({**row, "now": {**row["now"], "word": "last close"}}, item(), NOW)["quality"] == "LAST_CLOSE"


def test_an_expired_or_unsolvable_option_gives_reasons_not_numbers():
    _row, out = build(expiry="2026-11-20")                          # already past: no years left, no volatility
    assert out["distance"]["to_stop"]["underlying_points"] is None and out["decay"] is None
    assert out["reasons"] and "volatility" in out["reasons"][0]
