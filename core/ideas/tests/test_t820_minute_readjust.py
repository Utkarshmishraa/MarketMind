"""T-820: the minute-history archive is re-fetched whole when Kite re-adjusts a stock's past candles for a corporate
action, instead of merging adjusted new candles into unadjusted old ones. SIMULATED candles, fake gateway."""
from __future__ import annotations

import asyncio
import json
from datetime import date, datetime, timedelta

from backtest.tools import fetch_minute_history as fmh
from shared.contracts.kite_history import READJUST_OVERLAP_DAYS, moved_closes


def candles(day: date, price: float, n: int = 375) -> list:
    """One full session of 1-minute candles (09:15-15:29) at a flat SIMULATED price."""
    t = datetime(day.year, day.month, day.day, 9, 15)
    return [[(t + timedelta(minutes=i)).strftime("%Y-%m-%dT%H:%M:%S+0530"), price, price, price, price, 100]
            for i in range(n)]


def sessions(first: date, n: int) -> list[date]:
    import shared.session
    out, d = [], first
    while len(out) < n:
        if shared.session.load().is_trading_day(d):   # F1: bars only on verified sessions (Mon 14 Sep 2026 is a holiday)
            out.append(d)
        d += timedelta(days=1)
    return out


def test_moved_closes_ignores_the_last_stored_session_and_noise():
    old = candles(date(2026, 10, 12), 100.0, 3) + candles(date(2026, 10, 13), 101.0, 3)
    same = [r[:4] + [r[4] + 1e-9, r[5]] for r in old]
    assert moved_closes(old, same) == []
    partial_day_moved = candles(date(2026, 10, 13), 105.0, 3)                 # the last stored day may be partial
    assert moved_closes(old, partial_day_moved) == []
    halved = [r[:4] + [r[4] / 2, r[5]] for r in candles(date(2026, 10, 12), 100.0, 3)]
    assert len(moved_closes(old, halved)) == 3


def test_a_split_replaces_the_archive_instead_of_mixing(tmp_path, monkeypatch):
    days = sessions(date(2026, 9, 1), 20)
    split_day = days[15]
    stored_days, new_day = days[:19], days[19]

    def kite_series(after_split: bool):   # what Kite serves: halved before the split once it re-adjusted
        out = []
        for d in days:
            price = 1000.0 if d < split_day else 500.0
            out += candles(d, price / 2 if (after_split and d < split_day) else price)
        return out

    calls = []
    current = {"after": False}

    async def fake_fetch(client, settings, headers, limiter, token, interval, start, end, sleep=None, recheck=False):
        calls.append((interval, start.date(), end.date(), recheck))
        return [r for r in kite_series(current["after"]) if start.date() <= date.fromisoformat(r[0][:10]) <= end.date()]

    async def fake_instruments(client, exchange):
        return [{"tradingsymbol": "SPLITCO", "instrument_token": 7, "segment": "NSE"}]

    class _Client:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

    monkeypatch.setattr(fmh, "fetch", fake_fetch)
    monkeypatch.setattr(fmh, "instruments", fake_instruments)
    monkeypatch.setattr(fmh, "option_underlyings", lambda: {"SPLITCO"})
    monkeypatch.setattr(fmh, "SECTOR_INDICES", [])
    # 1) archive the first 19 sessions before Kite re-adjusted (the split is not yet known: one series, prices as served)
    asyncio.run(fmh.main(stored_days[0], stored_days[-1], 0, client_factory=_Client, out=tmp_path))
    # 2) the ex-date passes: Kite now serves the adjusted history; the nightly refresh adds the newest session
    current["after"] = True
    calls.clear()
    asyncio.run(fmh.main(new_day, new_day, 0, client_factory=_Client, out=tmp_path))
    data = json.loads((tmp_path / "minute" / "SPLITCO.json").read_text())
    closes = {r[0][:10]: r[4] for r in data["candles"]}
    assert all(closes[d.isoformat()] == 500.0 for d in days), "one consistent adjusted series, no fake 50 % gap"
    assert data["readjusted"]["moved"] and data["from"] == stored_days[0].isoformat()
    assert calls[0][1] <= stored_days[-1] - timedelta(days=READJUST_OVERLAP_DAYS) + timedelta(days=0)   # overlap read
    assert calls[0][3] is True                          # T-3781: the overlap is market-data's corporate-action re-read
    assert calls[1][1] == stored_days[0] and calls[1][3] is False                                  # whole-span refetch
