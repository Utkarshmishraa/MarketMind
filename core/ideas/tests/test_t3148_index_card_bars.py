"""T-3148: an index card's confirmation reads its underlying's bars and previous-day levels.

Live 5-6 Nov 2026: all five stored NIFTY entry blocks say 'no completed bar of the underlying' (BANKNIFTY never does): the
index target names NIFTY's spot "NIFTY 50" while the idea is named "NIFTY" (index_targets), and BANKNIFTY's target uses
its root for both. Old code looked the token and the levels up under the idea's name. Also: an index has no slow-lane
series, so its trend needed the earlier sessions' 5-minute bars warmed. SIMULATED bars, fixed clock, no Kite."""
from __future__ import annotations

import asyncio
from datetime import date, datetime, timedelta
from types import SimpleNamespace

import pytest

from ideas.ideas import confirmation as cf
from ideas.ideas.index_targets import index_targets
from shared.session import IST
from shared.contracts.bar import Bar
from ideas.ideas.bar_reads import five_minute_start
from ideas.ideas.service import IdeasService
from shared.contracts.kite_names import index_root

DAY = date(2026, 11, 6)
AT = datetime(2026, 11, 6, 10, 30, tzinfo=IST)
PREV = SimpleNamespace(high=100.5, low=90.0)
PARAMS = {"options": {"risk_free_rate": 0.0552}, "option_levels": {"index_targets": ["NIFTY", "BANKNIFTY"]}}


def rising(first: datetime, n: int, minutes: int) -> list[Bar]:
    return [Bar(first + timedelta(minutes=minutes * i), 100.0 + i, 100.4 + i, 99.8 + i, 100.2 + i, 0) for i in range(n)]


def make_fake(token: int, symbol: str, prev_key: tuple) -> SimpleNamespace:
    five = rising(datetime(2026, 11, 5, 9, 15, tzinfo=IST), 75, 5)
    one = rising(datetime(2026, 11, 6, 9, 15, tzinfo=IST), 75, 1)

    class Cache:
        def bars(self, asked, interval, start):
            return {"5m": five, "1m": one}.get(interval, []) if asked == token else []

    class Store:
        def daily_bars(self, key):
            raise OSError("no VIX table in this fake")
    return SimpleNamespace(cache=Cache(), store=Store(), _prev={prev_key: PREV}, _catalogue_memo=(None, ({}, {})))


def make_idea(symbol: str) -> SimpleNamespace:
    event = SimpleNamespace(type="IDEA", event_id=f"{symbol}-1", at=AT, price=120.0, detail={})
    contract = {"tradingsymbol": f"{symbol}26NOV100CE", "strike": 100.0, "option_type": "CE", "expiry": "2026-11-24",
                "underlying": symbol}
    return SimpleNamespace(idea_id=f"sim-{symbol}", symbol=symbol, kind="OPTION", side="BUY", family="STAGED_BREAKOUT",
                           contract=contract, events=[event])


def configured() -> list:
    return index_targets({"index_targets": ["NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY"]})[0]


@pytest.mark.parametrize("target", configured(), ids=lambda t: t.root)
def test_every_configured_index_card_reads_its_bars_and_levels(target):
    """Old code: NIFTY reads no bar at all and no previous-day level; the others pass."""
    params = {**PARAMS, "option_levels": {"index_targets": [target.root]}}
    fake = make_fake(target.token, target.symbol, (target.symbol, DAY))
    idea = make_idea(target.root)
    IdeasService._stamp_confirmation(fake, [idea], set(), AT, params)
    block = idea.events[0].detail[cf.KEY]
    assert "no completed bar of the underlying" not in str(block["missing"])
    assert block["groups"]["direction"]["verdict"] == cf.CONFIRMS, block["groups"]["direction"]
    assert block["groups"]["direction"]["indicators"]["rsi"]["state"] != cf.NO_DATA
    levels = block["groups"]["direction"]["indicators"]["prev_day_levels"]
    assert levels["state"] == cf.OK, levels


def test_the_alias_owner_names_each_target():
    for target in configured():
        assert index_root(target.symbol) == target.root == index_root(target.root)


def test_a_stock_card_keeps_its_own_name():
    fake = make_fake(4242, "SIM", ("SIM", DAY))
    fake._catalogue_memo = (None, ({"SIM": 4242}, {}))
    idea = make_idea("SIM")
    IdeasService._stamp_confirmation(fake, [idea], set(), AT, PARAMS)
    assert idea.events[0].detail[cf.KEY]["groups"]["direction"]["indicators"]["prev_day_levels"]["state"] == cf.OK


def test_a_card_with_no_bars_still_says_so():
    """The fix reads the right name; it invents nothing when the bars really are missing."""
    fake = make_fake(1, "elsewhere", ("NIFTY 50", DAY))
    idea = make_idea("NIFTY")
    IdeasService._stamp_confirmation(fake, [idea], set(), AT, PARAMS)
    assert "no completed bar of the underlying" in str(idea.events[0].detail[cf.KEY]["missing"])


def warm(held: list[Bar]) -> list:
    asked: list = []

    async def prefetch(requests, now, urgent, deadline=None):
        asked.extend(requests)
        assert now == datetime(2026, 11, 6, 0, 0, tzinfo=IST)     # ends at the previous close: stored days, no today read
        return [True] * len(requests)
    fake = SimpleNamespace(cache=SimpleNamespace(bars=lambda token, interval, start: held), _prefetch=prefetch,
                           _earlier_read=set())
    asyncio.run(IdeasService._warm_earlier_sessions(fake, [256265], DAY, None))
    asyncio.run(IdeasService._warm_earlier_sessions(fake, [256265], DAY, None))      # the next pass
    return asked


def test_earlier_sessions_are_read_once_a_day():
    start = five_minute_start(DAY)
    assert warm([]) == [(256265, "5m", start)]                                            # nothing held: one read
    assert warm(rising(datetime(2026, 11, 6, 9, 15, tzinfo=IST), 3, 5)) == [(256265, "5m", start)]   # only today's bars
    assert warm(rising(datetime(2026, 11, 5, 9, 15, tzinfo=IST), 3, 5)) == []             # held: no read
