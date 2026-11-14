"""T-3331: a stock card's confirmation reads its underlying's 5-minute bars.

Live 11-12 Nov 2026: 25 of 33 stock cards (APLAPOLLO 09:45 among them) said 'no completed bar of the underlying' on VWAP,
trend and every bar check. The equity sweep reads a stock on 15-minute bars only and the stamp looks for the 5-minute
(and 1-minute) series in the bar cache, which no lane had read for most stocks. The commit now reads the missing series
for a new entry's underlying before the stamp. SIMULATED bars, fixed clock, no Kite."""
from __future__ import annotations

import asyncio
from datetime import date, datetime, timedelta
from types import SimpleNamespace

from ideas.ideas import confirmation as cf
from ideas.ideas.barcache import BarCache
from shared.session import IST
from shared.contracts.bar import Bar
from ideas.ideas.service import IdeasService

DAY = date(2026, 11, 12)
AT = datetime(2026, 11, 12, 9, 45, tzinfo=IST)
NOW = AT + timedelta(seconds=13)
PARAMS = {"options": {"risk_free_rate": 0.0552}, "option_levels": {"index_targets": ["NIFTY"]}}
TOKEN = 4242


def rising(first: datetime, n: int, minutes: int) -> list[Bar]:
    return [Bar(first + timedelta(minutes=minutes * i), 100.0 + i, 100.4 + i, 99.8 + i, 100.2 + i, 1000)
            for i in range(n)]


FIVE = rising(datetime(2026, 11, 11, 9, 15, tzinfo=IST), 75, 5) + rising(datetime(2026, 11, 12, 9, 15, tzinfo=IST), 6, 5)


def make_fake() -> SimpleNamespace:
    cache = BarCache()
    cache.merge(TOKEN, "15m", datetime(2026, 10, 22, 9, 15, tzinfo=IST),
                rising(datetime(2026, 11, 12, 9, 15, tzinfo=IST), 2, 15), True)   # what the equity sweep holds
    asked: list = []

    async def prefetch(requests, now, urgent, deadline=None):
        for token, interval, start in requests:
            asked.append((token, interval, now))
            cache.merge(token, interval, start, [b for b in FIVE if b.ts + timedelta(minutes=5) <= now], False)
        return [True] * len(requests)

    class Store:
        def daily_bars(self, key):
            raise OSError("no VIX table in this fake")
    fake = SimpleNamespace(cache=cache, store=Store(), _prev={}, _catalogue_memo=(None, ({"SIM": TOKEN}, {})),
                           _prefetch=prefetch, _earlier_read=set(), asked=asked, _card_reads_running={})
    fake._warm_earlier_sessions = lambda tokens, today, deadline, urgent=False: IdeasService._warm_earlier_sessions(
        fake, tokens, today, deadline, urgent)
    fake._load_prev = lambda symbol, today: None   # no stored daily history (T-3333 tests give one)
    fake._warm_prev = lambda symbols, today: IdeasService._warm_prev(fake, symbols, today)
    fake._card_reads_needed = lambda fresh, now, params: IdeasService._card_reads_needed(fake, fresh, now, params)
    fake._card_reads = lambda need, today, interval, now: IdeasService._card_reads(fake, need, today, interval, now)
    return fake


def make_idea(at: datetime = AT) -> SimpleNamespace:
    event = SimpleNamespace(type="NEW_IDEA", event_id="SIM-1", at=at, price=106.0, detail={})
    return SimpleNamespace(idea_id="sim-stock", symbol="SIM", kind="EQUITY", side="BUY", family="BREAKOUT",
                           contract=None, events=[event])


def test_a_new_stock_entry_reads_its_five_minute_bars_before_the_stamp():
    """Old code: no read, every bar check of the card says 'no completed bar of the underlying'."""
    fake, idea = make_fake(), make_idea()
    asyncio.run(IdeasService._read_card_bars(fake, [idea], NOW, PARAMS))
    IdeasService._stamp_confirmation(fake, [idea], set(), NOW, PARAMS)
    block = idea.events[0].detail[cf.KEY]
    assert "no completed bar of the underlying" not in str(block), block["missing"]
    assert block["groups"]["direction"]["indicators"]["ema_slope"]["state"] == cf.OK
    assert [a[1] for a in fake.asked] == ["5m", "5m"]          # the earlier sessions (stored days), then today's


