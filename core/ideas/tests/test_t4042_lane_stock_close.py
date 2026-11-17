"""T-4042 (live 17 Nov 2026, 15:18-15:25 IST): the options lane's My strategies reader said "124 symbols' minute bars not
in yet" and the lane's index reads went BarsLate ("Option lane bars unreadable"), while stock 1-minute bars rightly end at
15:14: the cash segment's continuous session (CM_CAS) ends at 15:15 in the CAS era, then the closing auction runs.

Root cause: the reader waited for (and read, urgently) every stock's minutes up to the newest candle of the session grid,
and the scan judged a stock up to its last bar, whatever segment phase that bar fell in. Now a stock's minutes end at its
own segment's continuous close (my_strategies.stock_close, from shared.session): no stock setup is judged on a candle of
the closing auction and no stock is "behind" one.

Fixed clock, the real session schedule (17 Nov 2026, era NSE-CAS-2026-09), mocked bars; no Kite, no network."""
from __future__ import annotations

import asyncio
from datetime import date, datetime
from types import SimpleNamespace

from ideas.ideas import my_strategies as my
from ideas.ideas.option_lane import live
from ideas.tests.test_t3144_my_strategies import history, minutes, settings, strategy_raw
from ideas.tests.test_t3861_mine_warm_up import _Service, _drain
from shared.session import IST

DAY = date(2026, 11, 17)


def _at(hh: int, mm: int, ss_: int = 0) -> datetime:
    return datetime(DAY.year, DAY.month, DAY.day, hh, mm, ss_, tzinfo=IST)


def test_the_scan_judges_no_stock_setup_on_a_candle_after_the_stock_close(tmp_path):
    loaded = settings(tmp_path, strategy_raw(config={"timeframe_minutes": 5}))
    old = history(-1)
    bars = minutes(DAY, "09:15", 6 * 60 + 5, old[-1].close, 0.01)      # 09:15 .. 15:19, as if auction minutes came in
    row = my.Row("AAA", False, my.series_of(old, bars, DAY), "2026-11-24", 1)
    seen: dict = {}
    my.scan(loaded, [row], None, _at(15, 21), seen)
    assert seen[("MY_TEST", "AAA")] == _at(15, 15)   # old code: the 15:15-15:20 auction candle (close 15:20)
    _signals, stats = my.scan(loaded, [row], None, _at(15, 26), seen)
    assert stats["judged"] == 0


class _StockClose(_Service):
    """The lane's read path with every stock's minutes ending at 15:14 (the last continuous minute)."""

    def __init__(self, clock: list) -> None:
        super().__init__(clock)
        self.urgent: list = []

    async def _prefetch(self, requests, now, urgent, deadline):
        if urgent:
            self.urgent.extend(requests)
        done = await super()._prefetch(requests, now, urgent, deadline)
        for (token, interval), held in list(self.cache.held.items()):
            if interval == "1m":
                self.cache.held[(token, interval)] = [b for b in held if b.ts < _at(15, 15)]
        return done


def test_the_lane_waits_for_no_stock_minute_after_the_stock_close(monkeypatch):
    from ideas import clock as clk
    v = [1000.0]
    monkeypatch.setattr(clk, "monotonic", lambda: v[0])
    five = SimpleNamespace(minutes=5, universe="all", watchlist=None, family="MY_STOCK_5",
                           config={"extras": {"day_week_trend": {"enabled": False}}})
    monkeypatch.setattr(my, "load", lambda *a, **k: SimpleNamespace(
        live=lambda: (five,), run_minutes_after_close=4, warm_days=21, index_roots=(), problems=()))
    monkeypatch.setattr(my, "scan", lambda settings, rows, nifty, at, seen: ([], {
        "symbols": len(rows), "judged": 0, "signals": 0, "no_data": 0, "failed": 0, "no_bars_today": 0, "by_family": {}}))
    service = _StockClose(v)
    stocks = [f"S{i:03d}" for i in range(50)]
    tokens = {s: 1000 + i for i, s in enumerate(stocks)}
    contracts = {s: [SimpleNamespace(expiry=date(2026, 11, 24))] for s in stocks}
    lane = live.LiveLane(service)

    async def afternoon():
        for at in (_at(15, 19, 5), _at(15, 21, 5)):
            service.now = at
            service.urgent.clear()
            await lane.signals(at, tokens, contracts)
            await _drain()
            v[0] += 120.0
    asyncio.run(afternoon())
    state = service.state["option_lane_my_strategies"]
    # old code: 50 urgent minute reads at 15:21 for the 15:20 candle and "50 symbols' minute bars not in yet"
    assert service.urgent == [] and state["lagging"] == 0, state
    assert "not in yet" not in state["words"] and "for the 15:15 candle" in state["words"], state["words"]
