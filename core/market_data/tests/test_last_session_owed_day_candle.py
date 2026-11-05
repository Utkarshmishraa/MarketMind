"""The last completed session becomes the exchange's previous session once Kite has its daily candle.

Live Thu 5 Nov 2026 01:37 IST (app 71f034586): /api/market/indices said NIFTY last_session 3 Nov (close 23810.85) after
the 4 Nov close, also after a market-data restart, so the GIFT NIFTY implied open had NO_BASIS. Root cause: Kite answered
the 4 Nov day-candle read with nothing; (1) the candle cache stored that empty 4 Nov piece as a completed, immutable day
and served it for good (from disk across restarts), and (2) the once-a-day last-session read accepted the shorter answer
(3 Nov) for the whole boundary day. Now an empty day piece of the previous session is asked again after the TTL, and a
last session older than shared.session.previous_session is a failure retried after LAST_SESSION_RETRY.
SIMULATED Kite, fixed clocks, temp folders, no sleeps; fails on the old code.
"""
import asyncio
from datetime import datetime
from types import SimpleNamespace

from market_data import chain as chain_mod
from market_data import history_days as hd
from market_data.chain import IST, InsightData

NIGHT = datetime(2026, 11, 5, 1, 34, tzinfo=IST)      # after the 4 Nov close and after midnight (the live read)
CLOSE_4_NOV = datetime(2026, 11, 4, 15, 30, tzinfo=IST)
THROUGH_3_NOV = [["2026-10-30T00:00:00+0530", 23700, 23800, 23600, 23750.0, 0],
                 ["2026-11-02T00:00:00+0530", 23750, 23850, 23650, 23700.0, 0],
                 ["2026-11-03T00:00:00+0530", 23700, 23900, 23650, 23810.85, 0]]
CANDLE_4_NOV = ["2026-11-04T00:00:00+0530", 23810, 23990, 23800, 23960.6, 0]


class LateCandleKite:
    """KiteClient.historical through a real HistoryDays; Kite owes the 4 Nov candle until ``published``."""
    request_observer = None

    def __init__(self, cache):
        self.candle_cache, self.published, self.calls = cache, False, []

    async def historical(self, token, interval, start, end, oi=True):
        async def fetch(lo, hi):
            self.calls.append((token, lo, hi))
            rows = THROUGH_3_NOV + ([CANDLE_4_NOV] if self.published else [])
            return [c for c in rows if lo <= hd.bar_open(c[0]) <= hi]
        return await self.candle_cache.get(token, interval, start, end, oi, fetch)


def _days(tmp_path, wall):
    return hd.HistoryDays(tmp_path / "history_days.sqlite3", wall=lambda: wall["t"], now=lambda: NIGHT,
                          quiet=lambda _now: CLOSE_4_NOV)


def test_an_empty_day_piece_of_the_previous_session_is_asked_again_after_the_ttl(tmp_path):
    wall = {"t": 10_000.0}
    start, end = datetime(2026, 10, 30), datetime(2026, 11, 4, 23, 59, 59)
    calls, answer = [], {"rows": THROUGH_3_NOV}

    async def fetch(lo, hi):
        calls.append((lo, hi))
        return [c for c in answer["rows"] if lo <= hd.bar_open(c[0]) <= hi]

    async def run():
        days = _days(tmp_path, wall)
        first = await days.get(256265, "day", start, end, False, fetch)        # Kite: no 4 Nov candle yet
        fresh = await days.get(256265, "day", start, end, False, fetch)        # inside the TTL: held, no Kite call
        calls_fresh = len(calls)
        answer["rows"] = THROUGH_3_NOV + [CANDLE_4_NOV]
        wall["t"] += hd.TODAY_TTL_SECONDS
        later = await days.get(256265, "day", start, end, False, fetch)        # old code: held empty for good
        restarted = await _days(tmp_path, wall).get(256265, "day", start, end, False, fetch)
        return first, fresh, calls_fresh, later, restarted
    first, fresh, calls_fresh, later, restarted = asyncio.run(run())
    assert [c[0][:10] for c in first] == ["2026-10-30", "2026-11-02", "2026-11-03"]
    assert fresh == first and calls_fresh == 1                           # one Kite call so far (bounded)
    assert later[-1][4] == 23960.6
    assert calls[1] == (datetime(2026, 11, 4), end)                          # only the owed day was asked again
    assert restarted[-1][4] == 23960.6 and len(calls) == 2                    # now held on disk: no third call


def test_an_empty_older_day_piece_stays_held(tmp_path):
    # A day that is not the previous session (an instrument that did not trade then) is not re-asked: no extra load
    wall = {"t": 10_000.0}
    start, end = datetime(2026, 11, 2), datetime(2026, 11, 4, 23, 59, 59)
    rows = [THROUGH_3_NOV[2], CANDLE_4_NOV]                                  # no 2 Nov candle
    calls = []

    async def fetch(lo, hi):
        calls.append((lo, hi))
        return [c for c in rows if lo <= hd.bar_open(c[0]) <= hi]

    async def run():
        days = _days(tmp_path, wall)
        await days.get(256265, "day", start, end, False, fetch)
        wall["t"] += hd.TODAY_TTL_SECONDS * 10
        return await days.get(256265, "day", start, end, False, fetch)
    assert asyncio.run(run())[-1][4] == 23960.6
    assert len(calls) == 1


def test_the_last_session_becomes_4_nov_once_kite_has_its_candle(tmp_path, monkeypatch):
    clock = {"t": 1000.0}
    monkeypatch.setattr(chain_mod, "time", SimpleNamespace(monotonic=lambda: clock["t"]))
    wall = {"t": 10_000.0}

    async def run():
        kite = LateCandleKite(_days(tmp_path, wall))
        data = InsightData(kite)
        first = await data.last_sessions(NIGHT)                    # the day's one read: Kite owes the 4 Nov candle
        held = await data.last_sessions(NIGHT)                     # before the retry is due: no Kite call
        calls_before_retry = len(kite.calls)
        kite.published = True
        clock["t"] += chain_mod.LAST_SESSION_RETRY
        wall["t"] += chain_mod.LAST_SESSION_RETRY
        await data.last_sessions(NIGHT, wait=0)                    # the retry starts
        await data._last_session_task
        return kite, data, first, held, calls_before_retry, await data.last_sessions(NIGHT)
    kite, data, first, held, calls_before_retry, after = asyncio.run(run())
    nifty = first["NIFTY"]
    assert nifty["last_session"] is None                           # old code: 3 Nov served as the last session
    assert "through 2026-11-03 only, not the last session 2026-11-04" in nifty["last_session_reason"]
    assert held == first and calls_before_retry == len(data.symbols)   # one Kite read per index, then the bound
    move = after["NIFTY"]["last_session"]                          # old code: still 3 Nov (memo + held empty day)
    assert move["date"] == "2026-11-04" and move["close"] == 23960.6
    assert move["previous_date"] == "2026-11-03" and move["previous_close"] == 23810.85
    assert len(kite.calls) == 2 * len(data.symbols)                # exactly one retry per index
