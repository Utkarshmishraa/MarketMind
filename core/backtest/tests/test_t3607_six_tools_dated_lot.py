"""T-3607 follow-up: the six study tools still calling lot_of(expiry) price each modelled contract on the one dated-lot rule,
lot_of(entry session, expiry) from owner_method_study.model_inputs (engine.session_lot: the lot NSE printed on or before
that session, never a later file day). Each test runs the tool's own pricing path on a tiny synthetic set with a strict
two-argument lot reader. Synthetic bars on fixed dates, a stand-in pricing; no market data, no Kite, no orders.

Old code: lot_of(expiry) raised TypeError (missing 'expiry'), so every one of these runs crashed at its first priced row."""
from __future__ import annotations

import json
import math
import pickle
from datetime import date, datetime, timedelta
from types import SimpleNamespace

import numpy as np
import pytest

from backtest import ema_cross_cuts as ec
from backtest.tools import cup_handle_study as cup
from backtest.tools import double_top_bottom_study as dtb
from backtest.tools import ema_cross_timeframes_study as study
from backtest.tools import flag_pole_study as flag
from backtest.tools import momentum_continuation_study as mc
from backtest.tools import owner_method_study as o
from backtest.tools import setup_search
from backtest.tools import stock_ema45_hold_study as ema45
from backtest.tools import tomorrow_watchlist_stretch_study as stretch
from backtest.tools import trend_pullback_study as tp
from shared.contracts.bar import Bar
from shared.session import IST

EXPIRIES = [date(2024, 6, 27), date(2024, 7, 25), date(2024, 8, 29)]
LOT = 50
HOLIDAYS = {date(2024, 6, 17)}     # Bakri Id (NSE holiday list 2024)


def sessions(count: int, start: date = date(2024, 6, 3)) -> list[date]:
    out, day = [], start
    while len(out) < count:
        if day.weekday() < 5 and day not in HOLIDAYS:
            out.append(day)
        day += timedelta(days=1)
    return out


DAYS = sessions(30)


def price(k: int) -> float:
    return 1000.0 + 0.05 * k + 6.0 * math.sin(k / 9.0)


def five_minute(days: list[date] = DAYS) -> list[Bar]:
    out = []
    for d, day in enumerate(days):
        for k in range(75):
            c = price(d * 75 + k)
            out.append(Bar(datetime(day.year, day.month, day.day, 9, 15, tzinfo=IST) + timedelta(minutes=5 * k), c, c + 0.5, c - 0.5, c, 100.0))
    return out


def daily_of(bars: list[Bar]) -> list[SimpleNamespace]:
    by: dict = {}
    for b in bars:
        by.setdefault(b.ts.date(), []).append(b)
    return [SimpleNamespace(session=d, open=g[0].open, high=max(b.high for b in g), low=min(b.low for b in g), close=g[-1].close, volume=100.0 * len(g))
            for d, g in sorted(by.items())]


class StandIn:
    """What a tool reads from owner_method_study.Pricing; records the session and lot of every priced contract."""
    rate = 0.065

    def __init__(self) -> None:
        self.lot_days: list[date] = []
        self.priced: list[tuple[date, int]] = []

    def expiry_at(self, expiry: date) -> datetime:
        return datetime(expiry.year, expiry.month, expiry.day, 15, 30, tzinfo=IST)

    def lot_of(self, day: date, expiry: date) -> int:    # the one dated-lot rule's shape: (session, expiry)
        assert isinstance(day, date) and day <= expiry
        self.lot_days.append(day)
        return LOT

    def net(self, entry, exit_price, day, at_in, at_out, strike, spot_in, spot_out, kind, lot):
        assert lot == LOT and day == self.lot_days[-1]     # priced on the lot known at its own entry session
        self.priced.append((day, lot))
        return (1.0, 2.0, 3.0, 4.0)


@pytest.fixture
def px(monkeypatch):
    stand = StandIn()

    def inputs(ctx, cache, root, group, symbol_days, *rest):
        n = len(symbol_days)
        return [0.2] * n, [list(EXPIRIES)] * n, [5.0] * n, stand, stand.lot_of
    monkeypatch.setattr(o, "model_inputs", inputs)
    return stand


