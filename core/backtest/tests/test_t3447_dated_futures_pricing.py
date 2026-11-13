"""T-3447: futures trades are priced on the dated contract of the entry session (rolled at expiry), never on the continuous
series. Fixed, SIMULATED day bars: each contract trades at its own constant basis over the cash close, Kite's raw series
switches contract on the first session after each modelled monthly expiry."""
from bisect import bisect_left
from datetime import date, datetime, timedelta, timezone

import pytest

from backtest.core import continuous, dated_futures
from backtest.core.data import Bar
from backtest.tools import continuous_futures_study as cfs
from backtest.tools.tomorrow_watchlist_stretch_study import fee_pct

IST = timezone(timedelta(hours=5, minutes=30))


def bar(d: date, c: float) -> Bar:
    return Bar(datetime(d.year, d.month, d.day, tzinfo=IST), c, c * 1.01, c * 0.99, c, 1000)


def weekdays(start: date, n: int) -> list[date]:
    out, d = [], start
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d += timedelta(days=1)
    return out


@pytest.fixture(scope="module")
def setting():
    from backtest.core import load_config
    from option_charges import load_costs
    model = load_config()["engine"]["modelled"]
    days = weekdays(date(2024, 1, 1), 60)
    expiries = continuous.monthly_expiries("NIFTY", days[0], days[-1] + timedelta(days=40), model)
    cash = [bar(d, 100 + 0.1 * i) for i, d in enumerate(days)]

    def contract_price(k: int, i: int) -> float:       # contract k's own price on session i: its basis grows by 1 % a month
        return cash[i].close * (1.002 + 0.01 * k)
    raw = [bar(d, contract_price(bisect_left(expiries, d), i)) for i, d in enumerate(days)]
    return {"model": model, "costs": load_costs(), "days": days, "expiries": expiries, "cash": cash, "raw": raw,
            "price": contract_price}


def event(days, entry_i, exit_i, series, side=1):
    entry, exit_ = series[entry_i].open, series[exit_i].close
    return {"side": side, "signal_day": days[entry_i - 1].isoformat(), "entry_day": days[entry_i].isoformat(),
            "exit_day": days[exit_i].isoformat(), "entry_price": entry, "exit_price": exit_,
            "gross_pct": side * (exit_ / entry - 1) * 100, "net_pct": None}


def test_raw_bars_are_given_to_the_contract_kite_held(setting):
    days, e1 = setting["days"], setting["expiries"][0]
    book = dated_futures.book_from_continuous("NIFTY", setting["raw"], setting["cash"], setting["model"])
    assert book["unattributed"] == [] and book["label"] == dated_futures.SOURCE_KITE_RAW
    first = book["contracts"][e1]
    assert max(first) == e1 and min(first) == days[0]                       # the near month up to its own expiry day
    assert min(book["contracts"][setting["expiries"][1]]) == days[days.index(e1) + 1]


def test_a_hold_across_the_expiry_rolls_and_costs_both_legs(setting):
    days, raw, price, costs = setting["days"], setting["raw"], setting["price"], setting["costs"]
    e1 = setting["expiries"][0]
    x = days.index(e1)
    ev = event(days, x - 4, x + 5, raw)                  # the raw series reads the +1 % roll step as the trade's move
    book = dated_futures.book_from_continuous("NIFTY", raw, setting["cash"], setting["model"])
    got = dated_futures.price_trade(ev, book, costs)
    assert got.get("excluded") is None and got["rolls"] == 1
    leg1, leg2 = got["legs"]
    assert (leg1["contract_expiry"], leg1["exit_day"]) == (e1.isoformat(), e1.isoformat())   # old contract closes at its last bar
    assert (leg2["contract_expiry"], leg2["entry_day"]) == (setting["expiries"][1].isoformat(), days[x + 1].isoformat())
    points = (price(0, x) - price(0, x - 4)) + (price(1, x + 5) - price(1, x + 1))
    assert got["gross_pct"] == pytest.approx(points / price(0, x - 4) * 100)
    assert got["gross_pct"] < ev["gross_pct"] - 0.9                         # the roll step is not the trade's profit
    cost = fee_pct(costs, days[x - 4]) + fee_pct(costs, days[x + 1])
    assert got["cost_pct"] == pytest.approx(cost) and got["net_pct"] == pytest.approx(got["gross_pct"] - cost)
    assert got["series_gross_pct"] == ev["gross_pct"] and got["price_source"] == dated_futures.LABEL


def test_adjusted_series_levels_are_never_the_trade_price(setting):
    days, raw, price = setting["days"], setting["raw"], setting["price"]
    adjusted = continuous.adjust("NIFTY", raw, setting["cash"], setting["model"])["bars"]
    ev = event(days, 3, 12, adjusted)                                        # inside the first contract
    assert ev["entry_price"] != pytest.approx(price(0, 3))                   # the adjusted level is not what traded
    book = dated_futures.book_from_continuous("NIFTY", raw, setting["cash"], setting["model"])
    got = dated_futures.price_trade(ev, book, setting["costs"])
    assert got["entry_price"] == pytest.approx(price(0, 3)) and got["exit_price"] == pytest.approx(price(0, 12))
    assert got["series_entry_price"] == ev["entry_price"] and got["rolls"] == 0


