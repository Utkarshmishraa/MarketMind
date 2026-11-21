"""T-4333 (owner 21 Nov 2026): the final run on real recorded prices.

Pins: the contract chosen is a RECORDED one (earliest expiry far enough out, monthly = the month's last recorded, strike nearest the spot, never a model
contract; None when nothing fits); a round trip is bought on the ask side at the first bar at or after the signal and sold on the bid side at the first bar
at or after the plan's exit, with the measured half-spread, slippage and exact charges, and is not priced (None) when there is no bar in time; capital
scenarios say NOT FEASIBLE where a lot (or the lots open together) does not fit; below 20 trades no Monte Carlo figure is shown; the recorded-price record
of a live idea type is joined to its modelled twin on family, side, name, session and entry minute only.
"""
from __future__ import annotations

from datetime import datetime

from backtest.tools import real_price_final_run as fr
from shared.session import IST


def _row(name, expiry, strike, side="CE", first="2026-10-15", last="2026-11-18", root="NIFTY"):
    return {"name": name, "underlying": root, "expiry": expiry, "strike": strike, "side": side, "lot": 65, "first": first, "last": last}


INDEX = [_row("A", "2026-11-17", 25300.0), _row("B", "2026-11-23", 25300.0), _row("C", "2026-11-23", 25350.0), _row("D", "2026-11-27", 25300.0),
         _row("E", "2026-11-23", 25300.0, side="PE"), _row("F", "2026-11-23", 25300.0, root="BANKNIFTY")]


def test_the_contract_is_a_recorded_one_with_the_earliest_far_enough_expiry_and_the_nearest_strike():
    from datetime import date
    day = date(2026, 11, 18)
    assert fr.choose(INDEX, "NIFTY", "CE", day, 25340.0, 1)["name"] == "C", "the strike nearest the spot, on the earliest expiry at least 1 day out"
    assert fr.choose(INDEX, "NIFTY", "CE", day, 25340.0, 8)["name"] == "D", "an 8-day floor skips the nearer expiries"
    assert fr.choose(INDEX, "NIFTY", "PE", day, 25340.0, 1)["name"] == "E"
    assert fr.choose(INDEX, "NIFTY", "CE", day, 25340.0, 30) is None, "nothing recorded fits: no model contract is invented"
    assert fr.choose(INDEX, "NIFTY", "CE", date(2026, 12, 30), 25340.0, 1) is None, "outside the recorded days"
    assert fr.choose(INDEX, "NIFTY", "CE", day, 25340.0, 1, monthly=True)["name"] == "D", "monthly: the last recorded expiry of that month"


def _contract(opens):
    base = datetime(2026, 11, 18, 10, 0, tzinfo=IST).timestamp()
    return {"name": "NIFTY26N2325300CE", "underlying": "NIFTY", "lot": 65, "strike": 25300.0, "side": "CE", "t": [base + 60 * k for k in range(len(opens))],
            "o": list(opens), "h": list(opens), "l": list(opens), "c": list(opens)}


def test_a_round_trip_is_bought_on_the_ask_and_sold_on_the_bid_with_charges_and_no_bar_means_no_trade():
    c = _contract([100.0] * 5 + [120.0] * 5)
    at = c["t"][1] - 5
    got = fr.price_trade(c, at, c["t"][6] - 5, 0.01)
    assert got and got["entry"] > 101.0 and got["exit"] < 119.0, "ask above the bar open, bid below the exit bar's open"
    assert got["gross"] == round((got["exit"] - got["entry"]) * 65, 2) and got["charges"] > 0 and got["net"] == round(got["gross"] - got["charges"], 2)
    assert got["entry_at"] > "2026-11-18T10:00" and got["exit_at"] > got["entry_at"]
    assert fr.price_trade(c, c["t"][-1] + 3600, c["t"][-1] + 7200, 0.01) is None, "no bar at or after the entry in time"
    assert fr.price_trade(c, at, c["t"][-1] + 3600, 0.01) is None, "no exit bar within five minutes of the exit instant"
    flat = fr.price_trade(_contract([100.0] * 10), at, c["t"][6] - 5, 0.01)
    assert flat["net"] < 0, "a flat premium loses the spread and the charges"


def _t(entry_at, exit_at, outlay, net):
    return {"entry_at": entry_at, "exit_at": exit_at, "outlay": outlay, "net": net, "ret_on_premium_pct": 100 * net / outlay, "session": entry_at[:10]}


def test_capital_scenarios_say_not_feasible_where_a_lot_or_the_open_lots_do_not_fit():
    trades = [_t("2026-11-18T10:00", "2026-11-18T11:00", 80_000.0, 5_000.0), _t("2026-11-18T10:30", "2026-11-18T12:00", 80_000.0, -2_000.0)]
    table = fr.capital_table(trades)
    assert table["100000"]["feasible"] is False and "NOT FEASIBLE" in table["100000"]["why"], "two lots open together need Rs 1.6 lakh"
    assert table["200000"]["feasible"] and table["200000"]["net"] == 3_000 and table["500000"]["final_equity"] == 503_000
    assert fr.capital_table([])["100000"]["why"] == "no priced trade"


def test_below_twenty_trades_no_monte_carlo_figure_and_a_small_record_is_not_readable():
    s = fr.summarise([_t(f"2026-11-{10 + k:02d}T10:00", f"2026-11-{10 + k:02d}T11:00", 10_000.0, 100.0 * (1 if k % 2 else -1)) for k in range(6)])
    assert s["n"] == 6 and s["readable"] is False and s["risk"]["state"] == "TOO_FEW_TRADES"
    assert s["win_pct"] == 50.0 and s["profit_factor"] == 1.0 and s["max_drawdown"] == 100.0
    assert s["net_per_lot"]["lo"] <= s["net_per_lot"]["mean"] <= s["net_per_lot"]["hi"]


def test_a_live_types_recorded_price_trades_are_joined_to_their_modelled_twins_on_the_same_minute():
    def tr(layer, net, minute="10:00", side="CE"):
        return {"family": "F", "side": side, "symbol": "X", "session": "2026-11-10", "entry_at": f"2026-11-10T{minute}:00+05:30", "layer": layer,
                "interval": "minute", "net_rupees": net}
    got = fr.family_comparison([tr("MODELLED", 1000.0), tr("REAL_OPTION", 400.0), tr("MODELLED", -300.0, "11:00"), tr("REAL_OPTION", -500.0, "11:00"),
                                tr("MODELLED", 900.0, "12:00"), tr("REAL_OPTION", 50.0, "13:00")])
    c = got["F|CE"]
    assert c["matched_trades"] == 2 and c["modelled_mean_net"] == 350.0 and c["real_mean_net"] == -50.0
    assert c["share_of_model_edge_kept"] < 0 and c["readable"] is False
    assert c["all_recorded_price_trades"]["n"] == 3, "the unmatched recorded-price trade still counts in the family's own record"
