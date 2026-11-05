"""T-2636: market-data's re-adjust check reads Kite FRESH once per token, interval and trading session.

Found 1 Nov 2026: the server chart's daily corporate-action check re-read its last 7 days through market-data, which
serves held completed days (day pieces, and exact windows when ``to`` sits on a bar open) without asking Kite, so the
check compared the cache with itself and never saw Kite re-adjust a history (split / bonus). SIMULATED Kite only: a
fake ``fetch`` whose prices halve once the "split" happens, fixed clocks, the real session calendar
(core/config session schedule: Fri 30 Oct 2026 and Mon 2 Nov 2026 are sessions, Sun 1 Nov belongs to Fri's session)."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta

import shared.session
from market_data import history_days as hd
from market_data.options import IST

FRIDAY = datetime(2026, 10, 30, 11, 0, tzinfo=IST)
SUNDAY = datetime(2026, 11, 1, 12, 0, tzinfo=IST)
MONDAY_EARLY = datetime(2026, 11, 2, 8, 0, tzinfo=IST)     # before the pre-open: still Friday's session
MONDAY = datetime(2026, 11, 2, 10, 0, tzinfo=IST)


class SimulatedKite:
    """Day candles for weekdays; ``factor`` 0.5 = Kite re-adjusted the whole history for a 1:2 split."""

    def __init__(self):
        self.factor, self.calls = 1.0, []

    async def fetch(self, start: datetime, end: datetime) -> list:
        self.calls.append((start, end))
        out, d = [], start.date()
        while d <= end.date():
            if d.weekday() < 5:
                p = round((1000 + d.toordinal() % 7) * self.factor, 2)
                out.append([f"{d.isoformat()}T00:00:00+0530", p, p + 1, p - 1, p, 100])
            d += timedelta(days=1)
        return out


def _cache(tmp_path, clock):
    return hd.HistoryDays(tmp_path / "history_days.sqlite3", now=lambda: clock[0], quiet=lambda _now: None)


SPAN = (datetime(2026, 10, 19), datetime(2026, 10, 29, 23, 59, 59))     # completed days, clear day edges
EXACT = (datetime(2026, 10, 22), datetime(2026, 10, 29))               # 'to' on a bar open: the chart's overlap read


def test_held_days_hide_a_readjustment_but_the_recheck_sees_it_and_drops_the_token(tmp_path):
    kite, clock = SimulatedKite(), [FRIDAY]
    cache = _cache(tmp_path, clock)

    async def run():
        before = await cache.get(5, "day", *SPAN, False, kite.fetch)
        await cache.get(5, "day", *EXACT, False, kite.fetch)                  # an exact window held too
        await cache.get(7, "day", *SPAN, False, kite.fetch)                   # another token, untouched
        kite.factor, clock[0] = 0.5, MONDAY                                    # the split; the next session
        held = await cache.get(5, "day", *SPAN, False, kite.fetch)
        held_exact = await cache.get(5, "day", *EXACT, False, kite.fetch)
        calls = len(kite.calls)
        fresh, readjusted = await cache.recheck(5, "day", *EXACT, False, kite.fetch)
        after = await cache.get(5, "day", *SPAN, False, kite.fetch)
        return before, held, held_exact, calls, fresh, readjusted, after

    before, held, held_exact, calls, fresh, readjusted, after = asyncio.run(run())
    # the finding: a plain read of held days never asks Kite, so it cannot see the re-adjustment
    assert calls == 3 and held == before and all(c[4] > 900 for c in held + held_exact)
    # the recheck: one fresh Kite call, re-adjustment seen, every held day of token 5 dropped and refetched adjusted
    assert readjusted is True and all(c[4] < 600 for c in fresh)
    assert len(kite.calls) == calls + 2 and all(c[4] < 600 for c in after) and len(after) == len(before)
    assert cache.stats()["readjusted"] == 1
    assert not any(k[0] == "5" for k in cache._exact)
    reopened = _cache(tmp_path, [MONDAY])                                     # the disk copy holds the adjusted days
    assert asyncio.run(reopened.held(5, "day", *SPAN, False)) == after
    assert len(asyncio.run(reopened.held(7, "day", *SPAN, False))) == len(before)


def test_recheck_runs_once_per_session_and_never_again_on_a_closed_day(tmp_path):
    kite, clock = SimulatedKite(), [FRIDAY]
    cache = _cache(tmp_path, clock)

    async def run():
        await cache.get(5, "day", *SPAN, False, kite.fetch)
        counts = []
        for at in (FRIDAY, FRIDAY + timedelta(hours=2), SUNDAY, MONDAY_EARLY, MONDAY, MONDAY + timedelta(hours=3)):
            clock[0] = at
            _rows, readjusted = await cache.recheck(5, "day", *SPAN, False, kite.fetch)
            assert readjusted is False                                         # nothing moved
            counts.append(len(kite.calls))
        return counts

    counts = asyncio.run(run())
    # Friday: one fresh read; later Friday, Sunday and Monday 08:00 (Friday's session): none; Monday's session: one
    assert counts == [2, 2, 2, 2, 3, 3]
    assert cache.stats()["rechecks"] == 2


def test_an_unverified_day_does_not_recheck(tmp_path, monkeypatch):
    kite, clock = SimulatedKite(), [FRIDAY]
    cache = _cache(tmp_path, clock)
    monkeypatch.setattr(shared.session, "session_of", lambda _now, schedule=None: None)

    async def run():
        await cache.get(5, "day", *SPAN, False, kite.fetch)
        kite.factor = 0.5
        return await cache.recheck(5, "day", *SPAN, False, kite.fetch)

    rows, readjusted = asyncio.run(run())
    assert len(kite.calls) == 1 and readjusted is False and all(c[4] > 900 for c in rows)   # fail closed: held read
    assert cache.stats()["rechecks"] == 0


def test_the_kite_client_read_reports_the_readjustment(tmp_path, monkeypatch):
    """KiteClient.historical_read(recheck=True), the market-data route's ``recheck=true`` path, through the shared
    limiter (stubbed) and a SIMULATED Kite HTTP answer."""
    import httpx
    import kite_limiter
    from market_data import kite as kite_mod
    monkeypatch.setattr(kite_mod, "read_session_credentials", lambda: ("SIMULATED-key", "SIMULATED-token"))
    acquired = []

    async def acquire(family):
        acquired.append(family)
    monkeypatch.setattr(kite_limiter, "acquire", acquire)
    sim = SimulatedKite()

    async def handler(request: httpx.Request):
        params = dict(request.url.params)
        rows = await sim.fetch(datetime.fromisoformat(params["from"]), datetime.fromisoformat(params["to"]))
        return httpx.Response(200, json={"status": "success", "data": {"candles": rows}})

    client = kite_mod.KiteClient(tmp_path, client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    client.candle_cache = _cache(tmp_path, [FRIDAY])

    async def run():
        await client.historical(5, "day", *SPAN, oi=False)
        sim.factor = 0.5
        return await client.historical_read(5, "day", *SPAN, oi=False, recheck=True)

    rows, readjusted = asyncio.run(run())
    assert readjusted is True and all(c[4] < 600 for c in rows) and len(sim.calls) == 2 and len(acquired) == 2


def test_eviction_case_a_recheck_with_no_held_bar_in_its_range_drops_a_token_with_older_days(tmp_path):
    """T-2639: the re-read range holds no bar to compare (e.g. its days were evicted or never read), yet older days of
    the token are held. Old code: readjusted False and the older, possibly pre-split days kept, so a consumer got a mix
    of stale and fresh history. Now a move that cannot be checked counts as one: the token is dropped and refetched."""
    kite, clock = SimulatedKite(), [FRIDAY]
    cache = _cache(tmp_path, clock)
    recent = (datetime(2026, 10, 30), datetime(2026, 10, 30, 23, 59, 59))     # Friday: not held

    async def run():
        before = await cache.get(5, "day", *SPAN, False, kite.fetch)          # older days held
        kite.factor, clock[0] = 0.5, MONDAY
        fresh, readjusted = await cache.recheck(5, "day", *recent, False, kite.fetch)
        calls = len(kite.calls)
        after = await cache.get(5, "day", *SPAN, False, kite.fetch)
        calls = len(kite.calls) - calls                                       # the refetch of the dropped days
        untouched = await cache.recheck(9, "day", *recent, False, kite.fetch)  # nothing of token 9 held: no drop
        return before, fresh, readjusted, calls, after, untouched

    before, fresh, readjusted, calls, after, untouched = asyncio.run(run())
    assert readjusted is True and len(fresh) == 1 and fresh[0][4] < 600
    assert calls == 1 and len(after) == len(before) and all(c[4] < 600 for c in after)
    assert cache.stats()["readjust_unverified"] == 1 and cache.stats()["readjusted"] == 0
    assert untouched[1] is False
    assert asyncio.run(_cache(tmp_path, [MONDAY]).held(5, "day", *SPAN, False)) == after   # disk dropped too