def test_missing_contract_data_excludes_the_trade_with_a_label(setting):
    days, raw, costs = setting["days"], setting["raw"], setting["costs"]
    x = days.index(setting["expiries"][0])
    holed = [b for b in raw if b.session != days[5]]
    book = dated_futures.book_from_continuous("NIFTY", holed, setting["cash"], setting["model"])
    got = dated_futures.price_trade(event(days, 5, 9, raw), book, costs)
    assert got["excluded"] == dated_futures.NO_CONTRACT_DATA and got["gross_pct"] is None and got["net_pct"] is None
    no_roll_bar = [b for b in raw if b.session != days[x + 1]]               # the next contract's first session is lost
    book = dated_futures.book_from_continuous("NIFTY", no_roll_bar, setting["cash"], setting["model"])
    got = dated_futures.price_trade(event(days, x - 3, x + 4, raw), book, costs)
    assert got["excluded"] == dated_futures.ROLL_GAP and got["entry_price"] is None
    none = dated_futures.book_from_continuous("NIFTY", raw, [], setting["model"])
    priced, excluded = dated_futures.reprice([event(days, 3, 6, raw)], none, costs)
    assert priced == [] and [t["excluded"] for t in excluded] == [dated_futures.NO_CONTRACT_DATA]
    report = dated_futures.audit(priced, excluded)
    assert report["excluded_by_reason"] == {dated_futures.NO_CONTRACT_DATA: 1} and report["dated_priced"] == 0


def test_a_split_inside_the_hold_is_excluded(setting):
    book = dated_futures.book_from_continuous("NIFTY", setting["raw"], setting["cash"], setting["model"])
    days = setting["days"]
    got = dated_futures.price_trade(event(days, 3, 9, setting["raw"]), {**book, "actions": [days[6]]}, setting["costs"])
    assert got["excluded"] == dated_futures.CORPORATE_ACTION_IN_HOLD


class FakeCache:
    def __init__(self, tmp_path, cash, fut):
        self.own, self.cash, self.fut = tmp_path, cash, fut
        (tmp_path / "futures_continuous" / "XYZ").mkdir(parents=True)

    def daily(self, symbol):
        return self.cash

    def continuous_futures(self, name, adjusted=True):
        from backtest.core import load_config
        if not adjusted:
            return {"bars": self.fut, "segments": [self.fut], "gaps": [], "refused": [],
                    "provenance": {"series": "KITE_CONTINUOUS", "label": continuous.RAW_LABEL}}
        out = continuous.adjust(name, self.fut, self.cash, load_config()["engine"]["modelled"])
        return {"bars": out["bars"], "segments": out["segments"], "gaps": out["gaps"], "refused": [],
                "provenance": {"series": "KITE_CONTINUOUS", "label": continuous.ADJUSTED_LABEL,
                               "method": continuous.ADJUSTED_METHOD, "adjustment": out["adjustment"]}}

    def partition_dir(self, kind, symbol):
        return self.own / kind / symbol


def test_study_prices_futures_trades_on_dated_contracts_and_audits_the_difference(tmp_path):
    from backtest.core import load_config
    from option_charges import load_costs
    config = load_config()
    days = weekdays(date(2016, 1, 4), 2200)
    expiries = continuous.monthly_expiries("XYZ", days[0], days[-1] + timedelta(days=40), config["engine"]["modelled"])
    cash = [bar(d, 100 + 10 * ((i // 15) % 2) + i * 0.05) for i, d in enumerate(days)]
    fut = [bar(d, b.close * (1.002 + 0.003 * (bisect_left(expiries, d) % 2))) for d, b in zip(days, cash)]   # +-0.3 % roll steps
    body = cfs.study(FakeCache(tmp_path, cash, fut), config, load_costs(), days[-1], ["XYZ"])
    audit = body["dated_pricing_audit"]["stock"]["CONTROL_EVERY3"]            # old study: no dated pricing, no audit
    for series in ("AFTER_RAW", "AFTER_ADJUSTED"):
        a = audit[series]
        assert a["dated_priced"] > 0 and a["rolled"] > 0 and a["priced_differently"] > 0
        assert body["before_after"]["stock"]["CONTROL_EVERY3"][series]["n"] == a["dated_priced"]
    assert body["underlyings"][0]["dated_contracts"]["contracts"] > 90
    assert "dated contracts" in body["label"]
    assert len(cfs.audit_lines(body["dated_pricing_audit"])) == 2 * 3 * 2
    assert set(cfs.audit_only(body)) == {"label", "dated_pricing_audit", "dated_contracts"}