def test_a_held_series_is_not_read_again():
    fake, idea = make_fake(), make_idea()
    asyncio.run(IdeasService._read_card_bars(fake, [idea], NOW, PARAMS))
    reads = len(fake.asked)
    asyncio.run(IdeasService._read_card_bars(fake, [idea], NOW + timedelta(minutes=1), PARAMS))
    assert len(fake.asked) == reads


def test_an_entry_of_an_earlier_day_reads_nothing():
    fake = make_fake()
    asyncio.run(IdeasService._read_card_bars(fake, [make_idea(AT - timedelta(days=1))], NOW, PARAMS))
    assert fake.asked == []


def test_a_failed_read_leaves_the_card_saying_so():
    """Fail closed: nothing invented when the read does not arrive."""
    fake, idea = make_fake(), make_idea()

    async def refused(requests, now, urgent, deadline=None):
        raise PermissionError("token rejected")
    fake._prefetch = refused
    asyncio.run(IdeasService._read_card_bars(fake, [idea], NOW, PARAMS))
    IdeasService._stamp_confirmation(fake, [idea], set(), NOW, PARAMS)
    assert "no completed bar of the underlying" in str(idea.events[0].detail[cf.KEY]["missing"])


def test_the_commit_reads_card_bars_before_the_locked_save():
    order: list = []

    async def read(fresh, now, params):
        order.append("read")

    async def locked(fresh, now, params, bars_for):
        order.append("save")
        return 1
    fake = SimpleNamespace(_read_card_bars=read, _commit_locked=locked)
    assert asyncio.run(IdeasService._commit(fake, [make_idea()], NOW, PARAMS)) == 1
    assert order == ["read", "save"]

# ── architecture review F5 (12 Nov 2026): the save never waits past the deadline ──────────────────────────────────
def test_the_configured_deadline_is_read():
    assert cf.settings()["card_read_deadline_seconds"] > 0


def test_a_slow_read_does_not_hold_the_save_past_the_deadline_and_goes_on_in_the_background():
    """Old code: _read_card_bars awaited the Kite read with no deadline, so the new idea's save and alert waited for it.
    The fake read blocks on an event (no sleeps); a 0-second deadline makes the wait end at once."""
    fake, idea = make_fake(), make_idea()
    fast = fake._prefetch
    release = asyncio.Event()
    started: list = []

    async def slow(requests, now, urgent, deadline=None):
        started.append([r[1] for r in requests])
        await release.wait()
        return await fast(requests, now, urgent, deadline)
    fake._prefetch = slow
    fake._card_reads_needed = lambda fresh, now, params: (
        *IdeasService._card_reads_needed(fake, fresh, now, params)[:3], 0.0)

    async def run() -> None:
        await asyncio.wait_for(IdeasService._read_card_bars(fake, [idea], NOW, PARAMS), 5)   # old code: blocks here
        IdeasService._stamp_confirmation(fake, [idea], set(), NOW, PARAMS)
        assert "no completed bar of the underlying" in str(idea.events[0].detail[cf.KEY]["missing"])   # fail closed
        assert TOKEN in fake._card_reads_running        # still reading in the background
        await IdeasService._read_card_bars(fake, [make_idea()], NOW, PARAMS)
        assert len(started) == 1                        # a token being read is not asked again
        release.set()
        await fake._card_reads_running[TOKEN]
        assert fake._card_reads_running == {}
        later = make_idea()
        await IdeasService._read_card_bars(fake, [later], NOW, PARAMS)
        IdeasService._stamp_confirmation(fake, [later], set(), NOW, PARAMS)
        assert "no completed bar of the underlying" not in str(later.events[0].detail[cf.KEY])   # the next pass has them
    asyncio.run(run())
