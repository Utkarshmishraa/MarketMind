"""T-3186: the evening's day close is provisional and is read again after the morning login, before the pre-open.

Audit 7 Nov 2026 (local-data/reviews/2026-11-07-capture-audit.txt): on 6 Nov 193 of 223 names held the pre-auction price
(M&M 3,261 read at 16:19 and 16:28 IST; final 3,287.20 next morning). ``bars_final_at`` called that read final, ``recheck``
blocks a second read in the session and a held day is never asked again, so nothing corrected it before the next evening.
SIMULATED Kite candles, a fixed clock and the real session calendar (Fri 6 Nov and the Muhurat Sun 8 Nov 2026 are sessions)."""
from __future__ import annotations

import asyncio
from datetime import date, datetime

import shared.session
from market_data import history_days as hd

IST = shared.session.IST
SESSION = date(2026, 11, 6)
EVENING = datetime(2026, 11, 6, 16, 28, tzinfo=IST)
SATURDAY_EARLY = datetime(2026, 11, 7, 8, 0, tzinfo=IST)
SUNDAY_LOGIN = datetime(2026, 11, 8, 13, 10, tzinfo=IST)     # the Muhurat morning, before its pre-open
MUHURAT_LIVE = datetime(2026, 11, 8, 18, 30, tzinfo=IST)
NIGHT = datetime(2026, 11, 7, 0, 30, tzinfo=IST)              # the day bar has ended, so it is held; the close is not settled
SPAN = (datetime(2026, 11, 5), datetime(2026, 11, 6, 23, 59, 59))


def candle(day: str, close: float, open_: float = 3200.0, volume: int = 100) -> list:
    return [f"{day}T00:00:00+0530", open_, 3290.0, 3190.0, close, volume]


class Kite:
    def __init__(self, rows: list):
        self.rows, self.calls = rows, 0

    async def fetch(self, _start, _end) -> list:
        self.calls += 1
        return list(self.rows)


def _cache(tmp_path, clock):
    return hd.HistoryDays(tmp_path / "history_days.sqlite3", now=lambda: clock[0], quiet=lambda _now: None)


def test_a_same_evening_close_is_provisional_and_the_morning_read_is_not():
    assert shared.session.day_close_provisional(SESSION, EVENING) is True
    assert shared.session.day_close_provisional(SESSION, datetime(2026, 11, 7, 8, 2, tzinfo=IST)) is True
    assert shared.session.day_close_provisional(SESSION, datetime(2026, 11, 7, 8, 3, tzinfo=IST)) is False


def test_the_reread_window_runs_from_the_settled_instant_to_the_pre_open():
    assert shared.session.day_close_reread_due(EVENING) is None
    assert shared.session.day_close_reread_due(SATURDAY_EARLY) is None
    assert shared.session.day_close_reread_due(SUNDAY_LOGIN) == SESSION
    assert shared.session.day_close_reread_due(MUHURAT_LIVE) is None       # that session has begun: no Kite slot taken


def test_the_morning_read_replaces_the_held_pre_auction_close_and_keeps_the_held_bars(tmp_path):
    clock = [NIGHT]
    cache = _cache(tmp_path, clock)
    old = [candle("2026-11-05", 3250.0), candle("2026-11-06", 3261.0)]
    kite = Kite(old)

    async def go():
        await cache.recheck(1, "day", *SPAN, False, kite.fetch, caller="ideas")
        await cache.get(1, "day", datetime(2026, 11, 2), datetime(2026, 11, 2, 23, 59, 59), False,
                        Kite([candle("2026-11-02", 3100.0)]).fetch, caller="ideas")
        clock[0] = SUNDAY_LOGIN
        # old behaviour: the session's one re-read was spent, and a plain read serves the held 3,261 for good
        again = await cache.recheck(1, "day", *SPAN, False, kite.fetch, caller="ideas")
        assert again[0][-1][4] == 3261.0 and kite.calls == 1
        final = Kite([candle("2026-11-05", 3250.0), candle("2026-11-06", 3287.2)])
        rows, readjusted = await cache.reread_close(1, "day", *SPAN, False, final.fetch, caller="ideas")
        assert rows[-1][4] == 3287.2 and readjusted is False and final.calls == 1
        served = await cache.get(1, "day", *SPAN, False, kite.fetch, caller="replay-lab")
        assert served[-1][4] == 3287.2 and kite.calls == 1                 # the corrected bar, no Kite call
        kept = await cache.get(1, "day", datetime(2026, 11, 2), datetime(2026, 11, 2, 23, 59, 59), False, kite.fetch,
                               caller="ideas")
        assert kept[0][4] == 3100.0 and kite.calls == 1                    # T-2053: the token's other bars stay held
        assert cache.counters["closes_corrected"] == 1 and cache.counters["readjusted"] == 0

    asyncio.run(go())


