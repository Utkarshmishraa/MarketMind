"""T-3454 / T-3455 / T-3456: what a research run and the modelled stock backtest read.

T-3456: a development run reads the row's warmup_sessions before history_from as indicator warm-up, so a daily-average rule's first
development signals equal the ones computed with the earlier history, and no warm-up signal is scored (old code: the bars were cut to
development sessions first, so the average started cold and its first signals moved).
T-3455: engine.fo_member reads the dated F&O history when the list file carries one: a month with no file is NOT_EVALUATED (old code:
the latest earlier list bridged it, labelled FO_LIST_MONTHLY).
T-3454: a futures-cost row is labelled cash bars as a futures proxy with the basis drift measured from NSE F&O end-of-day closes (old
code: no label, no figure). Synthetic bars, fixture files, no data root, no Kite.
"""
from __future__ import annotations

import math
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

import shared.session
from backtest import research_rules as rr
from backtest.core import engine
from backtest.research import futures_proxy
from backtest.tests.test_t3524_fo_history_months import built  # noqa: F401  (the fixture)

SCHEDULE = shared.session.load()
AVG = 20


def _sessions(first: date, last: date) -> list[date]:
    out, d = [], first
    while d <= last:
        if SCHEDULE.is_trading_day(d):
            out.append(d)
        d += timedelta(days=1)
    return out


def _bar(d: date, c: float):
    return SimpleNamespace(session=d, open=c, high=c, low=c, close=c, volume=1.0)


def avg_cross(inp: rr.RuleInput) -> list[dict]:
    """A close crossing above its AVG-session average (the test's detector)."""
    out, closes = [], [b.close for b in inp.daily]
    for i in range(AVG, len(closes)):
        before = sum(closes[i - AVG:i]) / AVG
        prior = sum(closes[i - AVG - 1:i - 1]) / AVG if i > AVG else before
        if closes[i - 1] <= prior and closes[i] > before:
            out.append(rr.event("bull", rr.PRIMARY, 1, inp.daily[i].session, inp.daily[i].session, closes[i], None, None, 0.0, "CLOSE"))
    return out


class _Data(rr.Data):
    def __init__(self, bars, development, holdout_from):
        super().__init__(None, {"development": development, "holdout_from": holdout_from}, SCHEDULE, Path("."))
        self.bars = bars

    def daily(self, symbol):
        return self.bars[symbol]


def _setup():
    days = _sessions(date(2017, 1, 2), date(2018, 12, 31))
    bars = {"X": [_bar(d, 100 + 10 * math.sin(k / 7)) for k, d in enumerate(days)]}
    dev = {d.isoformat() for d in days if d >= date(2018, 1, 1)}
    row = {"name": "T", "timeframe": "day", "params": {}, "detector": f"{__name__}:avg_cross", "warmup_sessions": 250}
    return bars, dev, row


def test_development_signals_start_warm_and_warmup_signals_are_not_scored():
    bars, dev, row = _setup()
    data = _Data(bars, dev, "2019-06-01")
    got = [e["signal_day"] for e in rr.run_events(row, [rr.development_input(row, data, "X")])]
    full = [e["signal_day"] for e in avg_cross(rr.RuleInput("X", bars["X"]))]
    assert got == [d for d in full if d >= "2018-01-01"]                      # equal to the run with the 2017 history
    assert got[0] < "2018-02-01"                                             # cold, the average had no value before February
    cold = [e["signal_day"] for e in rr.run_events(row, [rr.development_input({**row, "warmup_sessions": 0}, data, "X")])]
    assert cold != got and min(cold) >= "2018-01-01"


def test_warmup_never_reads_the_holdout():
    bars, dev, row = _setup()
    with pytest.raises(rr.HoldoutReadError):
        rr.development_input(row, _Data(bars, dev | {"2018-12-31"}, "2018-12-31"), "X")


def test_bars_digest_covers_the_warmup_span():
    bars, dev, row = _setup()
    a = rr.series_digest(_Data(bars, dev, "2019-06-01"), "day", "X")
    moved = {"X": [_bar(b.session, b.close + (1 if b.session == date(2017, 6, 1) else 0)) for b in bars["X"]]}
    assert rr.series_digest(_Data(moved, dev, "2019-06-01"), "day", "X") != a
    assert rr.DEV_FORMAT == "series/3"


def test_engine_fo_member_reads_the_dated_history(built):  # noqa: F811
    spec = {"monthly_list": {"file": str(built), "until": "2026-10-13"}, "missing_history": "exclude"}
    ctx = SimpleNamespace(model={"fo_membership": spec}, cache=SimpleNamespace(contracts=lambda as_of=None: {}))
    assert engine.fo_member(ctx, "KEEP", date(2018, 3, 1)) == (True, engine.FO_HISTORY)
    assert engine.fo_member(ctx, "LEFTCO", date(2018, 3, 1)) == (False, engine.FO_HISTORY)
    assert engine.fo_member(ctx, "KEEP", date(2018, 2, 1)) == (None, None)       # no file that month: never the January list


def test_futures_row_is_labelled_a_cash_proxy_with_the_measured_basis_drift():
    d0, d1, d2 = date(2019, 1, 1), date(2019, 1, 2), date(2019, 1, 3)
    cash = {d0: 100.0, d1: 100.0, d2: 100.0}
    fut = {d0: {"2019-01-31": 101.0}, d1: {"2019-01-31": 100.8}, d2: {"2019-01-31": 100.5, "2019-02-28": 101.4}}
    assert [round(x, 6) for x in futures_proxy.drifts(cash, fut)] == [0.2, 0.3]

    class Store:
        def futures(self, name, before):
            assert before == "2019-06-01"
            return fut

    data = _Data({"X": [_bar(d, c) for d, c in cash.items()]}, {d.isoformat() for d in cash}, "2019-06-01")
    data._fo_store = Store
    data.symbols = lambda universe: ["X"]
    got = rr._futures_proxy({"costs": "futures", "universe": ["X"], "detector": f"{__name__}:avg_cross"}, data)
    assert got["basis"] == futures_proxy.FUTURES_PROXY and got["measured"]["drift_pct_per_session"] == pytest.approx(0.25)
    assert rr._futures_proxy({"costs": "option"}, data) is None
    assert "futures proxy" in rr.traded_basis({"costs": "futures", "timeframe": "day", "my_strategy": None})