def test_double_top_bottom_prices_on_the_entry_session_lot(px, monkeypatch):
    monkeypatch.setattr(stretch, "fee_pct", lambda *a, **k: 0.0)
    days = DAYS[:10]
    prices = dtb.Prices("X", {}, {ec.to_day(d): i for i, d in enumerate(days)}, days, [0.2] * 10, [list(EXPIRIES)] * 10, [5.0] * 10, px, px.lot_of)
    s = object.__new__(dtb.Series)
    s.intraday, s.session = False, np.array([ec.to_day(d) for d in days])
    row = {"entry": 1000.0, "exit": 1010.0, "session": ec.to_day(days[2]), "exit_session": ec.to_day(days[4]), "points": 10.0, "risk": 5.0,
           "entry_i": 2, "exit_i": 4, "exit_at_open": False}
    got = dtb.price_trade(row, s, prices, 1)
    assert px.priced == [(days[2], LOT)] and got["opt_rs"] == 2.0


def test_trend_pullback_prices_on_the_entry_session_lot(px):
    days = DAYS[:10]
    st = SimpleNamespace(days=days, o=np.full(10, 1000.0), c=np.full(10, 1005.0), bars=[])
    rows = tp.premium_rows(st, [(None, 2, 3, None, None)], None, None, "X", days)
    assert len(rows) == len(tp.PREMIUM_HOLDS) and {d for d, _ in px.priced} == {days[3]}


def test_flag_pole_prices_on_the_entry_session_lot(px, monkeypatch, tmp_path):
    days = DAYS[:10]
    monkeypatch.setattr(setup_search, "wait_for_memory", lambda *a, **k: None)
    monkeypatch.setattr(flag, "_dev_daily", lambda symbol: [SimpleNamespace(session=d, open=1000.0) for d in days])
    monkeypatch.setattr(flag, "_CTX", {"ctx": None, "cache": None, "calendar": days})
    target = tmp_path / "x.pkl"
    req = ("k", "CE", ec.to_day(days[2]), 0, 1000.0, {2: (ec.to_day(days[4]), 1010.0)})
    flag._premium_job(("X", "X", 1, [req], str(target)))
    assert pickle.loads(target.read_bytes()) and set(px.priced) == {(days[2], LOT)}     # both sides, one entry session


def test_cup_handle_prices_on_the_entry_session_lot(px, monkeypatch, tmp_path):
    bars = daily_of(five_minute())
    cache = SimpleNamespace(daily=lambda symbol: bars)
    windows = {"range": [DAYS[0].isoformat(), DAYS[-1].isoformat()], "holdout_from": "2024-12-01"}
    monkeypatch.setattr(study, "lower_priority", lambda: None)
    monkeypatch.setattr(o, "load_context", lambda data: (None, cache, windows, None))
    rows = [{"symbol": "X", "root": "X", "group": 1, "events": [{"t": 2, "side": 1, "day": DAYS[2].isoformat()}],
             "control": {1: {"near": np.zeros(30, bool)}, -1: {"near": np.zeros(30, bool)}}}]
    monkeypatch.setattr(cup, "_load_rows", lambda work: rows)
    (tmp_path / "windows.json").write_text(json.dumps({"calendar": [d.isoformat() for d in DAYS]}), encoding="utf-8")
    cup.run_price(tmp_path, tmp_path, None)
    priced = pickle.loads((tmp_path / "priced" / "X.pkl").read_bytes())
    assert priced and {d for d, _ in px.priced} == {DAYS[3]}     # bought at the next open after the signal day


def _windows() -> dict:
    return {"development": {d.isoformat() for d in DAYS}, "holdout_from": "2024-12-01"}


def _cache():
    bars = five_minute()
    daily = daily_of(bars)
    return SimpleNamespace(bars=lambda tf, symbol: bars, daily=lambda symbol: daily)


def test_momentum_continuation_prices_on_the_entry_session_lot(px, tmp_path):
    got = mc.build_symbol("X", "X", 1, None, _cache(), _windows(), DAYS, tmp_path / "x.npz")
    assert got == "built" and px.priced and {d for d, _ in px.priced} <= set(DAYS)


def test_stock_ema45_hold_prices_on_the_entry_session_lot(px, tmp_path):
    got = ema45.build_stock("X", "X", None, _cache(), _windows(), DAYS, tmp_path / "x.npz")
    assert got == "built" and px.priced and {d for d, _ in px.priced} <= set(DAYS)
