"""MM-MVP-024 (T-3299): the execution model reads recorded quotes (raw capture bid / ask / depth) when it has them.

Old behaviour this fails on: every entry filled in full at the alert's ask + slippage, whatever the order book held;
a contract with too few offers at the limit, or none, still counted as a full trade, and nothing said which source
priced the entry. Mocked bars and quotes, fixed dates; no Kite, no store.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from backtest.research import costs as rc
from backtest.research import execution as ex
from backtest.research import portfolio

DAY = "2026-10-27"
T0 = datetime.fromisoformat(f"{DAY}T10:00:00+05:30")
START = T0 + timedelta(minutes=1)
COSTS = rc.dated(DAY)[0]
CELL = {"median": 0.5, "pct": 1.0, "p90": 2.0}
LOT = 50.0
BARS = [SimpleNamespace(open_time=START + timedelta(minutes=m), open=100.0, high=101.0, low=99.0, close=100.0)
        for m in range(3)]


def quote(asks, seconds=5, bids=((99.9, 100),)):
    return ex.Quote(START + timedelta(seconds=seconds), tuple(bids), tuple(asks))


def sim(quotes=None, lots=1, model="base"):
    return ex.simulate(ask=100.0, stop=90.0, target=110.0, bars=BARS, start=START, exit_at=START + timedelta(minutes=3),
                       lot=LOT, model=ex.MODELS[model], cell=CELL, tick=0.05, costs=COSTS, symbol="X26NOV100CE",
                       quotes=quotes, lots=lots)


def test_without_recorded_quotes_the_entry_is_modelled_and_labelled_assumed():
    t = sim()
    assert t["entry_fill"] == 100.05 and t["fill"] == ex.ASSUMED and t["quote_source"] == ex.SOURCE_FRICTION
    assert t["quote_missing"] is False and t["filled_lots"] is None


def test_enough_offers_at_the_limit_fill_in_full_at_the_recorded_prices():
    t = sim([quote([(100.0, 60), (100.05, 200)])], lots=2)        # limit 100.05 (ask + 1 tick, base)
    assert (t["fill"], t["filled_lots"], t["wanted_lots"]) == (ex.FULL, 2, 2)
    assert t["entry_fill"] == round((60 * 100.0 + 40 * 100.05) / 100, 4)
    assert t["quote_source"] == ex.SOURCE_RECORDED and t["result"] in ex.CLASSES and t["result"] != ex.NO_FILL


def test_offers_short_of_the_wanted_lots_are_a_partial_fill():
    t = sim([quote([(100.0, 50), (100.10, 500)])], lots=3)        # 100.10 is above the limit: only 1 lot
    assert (t["fill"], t["filled_lots"], t["wanted_lots"]) == (ex.PARTIAL, 1, 3)
    assert t["entry_fill"] == 100.0 and t["net"] is not None


def test_no_whole_lot_at_or_below_the_limit_is_no_fill():
    short = sim([quote([(100.0, 30)])])                          # 30 units, the lot is 50
    above = sim([quote([(100.10, 500)])])                        # the offer ran above the limit
    empty = sim([quote([])])
    for t in (short, above, empty):
        assert t["result"] == ex.NO_FILL and t["fill"] == ex.NO_FILL and t["filled_lots"] == 0
        assert t["net"] is None and t["entry_fill"] is None and t["quote_source"] == ex.SOURCE_RECORDED
    assert "30 at 100" in short["reason"] and "no offer" in empty["reason"]
    counts = ex.classify_counts([short, sim()])
    assert counts[ex.NO_FILL] == 1 and counts["judged"] == 2 and counts["recorded_entries"] == 1


def test_a_quote_outside_the_entry_minute_falls_back_and_says_so():
    late = sim([quote([(100.0, 500)], seconds=61)])
    early = sim([quote([(100.0, 500)], seconds=-1)])
    for t in (late, early):
        assert t["quote_missing"] is True and t["quote_source"] == ex.SOURCE_FRICTION and t["entry_fill"] == 100.05
    assert ex.classify_counts([late])["quote_missing"] == 1


def test_the_first_quote_of_the_entry_minute_is_used():
    t = sim([quote([(100.10, 500)], seconds=30), quote([(100.0, 500)], seconds=2)])
    assert t["fill"] == ex.FULL and t["entry_fill"] == 100.0


def test_quotes_come_from_stored_packets_with_depth_only():
    at = START + timedelta(seconds=3)
    us = int((at - datetime(1970, 1, 1, tzinfo=timezone.utc)) / timedelta(microseconds=1))
    packets = [{"instrument_token": 5001, "mode": "ltp", "last_price": 100.0},
               {"instrument_token": 5001, "mode": "full", "exchange_timestamp": us,
                "depth": {"buy": [{"price": 99.9, "quantity": 75, "orders": 1}, {"price": 0, "quantity": 0, "orders": 0}],
                          "sell": [{"price": 100.05, "quantity": 75, "orders": 1},
                                   {"price": 100.0, "quantity": 25, "orders": 1}]}}]
    qs = ex.quotes_from_packets(packets)
    assert qs == [ex.Quote(at, ((99.9, 75),), ((100.0, 25), (100.05, 75)))]
    assert sim(qs)["entry_fill"] == round((25 * 100.0 + 25 * 100.05) / 50, 4)


def test_the_portfolio_never_takes_a_trade_that_did_not_fill():
    t = {**sim([quote([(100.10, 500)])]), "session": DAY, "fired_at": T0.isoformat(), "symbol": "A", "side": "CE",
         "contract": "A26NOV100CE", "sector": "Banks", "index_group": "g", "score": 1}
    p = portfolio.simulate([t], [DAY], portfolio.Config(), lambda d: COSTS)
    assert p["taken"] == 0 and p["not_filled"] == 1 and p["unjudged"] == 0
