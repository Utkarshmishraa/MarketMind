"""Review C F-2 (17 Nov 2026): a replay alert priced from a 1-minute bar enters at bar close x (1 + h), never at the
traded price, in every execution model; the exit pays the half-spread too, and charges are counted once.

Old behaviour this fails on: ``execution.simulate`` took the alert's entry as the ask, so a bar-priced alert bought at
about the mid and "net base" was overstated by about h x price x lot. Mocked bars, fixed dates; no store, no Kite.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from backtest.research import costs as rc
from backtest.research import execution as ex

DAY = "2026-10-27"
START = datetime.fromisoformat(f"{DAY}T10:01:00+05:30")
COSTS = rc.dated(DAY)[0]
CELL = {"median": 0.5, "pct": 1.0, "p90": 2.0}
LOT = 50.0
BARS = [SimpleNamespace(open_time=START + timedelta(minutes=m), open=100.0, high=101.0, low=99.0, close=100.0)
        for m in range(3)]


def sim(model: str, bar_close: float | None):
    return ex.simulate(ask=100.0, stop=90.0, target=110.0, bars=BARS, start=START, exit_at=START + timedelta(minutes=3),
                       lot=LOT, model=ex.MODELS[model], cell=CELL, tick=0.05, costs=COSTS, symbol="X26NOV100CE",
                       bar_close=bar_close)


@pytest.mark.parametrize("model", ["optimistic", "base", "stress"])
def test_a_bar_priced_entry_pays_the_models_half_spread_and_a_tape_entry_does_not(model):
    tape, bars = sim(model, None), sim(model, 100.0)
    h = ex.half_spread(CELL, ex.MODELS[model])
    if not ex.MODELS[model].late_entry:   # the stress late entry takes the worse of this and the next open x (1 + h)
        assert bars["entry_fill"] - tape["entry_fill"] == pytest.approx(h * 100.0, abs=1e-4)
        assert bars["net"] < tape["net"]
    assert bars["entry_fill"] >= 100.0 * (1 + h) and bars["net"] <= tape["net"]
    assert bars["entry_basis"] == "bar close + half-spread" and tape["entry_basis"] == "ask"


def test_net_base_is_after_spread_both_ways_slippage_and_charges_once():
    from option_charges import round_trip
    t = sim("base", 100.0)
    h = ex.half_spread(CELL, ex.MODELS["base"])
    entry, exit_fill = 100.0 * (1 + h) + 0.05, 100.0 * (1 - h) - 0.05   # time exit at the last close, at the bid
    assert t["entry_fill"] == pytest.approx(entry) and t["exit_fill"] == pytest.approx(exit_fill, abs=1e-4)
    charges = round_trip(t["entry_fill"], t["exit_fill"], LOT, COSTS, None, "X26NOV100CE")
    assert t["charges"] == charges
    assert t["net"] == pytest.approx((t["exit_fill"] - t["entry_fill"]) * LOT - charges, abs=0.01)


def test_the_bar_close_is_read_from_the_alerts_quote_facts():
    from ideas.ideas.option_lane.check import BARS_ESTIMATED
    assert ex.bar_close({"judged_on": "bars", "ask": 149.0}) == 149.0                       # a run before F-1
    assert ex.bar_close({"judged_on": BARS_ESTIMATED, "ask": 150.2, "estimated": {"bar_close": 149.0}}) == 149.0
    assert ex.bar_close({"bid": 148.0, "ask": 150.0}) is None                                 # a quoted alert
    assert ex.row_bar_close({"bar_close": 149.0, "entry": 150.0}) == 149.0
    assert ex.row_bar_close({"judged_on": "bars", "entry": 149.05}) == 149.05                # an old matrix row
    assert ex.row_bar_close({"judged_on": None, "entry": 150.0}) is None