def test_one_read_per_token_and_session_so_two_jobs_cost_one_kite_call(tmp_path):
    clock = [SUNDAY_LOGIN]
    cache = _cache(tmp_path, clock)
    kite = Kite([candle("2026-11-05", 3250.0), candle("2026-11-06", 3287.2)])

    async def go():
        await cache.reread_close(1, "day", *SPAN, False, kite.fetch, caller="ideas")
        rows, _ = await cache.reread_close(1, "day", *SPAN, False, kite.fetch, caller="replay-lab")
        assert rows[-1][4] == 3287.2 and kite.calls == 1

    asyncio.run(go())


def test_nothing_held_to_compare_never_drops_the_token(tmp_path):
    """recheck's T-2639 rule (nothing compared = drop everything) would be a refetch storm here (T-2053)."""
    clock = [EVENING]
    cache = _cache(tmp_path, clock)

    async def go():
        await cache.get(1, "day", datetime(2026, 10, 1), datetime(2026, 10, 1, 23, 59, 59), False,
                        Kite([candle("2026-10-01", 2900.0)]).fetch, caller="ideas")
        clock[0] = SUNDAY_LOGIN
        kite = Kite([candle("2026-11-06", 3287.2)])
        _rows, readjusted = await cache.reread_close(1, "day", *SPAN, False, kite.fetch, caller="ideas")
        assert readjusted is False
        unused = Kite([])
        held = await cache.get(1, "day", datetime(2026, 10, 1), datetime(2026, 10, 1, 23, 59, 59), False, unused.fetch,
                               caller="ideas")
        assert held[0][4] == 2900.0 and unused.calls == 0

    asyncio.run(go())


def test_an_open_that_moved_with_the_close_is_still_a_readjustment(tmp_path):
    clock = [NIGHT]
    cache = _cache(tmp_path, clock)

    async def go():
        await cache.recheck(1, "day", *SPAN, False, Kite([candle("2026-11-06", 3261.0)]).fetch, caller="ideas")
        clock[0] = SUNDAY_LOGIN
        split = Kite([candle("2026-11-06", 1630.0, open_=1600.0)])
        _rows, readjusted = await cache.reread_close(1, "day", *SPAN, False, split.fetch, caller="ideas")
        assert readjusted is True and cache.counters["readjusted"] == 1

    asyncio.run(go())


def test_in_session_it_is_the_plain_read_and_never_asks_kite_for_a_held_day(tmp_path):
    clock = [SUNDAY_LOGIN]
    cache = _cache(tmp_path, clock)

    async def go():
        await cache.reread_close(1, "day", *SPAN, False,
                                 Kite([candle("2026-11-05", 3250.0), candle("2026-11-06", 3287.2)]).fetch, caller="ideas")
        cache._close_reread.clear()
        clock[0] = MUHURAT_LIVE
        kite = Kite([candle("2026-11-06", 1.0)])
        rows, _ = await cache.reread_close(1, "day", *SPAN, False, kite.fetch, caller="ideas")
        assert rows[-1][4] == 3287.2 and kite.calls == 0

    asyncio.run(go())
