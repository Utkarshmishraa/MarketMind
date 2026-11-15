"""T-3466 (live check 13 Nov 2026): 13 of 20 stock ideas (signals 09:45-10:15) were saved and alerted with an EMPTY
Direction group: STALE "the last bar closed 15:30, 1095 min before the signal (limit 10 min)" (HONASA, GREAVESCOT,
KRBL, METROPOLIS) or NO_DATA "no completed bar of the underlying" (LODHA, MCX, SHILPAMED, ...). Only a contradicting
direction held a card, so a card with no direction check at all counted as checked.

Root cause of the empty groups: the card's underlying bars are read at save time (T-3331) within a 3 s budget; the
earlier sessions' read was NON-urgent with no deadline, so in the busy first hour it waited behind every urgent read and
the card was stamped without them. Now (1) a missing or old bar series holds the card Not ready with its reason, and
(2) the card read of the earlier sessions is urgent (it is for an entry being saved now). Simulated bars, fixed clock."""
from __future__ import annotations

import asyncio
from datetime import date, datetime, time, timedelta

from ideas.ideas import confirmation as cf, desk_action
from shared.session import IST
from shared.contracts.bar import Bar
from ideas.tests.test_t2111_desk_action import take_card

SIGNAL = datetime(2026, 11, 13, 9, 45, tzinfo=IST)


def _yesterday() -> list[Bar]:
    start = datetime(2026, 11, 12, 9, 15, tzinfo=IST)
    return [Bar(start + timedelta(minutes=5 * n), 100 + n * 0.1, 100.5 + n * 0.1, 99.5 + n * 0.1, 100.2 + n * 0.1, 1000)
            for n in range(75)]   # last bar 15:25-15:30


def _block(bars: list[Bar]) -> dict:
    inp = cf.Inputs(direction=1, at=SIGNAL, bars=bars, kind="EQUITY")
    return cf.build(inp, cf.settings())


def test_the_direction_check_refuses_yesterdays_last_bar_and_holds_the_card():
    block = _block(_yesterday())
    assert block["groups"]["direction"]["verdict"] == cf.STALE
    # old code: no watch -> the card counted as checked and could be Ready to take
    assert block["watch"] == ("Not ready: the direction check could not be done (the last bar closed 15:30, 1095 min "
                              "before the signal (limit 10 min))")
    card = take_card(payload__detail={**take_card()["payload"]["detail"], cf.KEY: block})
    assert desk_action.verdict(card, "items")["desk_action"] == desk_action.WATCH


def test_no_bar_of_the_underlying_is_unchecked_too():
    block = _block([])
    assert block["groups"]["direction"]["verdict"] == cf.NO_DATA
    assert block["unchecked"] == "Direction: no completed bar of the underlying"
    assert block["watch"].startswith("Not ready: the direction check could not be done (no completed bar")


def test_the_card_read_of_the_earlier_sessions_is_urgent():
    from ideas.ideas.bar_reads import BarReads
    asked = []

    class Reads(BarReads):
        _earlier_read: set = set()

        class cache:   # noqa: N801 - a stand-in bar cache holding nothing
            @staticmethod
            def bars(*_):
                return []

        async def _prefetch(self, requests, now, urgent, deadline=None):
            asked.append(urgent)
            return [True] * len(requests)

    asyncio.run(Reads()._warm_earlier_sessions([7], date(2026, 11, 13), None, urgent=True))
    asyncio.run(Reads()._warm_earlier_sessions([8], date(2026, 11, 13), None))
    assert asked == [True, False]   # the card read asks urgently; the other callers keep their non-urgent read
