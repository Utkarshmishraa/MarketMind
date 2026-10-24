"""T-1313: the decision engine's live bar windows end at the last COMPLETED bar, never at 'now'.

Old: BarCache.fetch_window returned (last + step, now), so every history read could hold the forming bar and
market-data's candle cache never stored one (22 Oct: 0 hits, 7,303 misses, 6,543 not cacheable). New: ``to`` is the
last closed bar's open + bar - 1 s. Same closed bars, asked for at the same moment. Fakes only: never Kite.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

from orchestrator import bar_source
from orchestrator.bar_source import EngineBars
from orchestrator.candles import Candle
from orchestrator.ideas.barcache import BarCache, completed_end, last_completed_open
from orchestrator.ideas.series import IST, Bar

UTC = timezone.utc
DAY = (2026, 10, 22)


def ist(hh: int, mm: int, ss: int = 0) -> datetime:
    return datetime(*DAY, hh, mm, ss, tzinfo=IST)


def bars(start: datetime, n: int, minutes: int) -> list[Bar]:
    return [Bar(start + timedelta(minutes=minutes * i), 1, 2, 0.5, 1.5, 10) for i in range(n)]


def test_a_live_window_ends_inside_the_last_closed_bar_never_at_now():
    cache = BarCache()
    start = ist(9, 15)
    now = ist(10, 22, 37)
    first = cache.fetch_window(1, "5m", start, now)
    assert first == (start, ist(10, 19, 59))                    # old: (09:15, 10:22:37) held the forming 10:20 bar
    cache.merge(1, "5m", start, bars(start, 12, 5), replace=True)   # 09:15 .. 10:10 closed
    assert cache.fetch_window(1, "5m", start, now) == (ist(10, 15), ist(10, 14, 59) + timedelta(minutes=5))
    assert cache.fetch_window(1, "1m", start, now) == (start, ist(10, 21, 59))
    assert completed_end("15m", now) == ist(10, 14, 59) and last_completed_open("60m", now) == ist(9, 15)


def test_a_new_bar_is_asked_for_at_exactly_the_old_moment():
    """Old rule: ask when now >= last + 2 steps. The new rule asks at the same instants, only with a closed 'to'."""
    for interval, minutes in (("1m", 1), ("5m", 5), ("15m", 15), ("60m", 60)):
        cache = BarCache()
        start = ist(9, 15)
        cache.merge(1, interval, start, bars(start, 3, minutes), replace=True)
        last = start + timedelta(minutes=2 * minutes)
        for offset in range(0, 4 * minutes * 60, 7):
            now = last + timedelta(seconds=offset)
            old = None if now < last + 2 * timedelta(minutes=minutes) else (last + timedelta(minutes=minutes), now)
            new = cache.fetch_window(1, interval, start, now)
            assert (new is None) == (old is None), (interval, now)
            if new is not None:
                assert new[0] == old[0] and new[1] < now and new[1] == completed_end(interval, now)
                assert new[1] - last_completed_open(interval, now) == timedelta(minutes=minutes, seconds=-1)


def test_nothing_is_asked_while_the_first_bar_of_the_window_is_still_forming():
    cache = BarCache()
    assert cache.fetch_window(1, "5m", ist(9, 15), ist(9, 17, 30)) is None   # old: (09:15, 09:17:30) = forming bar only
    assert cache.bars(1, "5m", ist(9, 15)) == []
    assert cache.fetch_window(1, "5m", ist(9, 15), ist(9, 20)) == (ist(9, 15), ist(9, 19, 59))


def test_a_previous_session_tail_is_asked_up_to_the_last_closed_bar_of_today():
    cache = BarCache()
    yesterday = datetime(2026, 10, 21, 15, 25, tzinfo=IST)
    cache.merge(1, "5m", yesterday, [Bar(yesterday, 1, 1, 1, 1, 1)], replace=True)
    assert cache.fetch_window(1, "5m", yesterday, ist(9, 31)) == (yesterday + timedelta(minutes=5), ist(9, 29, 59))


class _Resp:
    def __init__(self, body):
        self.status_code, self._body = 200, body

    def json(self):
        return self._body


class _Engine:
    def __init__(self, body):
        self.body = body

    async def get(self, url, params=None, timeout=None):
        return _Resp(self.body)


def test_engine_bars_still_serve_the_last_closed_bar_of_a_completed_window():
    """bar_source selects bars by open time in [start, end]: a window ending at 10:14:59 keeps the 10:10 5m bar
    (old: resample(..., min(through, end)) dropped it because it closes at 10:15 > 10:14:59)."""
    start = ist(9, 15)
    minutes = [Candle(start.astimezone(UTC) + timedelta(minutes=i), start.astimezone(UTC) + timedelta(minutes=i + 1),
                      100, 101, 99, 100.5, 10, True, "1m") for i in range(62)]           # 09:15 .. 10:16 closed
    through = ist(10, 17).astimezone(UTC)
    body = {"token": 1, "tf": "1m", "covers_from": start.astimezone(UTC).isoformat(),
            "complete_through": through.isoformat(),
            "bars": [{"ts_open": c.open_time.isoformat(), "o": c.open, "h": c.high, "l": c.low, "c": c.close,
                      "v": c.volume} for c in minutes]}

    async def history(*_a):
        raise AssertionError("the engine answered; no history read")

    end = completed_end("5m", ist(10, 17, 5))
    got = asyncio.run(bar_source.read_candles(1, "5m", start, end, history=history, engine=EngineBars(base="http://e"),
                                              client=_Engine(body), mode=bar_source.ENGINE))
    assert [c.open_time.astimezone(IST) for c in got][-1] == ist(10, 10)
    assert len(got) == 12 and all(c.is_closed for c in got)


def test_the_orchestrator_market_data_client_sends_its_caller_tag():
    from types import SimpleNamespace

    from orchestrator.providers import ProviderManager
    settings = SimpleNamespace(request_timeout_seconds=1.0, zerodha_api_key="", zerodha_access_token="")
    manager = ProviderManager(settings, repository=None)
    try:
        assert manager.client.headers.get("X-MarketMind-Caller") == "orchestrator"
    finally:
        asyncio.run(manager.client.aclose())
