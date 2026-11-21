"""T-4199 (live 21 Nov 2026: the first Portfolio risk read of a process or day 1.4 s, every later one 30 ms): the recorded daily
bars of each underlying (and the NIFTY reference) are one market-data read each, asked one after the other. They are
independent, so they go out together. The stand-in read below answers only once every underlying's read is in flight at the
same moment (a barrier); the old code asked one at a time, so the first read waited out the barrier and failed.
SIMULATED bars, fixed day, no network."""
from __future__ import annotations

import threading
from datetime import date

import httpx

from trades import portfolio_risk as pr
from trades.tests.test_t3528_portfolio_risk import _Book, _Tracker, _down

DAY = date(2026, 11, 20)
ROWS = [["2026-11-18T00:00:00+05:30", 100.0, 102.0, 99.0, 101.0, 10], ["2026-11-19T00:00:00+05:30", 101.0, 104.0, 100.0, 103.0, 11]]


def test_the_daily_bars_of_several_underlyings_are_read_together_and_each_is_kept_for_its_day(monkeypatch):
    roots = ["BANKNIFTY", "NIFTY", "RELIANCE"]
    barrier = threading.Barrier(len(roots), timeout=5.0)
    asked = []

    def read(client, root, today, calendar_days):
        asked.append(root)
        barrier.wait()                  # old code: the first read waits alone and the barrier breaks
        return ROWS
    monkeypatch.setattr(pr, "recorded_day_rows", read)
    engine = pr.PortfolioRisk(_Tracker([]), _Book(), transport=httpx.MockTransport(_down))
    out = engine.closes_for(roots, DAY)
    assert sorted(asked) == roots and sorted(out) == roots
    assert all(len(closes) == 2 for closes in out.values())          # each underlying has its own closes
    asked.clear()
    assert engine.closes_for(roots, DAY) == out and asked == []       # kept for the day: no second read


def test_an_underlying_whose_bars_cannot_be_read_is_left_out_and_asked_again_next_time(monkeypatch):
    monkeypatch.setattr(pr, "recorded_day_rows", lambda client, root, today, days: ROWS if root == "NIFTY" else None)
    engine = pr.PortfolioRisk(_Tracker([]), _Book(), transport=httpx.MockTransport(_down))
    assert sorted(engine.closes_for(["NIFTY", "SBIN"], DAY)) == ["NIFTY"]
    monkeypatch.setattr(pr, "recorded_day_rows", lambda client, root, today, days: ROWS)
    assert sorted(engine.closes_for(["NIFTY", "SBIN"], DAY)) == ["NIFTY", "SBIN"]   # a failed read is never kept
