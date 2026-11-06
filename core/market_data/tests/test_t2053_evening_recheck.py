"""T-2053 (RECURRING; live check 6 Nov 2026): the evening scan refetched whole series again: idea_daily_readjusted 688 rows
on 5 Nov, 183 by 16:10 on 6 Nov, every row market_data=True, from the first scan after T-2639 went live.

Root cause: the ideas scan's overlap window runs 09:15 to 15:35, an exact window, so the recheck never held the token's
day bars. T-2639 read "nothing to compare, token holds something" as a re-adjustment: every token, every evening, all its
held bars dropped and 450 days refetched. And a close Kite corrects overnight (close and volume only; open, high and low
stay: 366 of 375 such bars on the 6 Nov copy) would then have counted as an adjustment. SIMULATED Kite on a fixed clock."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta

from market_data import history_days as hd

FRIDAY = datetime(2026, 10, 30, 16, 5)
MONDAY = datetime(2026, 11, 2, 16, 5)
TUESDAY = datetime(2026, 11, 3, 16, 5)
WEDNESDAY = datetime(2026, 11, 4, 16, 5)


def window(day: datetime) -> tuple[datetime, datetime]:
    """The ideas scan's overlap read: the era's 09:15 ten days back to 15:35 of the day (service.refresh_daily)."""
    return (day - timedelta(days=10)).replace(hour=9, minute=15), day.replace(hour=15, minute=35)


class Kite:
    """Day candles. ``provisional`` days have the evening's close (price + 1), corrected once off the set, as Kite's day
    candle is. ``factor`` 0.5: the whole history re-adjusted. Only bars opening inside the range come back, so the first
    day of a 09:15 ``from`` is absent."""

    def __init__(self):
        self.factor, self.provisional, self.calls = 1.0, set(), []

    async def fetch(self, start: datetime, end: datetime) -> list:
        self.calls.append((start, end))
        out, d = [], start.replace(hour=0, minute=0, second=0)
        while d <= end:
            if d >= start and d.weekday() < 5:
                p = (1000 + d.toordinal() % 7) * self.factor
                close = p + 1 if d.date() in self.provisional else p
                out.append([f"{d.date().isoformat()}T00:00:00+0530", p, p + 2, p - 2, close, 100])
            d += timedelta(days=1)
        return out


def _setup(tmp_path):
    clock = [FRIDAY]
    return hd.HistoryDays(tmp_path / "history_days.sqlite3", now=lambda: clock[0], quiet=lambda _now: None), Kite(), clock


async def _intraday(cache, day: datetime) -> tuple:
    """The token's 5-minute bars of ``day``, as the day's passes hold them."""
    span = (day.replace(hour=9, minute=15), day.replace(hour=15, minute=29, second=30))

    async def fetch(_s, _e):
        return [[f"{day.date().isoformat()}T09:15:00+0530", 1, 2, 0, 1, 10]]
    await cache.get(5, "5minute", *span, False, fetch)
    return span


def test_the_first_recheck_holds_the_days_so_the_next_evening_can_compare(tmp_path):
    cache, kite, clock = _setup(tmp_path)

    async def run():
        flags = []
        for day in (FRIDAY, MONDAY, TUESDAY, WEDNESDAY):
            clock[0] = day
            await _intraday(cache, day)
            flags.append((await cache.recheck(5, "day", *window(day), False, kite.fetch))[1])
        return flags

    # first: bars held but no day to compare, T-2639's fail-closed answer stays. Old code: True every evening, for good
    assert asyncio.run(run()) == [True, False, False, False]
    assert cache.stats()["readjust_unverified"] == 1 and cache.stats()["readjusted"] == 0


def test_a_corrected_close_is_replaced_and_keeps_the_tokens_other_bars(tmp_path):
    cache, kite, clock = _setup(tmp_path)
    friday = (datetime(2026, 10, 30), datetime(2026, 10, 30, 23, 59, 59))
    kite.provisional = {FRIDAY.date()}

    async def run():
        clock[0] = datetime(2026, 10, 31, 0, 10)                            # a day read after midnight holds Friday
        await cache.get(5, "day", datetime(2026, 10, 26), friday[1], False, kite.fetch)
        before = await cache.held(5, "day", *friday, False)
        span = await _intraday(cache, FRIDAY)
        kite.provisional, clock[0] = set(), MONDAY
        _rows, flag = await cache.recheck(5, "day", *window(MONDAY), False, kite.fetch)
        return before, flag, await cache.held(5, "day", *friday, False), await cache.held(5, "5minute", *span, False)

    before, flag, corrected, others = asyncio.run(run())
    assert flag is False and cache.stats()["readjusted"] == 0               # old code: True, and the token dropped
    assert corrected[0][4] == before[0][4] - 1                              # the corrected close is the one held now
    assert len(others) == 1                                                 # no collateral refetch of intraday bars


def test_a_real_adjustment_still_drops_the_token_and_says_so(tmp_path):
    cache, kite, clock = _setup(tmp_path)

    async def run():
        await cache.recheck(5, "day", *window(FRIDAY), False, kite.fetch)
        kite.factor, clock[0] = 0.5, MONDAY
        return await cache.recheck(5, "day", *window(MONDAY), False, kite.fetch)

    rows, flag = asyncio.run(run())
    assert flag is True and cache.stats()["readjusted"] == 1 and all(c[4] < 600 for c in rows)


def test_no_empty_day_is_invented_before_the_first_bar_kite_gave(tmp_path):
    cache, kite, _clock = _setup(tmp_path)

    async def run():
        await cache.recheck(5, "day", *window(FRIDAY), False, kite.fetch)      # first day's bar is before the 09:15 from
        return await cache.held(5, "day", datetime(2026, 10, 20), datetime(2026, 10, 20, 23, 59, 59), False)

    assert asyncio.run(run()) in (None, [])
    assert (("5", "day", 0, datetime(2026, 10, 20).date())) not in cache._pieces
